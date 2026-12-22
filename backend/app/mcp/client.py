"""
MCP Client Manager for Ojas.
Manages local stdio and Streamable HTTP MCP server connections on a dedicated
background asyncio event-loop thread so both async FastAPI endpoints and
synchronous Orchestrator worker threads can discover and invoke tools safely.
"""

import asyncio
import json
import logging
import os
import threading
from contextlib import AsyncExitStack
from pathlib import Path
from typing import Any, Dict, List, Optional

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from backend.app.schemas.mcp import McpCallResult, McpServerConfig, McpServerStatus, McpToolSchema

logger = logging.getLogger(__name__)

from backend.app.paths import get_config_file, get_data_root

_PROJECT_ROOT = get_data_root()
MCP_CONFIG_PATH = get_config_file("mcp_servers.json")


class _ManagedSession:
    """Holds an active MCP ClientSession and its AsyncExitStack."""

    def __init__(self, config: McpServerConfig) -> None:
        self.config = config
        self.stack: Optional[AsyncExitStack] = None
        self.session: Optional[ClientSession] = None
        self.tools: List[McpToolSchema] = []
        self.connected: bool = False
        self.error: Optional[str] = None


class McpClientManager:
    """
    Singleton-friendly MCP client manager supporting external stdio & HTTP servers.
    """

    def __init__(self, config_path: Optional[Path] = None) -> None:
        self.config_path = config_path or MCP_CONFIG_PATH
        self._configs: Dict[str, McpServerConfig] = {}
        self._sessions: Dict[str, _ManagedSession] = {}
        self._lock = threading.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._ensure_loop()
        self.load_configs()

    def _ensure_loop(self) -> None:
        """Start dedicated daemon asyncio loop thread if not already running."""
        if self._loop is not None and self._loop.is_running():
            return

        ready = threading.Event()

        def _runner() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            ready.set()
            try:
                loop.run_forever()
            finally:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.close()

        self._thread = threading.Thread(target=_runner, name="ojas-mcp-loop", daemon=True)
        self._thread.start()
        ready.wait(timeout=5.0)

    def _run_coro(self, coro: Any, timeout: float = 30.0) -> Any:
        """Submit an async coroutine onto the MCP event-loop thread and wait."""
        self._ensure_loop()
        if self._loop is None:
            raise RuntimeError("MCP background event loop is not available.")
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    # ------------------------------------------------------------------
    # Config persistence
    # ------------------------------------------------------------------

    def load_configs(self) -> Dict[str, McpServerConfig]:
        """Read MCP server configurations from config/mcp_servers.json."""
        loaded: Dict[str, McpServerConfig] = {}
        if self.config_path.exists():
            try:
                raw = json.loads(self.config_path.read_text(encoding="utf-8"))
                servers = raw.get("servers", {}) if isinstance(raw, dict) else {}
                for name, entry in servers.items():
                    if isinstance(entry, dict):
                        cfg_data = {"name": name, **entry}
                        cfg = McpServerConfig(**cfg_data)
                        loaded[name] = cfg
            except Exception as exc:
                logger.warning("Failed loading MCP config from %s: %s", self.config_path, exc)

        with self._lock:
            self._configs = loaded
        return loaded

    def save_configs(self) -> None:
        """Persist current MCP server configs to config/mcp_servers.json."""
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            payload = {
                "servers": {
                    name: cfg.model_dump(exclude={"name"})
                    for name, cfg in self._configs.items()
                }
            }
        self.config_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    # ------------------------------------------------------------------
    # Connection management
    # ------------------------------------------------------------------

    async def _connect_server_async(self, cfg: McpServerConfig) -> _ManagedSession:
        """Connect to a single MCP server and discover its tools."""
        managed = _ManagedSession(cfg)
        if not cfg.enabled:
            managed.connected = False
            managed.error = None
            return managed

        stack = AsyncExitStack()
        try:
            if cfg.transport == "stdio":
                if not cfg.command:
                    raise ValueError(f"MCP server '{cfg.name}' uses stdio transport but has no command.")
                merged_env = dict(os.environ)
                merged_env.update(cfg.env or {})
                params = StdioServerParameters(
                    command=cfg.command,
                    args=list(cfg.args or []),
                    env=merged_env,
                )
                read_stream, write_stream = await stack.enter_async_context(stdio_client(params))
            elif cfg.transport == "http":
                if not cfg.url:
                    raise ValueError(f"MCP server '{cfg.name}' uses http transport but has no URL.")
                read_stream, write_stream = await stack.enter_async_context(streamable_http_client(cfg.url))
            else:
                raise ValueError(f"Unsupported MCP transport: {cfg.transport}")

            session = await stack.enter_async_context(ClientSession(read_stream, write_stream))
            await session.initialize()
            tools_result = await session.list_tools()

            discovered: List[McpToolSchema] = []
            for t in getattr(tools_result, "tools", []) or []:
                schema = getattr(t, "inputSchema", None) or {"type": "object", "properties": {}}
                discovered.append(
                    McpToolSchema(
                        name=t.name,
                        server_name=cfg.name,
                        description=getattr(t, "description", None) or "",
                        input_schema=schema if isinstance(schema, dict) else {"type": "object", "properties": {}},
                    )
                )

            managed.stack = stack
            managed.session = session
            managed.tools = discovered
            managed.connected = True
            managed.error = None
            logger.info("Connected to MCP server '%s' (%d tools).", cfg.name, len(discovered))
            return managed

        except Exception as exc:
            try:
                await stack.aclose()
            except Exception:
                pass
            managed.connected = False
            managed.error = f"{type(exc).__name__}: {exc}"
            logger.warning("Failed connecting to MCP server '%s': %s", cfg.name, managed.error)
            return managed

    async def _disconnect_session_async(self, managed: Optional[_ManagedSession]) -> None:
        """Close an active MCP session's AsyncExitStack safely."""
        if managed and managed.stack is not None:
            try:
                await managed.stack.aclose()
            except Exception as exc:
                logger.debug("Error closing MCP server '%s': %s", managed.config.name, exc)
            finally:
                managed.stack = None
                managed.session = None
                managed.connected = False

    def connect_all(self, timeout: float = 20.0) -> None:
        """Connect to all enabled MCP servers from config."""
        with self._lock:
            configs = list(self._configs.values())

        for cfg in configs:
            self.connect_server(cfg.name, timeout=timeout)

    def connect_server(self, name: str, timeout: float = 20.0) -> McpServerStatus:
        """Connect or reconnect a single configured MCP server."""
        with self._lock:
            cfg = self._configs.get(name)
            prev = self._sessions.pop(name, None)

        if prev is not None:
            try:
                self._run_coro(self._disconnect_session_async(prev), timeout=10.0)
            except Exception:
                pass

        if cfg is None:
            raise KeyError(f"MCP server '{name}' is not configured.")

        try:
            managed = self._run_coro(self._connect_server_async(cfg), timeout=timeout)
        except Exception as exc:
            managed = _ManagedSession(cfg)
            managed.connected = False
            managed.error = f"{type(exc).__name__}: {exc}"

        with self._lock:
            self._sessions[name] = managed
        return self._to_status(managed)

    def upsert_server(self, cfg: McpServerConfig, connect_now: bool = True) -> McpServerStatus:
        """Add or update an MCP server configuration and optionally connect."""
        with self._lock:
            self._configs[cfg.name] = cfg
        self.save_configs()
        if connect_now:
            return self.connect_server(cfg.name)
        return McpServerStatus(
            name=cfg.name,
            transport=cfg.transport,
            enabled=cfg.enabled,
            connected=False,
            command=cfg.command,
            args=cfg.args,
            url=cfg.url,
        )

    def remove_server(self, name: str) -> bool:
        """Disconnect and remove an MCP server from configuration."""
        with self._lock:
            existed = name in self._configs
            self._configs.pop(name, None)
            prev = self._sessions.pop(name, None)

        if prev is not None:
            try:
                self._run_coro(self._disconnect_session_async(prev), timeout=10.0)
            except Exception:
                pass

        if existed:
            self.save_configs()
        return existed

    def disconnect_all(self) -> None:
        """Close all connected MCP sessions cleanly (called during app shutdown)."""
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()

        for s in sessions:
            try:
                self._run_coro(self._disconnect_session_async(s), timeout=10.0)
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Tool discovery & invocation
    # ------------------------------------------------------------------

    @staticmethod
    def _to_status(managed: _ManagedSession) -> McpServerStatus:
        cfg = managed.config
        return McpServerStatus(
            name=cfg.name,
            transport=cfg.transport,
            enabled=cfg.enabled,
            connected=managed.connected,
            error=managed.error,
            command=cfg.command,
            args=list(cfg.args or []),
            url=cfg.url,
            tools=list(managed.tools),
        )

    def list_server_statuses(self) -> List[McpServerStatus]:
        """Return runtime status for every configured MCP server."""
        with self._lock:
            statuses: List[McpServerStatus] = []
            for name, cfg in self._configs.items():
                managed = self._sessions.get(name)
                if managed is not None:
                    statuses.append(self._to_status(managed))
                else:
                    statuses.append(
                        McpServerStatus(
                            name=cfg.name,
                            transport=cfg.transport,
                            enabled=cfg.enabled,
                            connected=False,
                            command=cfg.command,
                            args=list(cfg.args or []),
                            url=cfg.url,
                        )
                    )
            return statuses

    def list_all_tools(self) -> List[McpToolSchema]:
        """Return all discovered tools across connected MCP servers."""
        tools: List[McpToolSchema] = []
        with self._lock:
            for managed in self._sessions.values():
                if managed.connected:
                    tools.extend(managed.tools)
        return tools

    def call_tool(
        self,
        server_name: str,
        tool_name: str,
        arguments: Optional[Dict[str, Any]] = None,
        timeout: float = 30.0,
    ) -> McpCallResult:
        """Invoke a tool on a connected MCP server synchronously."""
        with self._lock:
            managed = self._sessions.get(server_name)

        if not managed or not managed.connected or managed.session is None:
            return McpCallResult(
                tool_name=f"mcp__{server_name}__{tool_name}",
                success=False,
                is_error=True,
                output=f"MCP server '{server_name}' is not connected.",
            )

        async def _invoke() -> Any:
            return await managed.session.call_tool(tool_name, arguments=arguments or {})

        try:
            res = self._run_coro(_invoke(), timeout=timeout)
            is_err = bool(getattr(res, "isError", False))
            chunks: List[str] = []
            for item in getattr(res, "content", []) or []:
                text = getattr(item, "text", None)
                if text is not None:
                    chunks.append(str(text))
                else:
                    chunks.append(str(item))
            output_text = "\n".join(chunks).strip() or "(no output)"
            return McpCallResult(
                tool_name=f"mcp__{server_name}__{tool_name}",
                success=not is_err,
                is_error=is_err,
                output=output_text,
            )
        except Exception as exc:
            return McpCallResult(
                tool_name=f"mcp__{server_name}__{tool_name}",
                success=False,
                is_error=True,
                output=f"MCP tool execution failed: {type(exc).__name__}: {exc}",
            )


_mcp_manager_singleton: Optional[McpClientManager] = None
_singleton_lock = threading.Lock()


def get_mcp_manager() -> McpClientManager:
    """Return the process-wide McpClientManager singleton."""
    global _mcp_manager_singleton
    with _singleton_lock:
        if _mcp_manager_singleton is None:
            _mcp_manager_singleton = McpClientManager()
        return _mcp_manager_singleton
