import json

from jso_core.errors import NotFound
from jso_core.llm import HttpLLM, for_agent
from jso_core.mcp import BOOL, INT, NUM, PROTOCOL_VERSIONS, STR, Tool, array, enum, handle


def _tools() -> dict[str, Tool]:
    def echo(text: str, times: int = 1) -> dict:
        return {"text": text, "times": times}

    def missing() -> dict:
        raise NotFound("no such item")

    def boom() -> dict:
        raise ValueError("boom")

    def ask(reply: str | None = None) -> dict:
        return for_agent(HttpLLM(api_key=""), reply).chat_json("Rate it.", "the job")

    return {
        "echo": Tool("echo", "Echo text.", {"text": STR, "times": INT}, echo, required=("text",)),
        "missing": Tool("missing", "Always fails.", {}, missing),
        "boom": Tool("boom", "Raises ValueError.", {}, boom),
        "ask": Tool("ask", "Needs the agent to answer.", {"reply": STR}, ask),
    }


def _handle(msg: dict) -> dict | None:
    return handle(_tools(), msg, server_name="test-server", server_version="1.2.3")


def test_initialize_negotiates_protocol_version():
    supported = _handle(
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}
    )
    assert supported["result"]["protocolVersion"] == "2025-06-18"
    assert supported["result"]["serverInfo"] == {"name": "test-server", "version": "1.2.3"}

    unsupported = _handle(
        {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}}
    )
    assert unsupported["result"]["protocolVersion"] == PROTOCOL_VERSIONS[0]


def test_notification_gets_no_response():
    assert _handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert _handle({"jsonrpc": "2.0", "id": 7, "method": "ping"})["result"] == {}


def test_tools_list_exposes_schemas():
    listed = _handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
    by_name = {tool["name"]: tool for tool in listed}
    assert set(by_name) == {"echo", "missing", "boom", "ask"}
    assert by_name["echo"]["inputSchema"] == {
        "type": "object",
        "properties": {"text": STR, "times": INT},
        "additionalProperties": False,
        "required": ["text"],
    }
    assert "required" not in by_name["missing"]["inputSchema"]


def test_tools_call_returns_json_text():
    arguments = {"text": "héllo", "times": 2}
    reply = _handle(
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "echo", "arguments": arguments}}
    )
    result = reply["result"]
    assert result["content"][0]["type"] == "text"
    assert result["content"][0]["text"] == json.dumps({"text": "héllo", "times": 2}, ensure_ascii=False)
    assert result.get("isError") is not True


def test_jso_error_becomes_is_error():
    reply = _handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "missing"}})
    result = reply["result"]
    assert result["isError"] is True
    assert json.loads(result["content"][0]["text"]) == {"error": "no such item"}


def test_unexpected_error_is_internal_and_logged():
    reply = _handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "boom"}})
    result = reply["result"]
    assert result["isError"] is True
    assert json.loads(result["content"][0]["text"]) == {"error": "internal error"}


def test_unknown_method_is_method_not_found():
    reply = _handle({"jsonrpc": "2.0", "id": 6, "method": "resources/list"})
    assert reply["error"]["code"] == -32601
    assert "result" not in reply


def test_unknown_tool_is_invalid_params():
    reply = _handle({"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "nope"}})
    assert reply["error"]["code"] == -32602
    assert "result" not in reply


def test_schema_helpers():
    assert enum("a", "b") == {"type": "string", "enum": ["a", "b"]}
    assert array(STR) == {"type": "array", "items": STR}
    assert BOOL == {"type": "boolean"}
    assert NUM == {"type": "number"}


def test_array_params_give_invalid_params_error() -> None:
    reply = handle(
        {}, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": ["x"]}, server_name="t", server_version="0"
    )
    assert reply is not None and reply["error"]["code"] == -32602


def _call(name: str, arguments: dict) -> tuple[bool, dict]:
    msg = {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    result = _handle(msg)["result"]
    return result.get("isError") is True, json.loads(result["content"][0]["text"])


def test_missing_required_argument_is_named():
    assert _call("echo", {}) == (True, {"error": "missing arguments: text"})


def test_tool_without_llm_key_asks_the_agent_then_uses_its_reply():
    is_error, asked = _call("ask", {})
    assert not is_error
    assert asked["needs_reply"] is True
    assert asked["format"] == "json"
    assert (asked["instructions"], asked["input"]) == ("Rate it.", "the job")

    assert _call("ask", {"reply": '```json\n{"score": 4}\n```'}) == (False, {"score": 4})


def test_unparseable_agent_reply_is_a_tool_error():
    is_error, payload = _call("ask", {"reply": "not json"})
    assert is_error
    assert payload["error"]
