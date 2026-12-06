"""Minimal MCP server over stdio: newline-delimited JSON-RPC 2.0.

The app supplies its tools; this module only speaks the protocol.
"""

import json
import logging
import sys
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from jso_core.errors import JsoError
from jso_core.llm import LLMError, NeedsReply

log = logging.getLogger(__name__)

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

STR = {"type": "string"}
INT = {"type": "integer"}
BOOL = {"type": "boolean"}
NUM = {"type": "number"}


def enum(*values: str) -> dict:
    return {"type": "string", "enum": list(values)}


def array(items: dict) -> dict:
    return {"type": "array", "items": items}


@dataclass(frozen=True, slots=True)
class Tool:
    name: str
    description: str
    props: dict
    fn: Callable[..., dict]
    required: tuple[str, ...] = ()

    def schema(self) -> dict:
        schema = {"type": "object", "properties": self.props, "additionalProperties": False}
        if self.required:
            schema["required"] = list(self.required)
        return schema


def _error(msg_id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def _error_result(message: str) -> dict:
    return {
        "content": [{"type": "text", "text": json.dumps({"error": message}, ensure_ascii=False)}],
        "isError": True,
    }


def _call(tool: Tool, args: dict) -> dict:
    unknown = set(args) - set(tool.props)
    try:
        if unknown:
            raise JsoError(f"unknown arguments: {', '.join(sorted(unknown))}")
        missing = [name for name in tool.required if name not in args]
        if missing:
            raise JsoError(f"missing arguments: {', '.join(missing)}")
        result = tool.fn(**args)
    except NeedsReply as exc:
        result = exc.to_dict()
    except (JsoError, LLMError) as exc:
        return _error_result(str(exc))
    except Exception:
        log.exception("tool %s failed", tool.name)
        return _error_result("internal error")
    text = json.dumps(result, ensure_ascii=False)
    return {"content": [{"type": "text", "text": text}]}


def handle(tools: dict[str, Tool], msg: dict, *, server_name: str, server_version: str) -> dict | None:
    if "id" not in msg:
        return None
    method, msg_id, params = msg.get("method"), msg["id"], msg.get("params") or {}
    if not isinstance(params, dict):
        return _error(msg_id, -32602, "invalid params")
    if method == "initialize":
        asked = params.get("protocolVersion")
        result = {
            "protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": server_name, "version": server_version},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {
            "tools": [{"name": t.name, "description": t.description, "inputSchema": t.schema()} for t in tools.values()]
        }
    elif method == "tools/call":
        name = str(params.get("name", ""))
        tool = tools.get(name)
        if tool is None:
            return _error(msg_id, -32602, f"unknown tool {name!r}")
        result = _call(tool, params.get("arguments") or {})
    else:
        return _error(msg_id, -32601, f"method not found: {method}")
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def serve_stdio(tools: dict[str, Tool], *, server_name: str, server_version: str) -> None:
    for line in sys.stdin:
        if not line.strip():
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            reply = _error(None, -32700, f"parse error: {exc}")
        else:
            if isinstance(msg, dict):
                reply = handle(tools, msg, server_name=server_name, server_version=server_version)
            else:
                reply = _error(None, -32600, "invalid request")
        if reply is not None:
            sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
            sys.stdout.flush()
