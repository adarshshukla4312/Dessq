"""FastMCP 4.2 Streamable HTTP client converting remote MCP tools to guarded LangChain tools."""

from __future__ import annotations

import json
from typing import Any

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field, create_model

from dessq.errors import Component, GuardrailBlockedError, MCPTransportError
from dessq.guardrails.tool_guard import ToolCallGuard
from dessq.observability.tracing import get_current_trace, trace_span

_JSON_TYPE_MAP: dict[str, type[Any]] = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "object": dict[str, Any],
    "array": list[Any],
}


def _build_args_model(tool_name: str, input_schema: dict[str, Any]) -> type[BaseModel]:
    """Build a Pydantic args schema dynamically from an MCP tool's JSON Schema."""
    properties = input_schema.get("properties", {}) or {}
    required = set(input_schema.get("required", []) or [])
    fields: dict[str, Any] = {}
    for prop_name, prop_meta in properties.items():
        json_type = prop_meta.get("type", "string")
        if isinstance(json_type, list):
            json_type = next((t for t in json_type if t != "null"), "string")
        py_type = _JSON_TYPE_MAP.get(json_type, Any)
        desc = prop_meta.get("description", "")
        if prop_name in required:
            fields[prop_name] = (py_type, Field(description=desc))
        else:
            default = prop_meta.get("default", None)
            fields[prop_name] = (py_type | None, Field(default=default, description=desc))
    return create_model(f"{tool_name}Args", **fields)


class DessqMCPClient:
    """Connects to the standalone FastMCP Postgres server with trace propagation and schema caching."""

    def __init__(self, server_url: str, tool_guard: ToolCallGuard) -> None:
        self._server_url = server_url
        self._tool_guard = tool_guard
        self._cached_tool_specs: list[tuple[str, str, type[BaseModel]]] | None = None

    def _trace_headers(self) -> dict[str, str]:
        ctx = get_current_trace()
        if not ctx:
            return {}
        headers = {"X-Trace-Id": ctx.trace_id}
        if ctx.current_span_id:
            headers["X-Parent-Span-Id"] = ctx.current_span_id
        return headers

    def _make_client(self) -> Client:
        transport = StreamableHttpTransport(
            url=self._server_url,
            headers=self._trace_headers(),
        )
        return Client(transport)

    async def _discover_tool_specs(self, *, force: bool = False) -> list[tuple[str, str, type[BaseModel]]]:
        if self._cached_tool_specs is not None and not force:
            return self._cached_tool_specs
        try:
            async with self._make_client() as client:
                remote_tools = await client.list_tools()
        except Exception as exc:
            raise MCPTransportError(
                error_code="MCP_DISCOVERY_FAILED",
                message=f"Failed to discover MCP tools from {self._server_url}: {type(exc).__name__}",
                detail={"reason": str(exc)},
            ) from exc

        specs: list[tuple[str, str, type[BaseModel]]] = []
        for tool_def in remote_tools:
            t_name = tool_def.name
            t_desc = tool_def.description or f"MCP tool {t_name}"
            schema = (
                getattr(tool_def, "input_schema", None)
                or getattr(tool_def, "inputSchema", None)
                or {}
            )
            specs.append((t_name, t_desc, _build_args_model(t_name, schema)))
        self._cached_tool_specs = specs
        return specs

    async def warmup(self) -> list[str]:
        """Pre-fetch and cache remote MCP tool schemas at startup."""
        specs = await self._discover_tool_specs(force=True)
        return [name for name, _, _ in specs]

    async def healthcheck(self) -> list[str]:
        """Verify MCP connectivity and return discovered tool names."""
        try:
            specs = await self._discover_tool_specs(force=True)
            return [name for name, _, _ in specs]
        except MCPTransportError:
            raise
        except Exception as exc:
            raise MCPTransportError(
                error_code="MCP_CONNECT_FAILED",
                message=f"Unable to reach FastMCP server at {self._server_url}: {type(exc).__name__}",
                detail={"reason": str(exc)},
            ) from exc

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
        """Invoke a remote MCP tool with trace span attribution."""
        async with trace_span(
            Component.MCP_CLIENT,
            f"call_tool:{name}",
            {"tool_name": name, "arg_keys": list(arguments.keys())},
        ) as span:
            try:
                async with self._make_client() as client:
                    result = await client.call_tool(name, arguments)
            except Exception as exc:
                raise MCPTransportError(
                    error_code="MCP_TOOL_CALL_FAILED",
                    message=f"MCP tool '{name}' failed: {type(exc).__name__}",
                    detail={"tool_name": name, "reason": str(exc)},
                ) from exc

            if getattr(result, "is_error", False):
                span.status = "error"
                span.error_code = "MCP_TOOL_RETURNED_ERROR"
            structured = getattr(result, "structured_content", None)
            if structured is not None:
                return structured
            data = getattr(result, "data", None)
            if data is not None:
                return data
            contents = getattr(result, "content", []) or []
            texts = [getattr(c, "text", str(c)) for c in contents]
            joined = "\n".join(texts).strip()
            try:
                return json.loads(joined)
            except json.JSONDecodeError:
                return joined

    async def build_langchain_tools(self, *, user_query: str) -> list[StructuredTool]:
        """Wrap cached remote MCP tools with pre-execution decision-model safety checks."""
        specs = await self._discover_tool_specs(force=False)

        wrapped: list[StructuredTool] = []
        for t_name, t_desc, args_model in specs:

            def _make_coro(bound_name: str):
                async def _invoke(**kwargs: Any) -> str:
                    clean_args = {k: v for k, v in kwargs.items() if v is not None}
                    try:
                        await self._tool_guard.assert_safe(
                            tool_name=bound_name,
                            arguments=clean_args,
                            user_query=user_query,
                        )
                    except GuardrailBlockedError as exc:
                        return json.dumps(
                            {
                                "blocked": True,
                                "error_code": exc.error_code,
                                "message": exc.message,
                            }
                        )
                    output = await self.call_tool(bound_name, clean_args)
                    return json.dumps(output, default=str)

                return _invoke

            wrapped.append(
                StructuredTool.from_function(
                    coroutine=_make_coro(t_name),
                    name=t_name,
                    description=t_desc,
                    args_schema=args_model,
                )
            )
        return wrapped
