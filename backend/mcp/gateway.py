"""The MCP client side: the only door between the agents and the hospital systems.

It starts each MCP server as its own process, asks it which tools it has, and
enforces five rules on every call:

1. Role: a receptionist reaches only the tools listed in RECEPTIONIST.
2. Writes: a tool that is not marked read-only runs only with approved=True.
   Only backend/agents/approvals.py passes that, after a person said yes.
3. Failure: a server that stops is restarted; the call itself returns an error
   and is never silently repeated, so a write cannot happen twice.
4. Owner: a tool with an "owner" field only sees the signed-in person's data.
   The gateway fills it in. Agents and models never see the field.
5. Emergency stop: while the agents are stopped, nothing is written.
"""

import asyncio
import itertools
import json
import logging
import os
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from backend import control
from backend.mcp.server import SERVERS

ROOT = Path(__file__).resolve().parents[2]
CALL_TIMEOUT_S = 20
log = logging.getLogger(__name__)

RECEPTIONIST = {
    "ehr.search_directory", "ehr.get_administrative_record",
    "scheduling.find_slots", "scheduling.list_patient_appointments", "scheduling.get_slot",
    "billing.list_invoices", "billing.get_balance",
    "documents.search_documents", "documents.list_documents", "documents.get_document_opening",
}
_ids = itertools.count(1)


@dataclass
class CallResult:
    server: str
    tool: str
    arguments: dict[str, Any]
    ok: bool
    data: Any = None
    error: str | None = None
    ms: int = 0
    id: str = field(default_factory=lambda: f"call-{next(_ids)}")


@dataclass
class _Server:
    name: str
    session: ClientSession | None = None
    tools: list[Any] = field(default_factory=list)
    resources: list[str] = field(default_factory=list)
    prompts: list[str] = field(default_factory=list)
    error: str | None = None
    starts: int = 0
    calls: int = 0
    last_ms: int | None = None
    ready: threading.Event = field(default_factory=threading.Event)
    restart: Any = None             # asyncio.Event, set to end this connection


class Gateway:
    def __init__(self) -> None:
        self._servers = {name: _Server(name) for name in SERVERS}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._stopping = False
        self._lock = threading.Lock()

    # ------------------------------------------------------------ life cycle

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stopping = False
            started = threading.Event()
            self._thread = threading.Thread(target=self._run, args=(started,), name="mcp-gateway", daemon=True)
            self._thread.start()
            started.wait(5)
        for server in self._servers.values():
            server.ready.wait(30)

    def stop(self) -> None:
        if not self._thread or not self._loop:
            return
        self._stopping = True
        for server in self._servers.values():
            self._end(server)
        self._thread.join(10)
        self._thread = None

    def restart(self, name: str) -> None:
        server = self._servers[name]
        server.ready.clear()
        self._end(server)
        server.ready.wait(30)

    def _end(self, server: _Server) -> None:
        if server.restart is not None:
            self._loop.call_soon_threadsafe(server.restart.set)

    def _run(self, started: threading.Event) -> None:
        async def main() -> None:
            self._loop = asyncio.get_running_loop()
            started.set()
            await asyncio.gather(*(self._keep(s) for s in self._servers.values()))

        asyncio.run(main())

    async def _keep(self, server: _Server) -> None:
        """Keep one server connected until the gateway stops."""
        while not self._stopping:
            server.restart = asyncio.Event()
            try:
                params = StdioServerParameters(command=sys.executable, args=["-m", "backend.mcp.server", server.name],
                                               env=dict(os.environ), cwd=str(ROOT))
                async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
                    await asyncio.wait_for(session.initialize(), CALL_TIMEOUT_S)
                    server.tools = (await session.list_tools()).tools
                    server.resources = [str(r.uri) for r in (await session.list_resources()).resources]
                    server.resources += [r.uriTemplate for r in (await session.list_resource_templates()).resourceTemplates]
                    server.prompts = [p.name for p in (await session.list_prompts()).prompts]
                    server.session, server.error = session, None
                    server.starts += 1
                    server.ready.set()
                    while not server.restart.is_set():
                        try:
                            await asyncio.wait_for(server.restart.wait(), 5)
                        except TimeoutError:
                            await asyncio.wait_for(session.send_ping(), 10)     # notices a dead process
            except (Exception, BaseExceptionGroup) as exc:
                server.error = str(exc) or type(exc).__name__
                log.warning("MCP server %s stopped: %s", server.name, server.error)
            server.session = None
            if not self._stopping and not server.restart.is_set():
                await asyncio.sleep(1)

    # ------------------------------------------------------------ tools

    @staticmethod
    def _read_only(tool: Any) -> bool:
        return bool(tool.annotations and tool.annotations.readOnlyHint)

    def allowed(self, name: str, tool: Any, role: str) -> bool:
        if role in ("doctor", "system"):
            return True
        return role == "receptionist" and f"{name}.{tool.name}" in RECEPTIONIST and self._read_only(tool)

    def tools(self, role: str, servers: list[str] | None = None, only: set[str] | None = None) -> list[dict]:
        """Read-only tools this role may use, found from the running servers."""
        self.start()
        return [{"server": s.name, "name": t.name, "description": t.description or "", "schema": _public(t.inputSchema)}
                for s in self._servers.values() if servers is None or s.name in servers
                for t in s.tools
                if self._read_only(t) and self.allowed(s.name, t, role) and (only is None or t.name in only)]

    def describe(self) -> list[dict]:
        self.start()
        return [{
            "name": s.name, "online": s.session is not None, "error": s.error, "starts": s.starts, "calls": s.calls,
            "last_ms": s.last_ms, "resources": s.resources, "prompts": s.prompts,
            "tools": [{"name": t.name, "description": t.description, "schema": _public(t.inputSchema),
                       "read_only": self._read_only(t),
                       "roles": [r for r in ("doctor", "receptionist") if self.allowed(s.name, t, r)]} for t in s.tools],
        } for s in self._servers.values()]

    # ------------------------------------------------------------ calls

    def call(self, server_name: str, tool_name: str, arguments: dict[str, Any], role: str,
             approved: bool = False, owner: str | None = None) -> CallResult:
        self.start()
        result = CallResult(server_name, tool_name, dict(arguments), ok=False)
        server = self._servers.get(server_name)
        tool = next((t for t in server.tools if t.name == tool_name), None) if server else None
        if tool is None:
            result.error = f"There is no tool {server_name}.{tool_name}."
            return result
        if not self._read_only(tool):
            if not approved:
                result.error = "This tool changes data. It runs only after a person approves."
                return result
            if _stopped():
                result.error = control.MESSAGE
                return result
        elif not self.allowed(server_name, tool, role):
            result.error = f"Your role ({role}) may not use {server_name}.{tool_name}."
            return result
        if "owner" in tool.inputSchema.get("properties", {}):
            if not owner:
                result.error = "This tool needs a signed-in person."
                return result
            arguments = arguments | {"owner": owner}
        session = server.session
        if session is None:
            result.error = f"The {server_name} system is not available."
            return result

        started = time.perf_counter()
        try:
            future = asyncio.run_coroutine_threadsafe(
                asyncio.wait_for(session.call_tool(tool_name, arguments), CALL_TIMEOUT_S), self._loop)
            answer = future.result(CALL_TIMEOUT_S + 5)
            result.ok, result.data = not answer.isError, _data(answer)
            if answer.isError:
                result.data, result.error = None, str(result.data)
        except Exception as exc:
            result.error = f"The {server_name} system did not answer ({type(exc).__name__})."
        result.ms = round((time.perf_counter() - started) * 1000)
        server.calls += 1
        server.last_ms = result.ms
        return result


def _stopped() -> bool:
    try:
        return control.state()["stopped"]
    except Exception:          # cannot tell, so do not write
        return True


def _public(schema: dict) -> dict:
    """A tool's fields without "owner"."""
    return schema | {"properties": {k: v for k, v in schema.get("properties", {}).items() if k != "owner"},
                     "required": [r for r in schema.get("required", []) if r != "owner"]}


def _data(answer: Any) -> Any:
    data = answer.structuredContent
    if data is not None:
        return data["result"] if set(data) == {"result"} else data
    text = "\n".join(c.text for c in answer.content if getattr(c, "text", None))
    try:
        return json.loads(text)
    except ValueError:
        return text


GATEWAY = Gateway()
