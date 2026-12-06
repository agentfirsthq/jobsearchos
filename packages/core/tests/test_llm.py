import json

import httpx
import jso_core.llm as llm
import pytest


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for name in (
        "LLM_API_KEY",
        "LLM_BASE_URL",
        "LLM_MODEL",
        "LLM_API",
        "LLM_PROXY",
        "LLM_REASONING_EFFORT",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_MIN_INTERVAL", "0")


@pytest.fixture
def no_sleep(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda _seconds: None)


def _client(handler: httpx.MockTransport) -> httpx.Client:
    return httpx.Client(transport=handler)


def _chat_response(content: str, *, prompt_tokens: int = 0, completion_tokens: int = 0) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens},
        },
    )


def test_missing_key_raises_on_first_call():
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected without a key")

    client = llm.HttpLLM(base_url="http://llm.test", _client=_client(httpx.MockTransport(handler)))
    with pytest.raises(llm.LLMError, match="LLM_API_KEY is not set"):
        client.chat_json("system", "user")


def test_fenced_json_reply_is_parsed():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return _chat_response('```json\n{"answer": 42}\n```')

    client = llm.HttpLLM(
        api_key="key", base_url="http://llm.test", model="mimo", _client=_client(httpx.MockTransport(handler))
    )
    assert client.chat_json("system", "user") == {"answer": 42}
    assert seen["url"] == "http://llm.test/chat/completions"
    assert seen["body"]["response_format"] == {"type": "json_object"}


def test_429_then_200(no_sleep):
    statuses = [429, 200]

    def handler(request: httpx.Request) -> httpx.Response:
        status = statuses.pop(0)
        if status == 429:
            return httpx.Response(429, text="rate limited")
        return _chat_response('{"ok": true}', prompt_tokens=3, completion_tokens=4)

    client = llm.HttpLLM(
        api_key="key", base_url="http://llm.test", model="mimo", _client=_client(httpx.MockTransport(handler))
    )
    assert client.chat_json("system", "user") == {"ok": True}
    assert statuses == []
    assert client.tokens_in == 3
    assert client.tokens_out == 4
    assert client.rate_limited_streak == 0
    assert client.exhausted is False


def test_exhausted_after_max_streak(no_sleep):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="rate limited")

    client = llm.HttpLLM(
        api_key="key", base_url="http://llm.test", model="mimo", _client=_client(httpx.MockTransport(handler))
    )
    for _ in range(llm.MAX_STREAK):
        with pytest.raises(llm.LLMError, match="rate-limited out"):
            client.chat_json("system", "user")
    assert client.exhausted is True


def test_responses_api_body_shape():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        payload = {"output": [{"type": "message", "content": [{"type": "output_text", "text": '{"x": 1}'}]}]}
        return httpx.Response(200, json=payload)

    client = llm.HttpLLM(
        api_key="key",
        base_url="http://llm.test/",
        model="muse",
        api="responses",
        _client=_client(httpx.MockTransport(handler)),
    )
    assert client.chat_json("system", "user", max_tokens=100, temperature=0.2) == {"x": 1}
    body = seen["body"]
    assert seen["url"] == "http://llm.test/responses"
    assert body["model"] == "muse"
    assert body["instructions"] == "system"
    assert body["input"] == [{"role": "user", "content": "user"}]
    assert body["max_output_tokens"] == 400
    assert body["temperature"] == 0.2
    assert body["text"] == {"format": {"type": "json_object"}}
    assert body["reasoning"] == {"effort": "minimal"}


def test_chat_text_returns_stripped_text_without_response_format():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return _chat_response("  hello there  ")

    client = llm.HttpLLM(
        api_key="key", base_url="http://llm.test", model="glm-4.6", _client=_client(httpx.MockTransport(handler))
    )
    assert client.chat_text("system", "user") == "hello there"
    assert "response_format" not in seen["body"]
    assert seen["body"]["max_tokens"] == 2000
    assert seen["body"]["thinking"] == {"type": "disabled"}


def test_fake_llm_pops_replies_in_order():
    fake = llm.FakeLLM([{"a": 1}, "text", {"b": 2}])
    assert fake.chat_json("s1", "u1") == {"a": 1}
    assert fake.chat_text("s2", "u2") == "text"
    assert fake.chat_json("s3", "u3") == {"b": 2}
    assert fake.calls == [("s1", "u1"), ("s2", "u2"), ("s3", "u3")]
    with pytest.raises(AssertionError):
        fake.chat_json("s4", "u4")


def test_fake_llm_rejects_mismatched_reply_type():
    fake = llm.FakeLLM(["text"])
    with pytest.raises(AssertionError):
        fake.chat_json("system", "user")
