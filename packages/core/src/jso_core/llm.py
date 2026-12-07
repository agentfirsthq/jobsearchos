"""OpenAI-compatible LLM client: chat or Responses API, JSON mode, 429 backoff, token counters."""

import json
import logging
import os
import re
import time
from typing import Any, Protocol

import httpx

log = logging.getLogger(__name__)

DEFAULT_BASE = "https://opencode.ai/zen/v1"
DEFAULT_MODEL = "mimo-v2.5-free"


def llm_configured() -> bool:
    return bool(os.getenv("LLM_API_KEY"))


MAX_STREAK = 5
_RETRIES = 4


class LLMError(Exception):
    pass


class NeedsReply(Exception):
    """Raised by AgentLLM when the calling agent has to write the model reply itself."""

    def __init__(self, system: str, user: str, *, json_mode: bool) -> None:
        super().__init__("reply needed")
        self.system = system
        self.user = user
        self.json_mode = json_mode

    def to_dict(self) -> dict[str, Any]:
        return {
            "needs_reply": True,
            "format": "json" if self.json_mode else "markdown",
            "instructions": self.system,
            "input": self.user,
            "next": "Write the reply following the instructions, then call this tool again "
            "with the same arguments plus reply.",
        }


class AgentLLM:
    """Stands in for the HTTP client when the calling agent is the model.

    With no reply it raises NeedsReply carrying the prompt; with a reply it returns
    that reply to every call, so the callers' checks and retries run unchanged.
    """

    model = "agent"
    exhausted = False

    def __init__(self, reply: str | None = None) -> None:
        self.reply = reply

    def chat_json(self, system: str, user: str, *, max_tokens: int = 500, temperature: float = 0.1) -> dict:
        if self.reply is None:
            raise NeedsReply(system, user, json_mode=True)
        return _parse_json(_strip_fence(self.reply))

    def chat_text(self, system: str, user: str, *, max_tokens: int = 2000, temperature: float = 0.3) -> str:
        if self.reply is None:
            raise NeedsReply(system, user, json_mode=False)
        return self.reply.strip()


def for_agent(llm: "LLM", reply: str | None) -> "LLM":
    """The agent's own reply wins; without one, a client with no API key hands the prompt back."""
    if reply is not None:
        return AgentLLM(reply)
    if isinstance(llm, HttpLLM) and not llm.api_key:
        return AgentLLM()
    return llm


def _strip_fence(text: str) -> str:
    match = re.fullmatch(r"\s*```(?:json)?\s*(.*?)\s*```\s*", text, re.S)
    return match.group(1) if match else text


class LLM(Protocol):
    model: str
    exhausted: bool

    def chat_json(self, system: str, user: str, *, max_tokens: int = 500, temperature: float = 0.1) -> dict: ...

    def chat_text(self, system: str, user: str, *, max_tokens: int = 2000, temperature: float = 0.3) -> str: ...


def _extract_text(data: dict) -> str:
    if "choices" in data:
        choices = data.get("choices") or [{}]
        return (choices[0].get("message") or {}).get("content") or ""
    # Responses output mixes reasoning and message items; only message items carry text.
    return "".join(
        c.get("text") or ""
        for item in data.get("output") or []
        if item.get("type") == "message"
        for c in item.get("content") or []
        if c.get("type") == "output_text"
    )


def _parse_json(content: str) -> dict:
    try:
        return json.loads(content)
    except json.JSONDecodeError as exc:
        start, end = content.find("{"), content.rfind("}")
        if start != -1 and end > start:
            try:
                return json.loads(content[start : end + 1])
            except json.JSONDecodeError:
                pass
        raise LLMError("failed to parse LLM response as JSON") from exc


class HttpLLM:
    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        api: str | None = None,
        _client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key or os.getenv("LLM_API_KEY")
        self.base_url = (base_url or os.getenv("LLM_BASE_URL") or DEFAULT_BASE).rstrip("/")
        self.model = model or os.getenv("LLM_MODEL") or DEFAULT_MODEL
        self.api = api or os.getenv("LLM_API", "chat")
        self.reasoning_effort = os.getenv("LLM_REASONING_EFFORT", "minimal")
        # Base throttle for providers with aggressive free-tier QPS limits.
        self.min_interval = float(os.getenv("LLM_MIN_INTERVAL", "10"))
        # LLM_PROXY routes only LLM traffic through an HTTP proxy: some free
        # tiers rate-limit per exit IP, not per key.
        self._client = _client or httpx.Client(
            timeout=60 if self.api == "responses" else 30,
            proxy=os.getenv("LLM_PROXY") or None,
        )
        self.rate_limited_streak = 0
        self.exhausted = False
        self._last_call = 0.0
        self.tokens_in = 0
        self.tokens_out = 0

    def close(self) -> None:
        self._client.close()

    def chat_json(self, system: str, user: str, *, max_tokens: int = 500, temperature: float = 0.1) -> dict:
        content = self._request(system, user, max_tokens, temperature, json_mode=True)
        return _parse_json(content)

    def chat_text(self, system: str, user: str, *, max_tokens: int = 2000, temperature: float = 0.3) -> str:
        return self._request(system, user, max_tokens, temperature, json_mode=False).strip()

    def _request(self, system: str, user: str, max_tokens: int, temperature: float, *, json_mode: bool) -> str:
        if not self.api_key:
            raise LLMError("LLM_API_KEY is not set")
        body, url = self._body(system, user, max_tokens, temperature, json_mode=json_mode)
        if self.min_interval > 0:
            elapsed = time.monotonic() - self._last_call
            if elapsed < self.min_interval:
                time.sleep(self.min_interval - elapsed)
        for attempt in range(_RETRIES):
            try:
                self._last_call = time.monotonic()
                response = self._client.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
            except httpx.HTTPError as exc:
                if attempt == _RETRIES - 1:
                    raise LLMError(str(exc)) from exc
                time.sleep(2**attempt)
                continue

            if response.status_code == 429:
                wait = min(2**attempt * 3, 30)
                log.warning("llm 429 rate-limit, sleep %ds (attempt %d)", wait, attempt + 1)
                time.sleep(wait)
                continue
            if response.status_code != 200:
                sanitized = re.sub(
                    r"(Authorization|Bearer|api[_-]?key)[^&\s]+",
                    r"\1:REDACTED",
                    response.text[:200],
                    flags=re.IGNORECASE,
                )
                raise LLMError(f"HTTP {response.status_code}: {sanitized}")

            data = response.json()
            self.rate_limited_streak = 0
            usage = data.get("usage") or {}
            self.tokens_in += int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
            self.tokens_out += int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
            content = _extract_text(data).strip()
            if not content:
                raise LLMError("empty response from LLM")
            return content
        self.rate_limited_streak += 1
        self.exhausted = self.rate_limited_streak >= MAX_STREAK
        raise LLMError("rate-limited out")

    def _body(
        self, system: str, user: str, max_tokens: int, temperature: float, *, json_mode: bool
    ) -> tuple[dict[str, Any], str]:
        if self.api == "responses":
            body: dict[str, Any] = {
                "model": self.model,
                "instructions": system,
                "input": [{"role": "user", "content": user}],
                "max_output_tokens": max_tokens * 4,
                "temperature": temperature,
                "reasoning": {"effort": self.reasoning_effort},
            }
            if json_mode:
                body["text"] = {"format": {"type": "json_object"}}
            return body, f"{self.base_url}/responses"

        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        # GLM reasoning models spend max_tokens on hidden thinking unless told not to.
        if "glm" in self.model.lower():
            body["thinking"] = {"type": "disabled"}
        return body, f"{self.base_url}/chat/completions"


class FakeLLM:
    def __init__(self, replies: list[dict | str]) -> None:
        self.model = "fake"
        self.exhausted = False
        self.replies = list(replies)
        self.calls: list[tuple[str, str]] = []

    def chat_json(self, system: str, user: str, *, max_tokens: int = 500, temperature: float = 0.1) -> dict:
        reply = self._next(system, user)
        assert isinstance(reply, dict), f"expected a dict reply, got {type(reply).__name__}"
        return reply

    def chat_text(self, system: str, user: str, *, max_tokens: int = 2000, temperature: float = 0.3) -> str:
        reply = self._next(system, user)
        assert isinstance(reply, str), f"expected a str reply, got {type(reply).__name__}"
        return reply

    def _next(self, system: str, user: str) -> dict | str:
        self.calls.append((system, user))
        assert self.replies, "FakeLLM has no replies left"
        return self.replies.pop(0)
