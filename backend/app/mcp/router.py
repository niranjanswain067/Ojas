"""
Unified ToolRegistry merging built-in Ojas workspace tools and external
connected MCP server tools for use in LLM tool-calling loops.
"""

from typing import Any, Dict, List, Optional, Tuple

from backend.app.mcp.builtin_tools import BuiltinWorkspaceTools
from backend.app.mcp.client import McpClientManager, get_mcp_manager
from backend.app.schemas.mcp import McpCallResult, McpToolSchema


class ToolRegistry:
    """
    Discovers all available tools (built-in + external MCP servers) and
    routes tool calls safely to the right backend.
    """

    def __init__(
        self,
        project_id: str,
        search_engine: Optional[Any] = None,
        mcp_manager: Optional[McpClientManager] = None,
    ) -> None:
        self.builtin = BuiltinWorkspaceTools(project_id=project_id, search_engine=search_engine)
        self.mcp_manager = mcp_manager or get_mcp_manager()

    def list_tools(self) -> List[McpToolSchema]:
        """Return built-in tools plus namespaced external MCP tools."""
        all_tools = list(self.builtin.get_schemas())
        for ext in self.mcp_manager.list_all_tools():
            all_tools.append(
                McpToolSchema(
                    name=f"mcp__{ext.server_name}__{ext.name}",
                    server_name=ext.server_name,
                    description=f"[MCP:{ext.server_name}] {ext.description}".strip(),
                    input_schema=ext.input_schema,
                )
            )
        return all_tools

    def get_openai_tools(self) -> List[Dict[str, Any]]:
        """Convert tools into OpenAI / llama.cpp `tools` schema list."""
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.input_schema or {"type": "object", "properties": {}},
                },
            }
            for t in self.list_tools()
        ]

    @staticmethod
    def _parse_mcp_name(namespaced: str) -> Optional[Tuple[str, str]]:
        """Parse 'mcp__<server>__<tool>' into (server_name, tool_name)."""
        if not namespaced.startswith("mcp__"):
            return None
        parts = namespaced.split("__", 2)
        if len(parts) != 3 or not parts[1] or not parts[2]:
            return None
        return parts[1], parts[2]

    def execute_tool(self, tool_name: str, arguments: Optional[Dict[str, Any]] = None) -> McpCallResult:
        """Dispatch a tool call to either built-in workspace tools or an MCP server."""
        if self.builtin.has_tool(tool_name):
            return self.builtin.execute(tool_name, arguments)

        parsed = self._parse_mcp_name(tool_name)
        if parsed is not None:
            server_name, real_tool = parsed
            return self.mcp_manager.call_tool(server_name, real_tool, arguments=arguments)

        return McpCallResult(
            tool_name=tool_name,
            success=False,
            is_error=True,
            output=f"Tool '{tool_name}' is not registered or connected.",
        )
