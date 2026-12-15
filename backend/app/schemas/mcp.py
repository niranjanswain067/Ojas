"""
Schemas for MCP (Model Context Protocol) server configuration, tool discovery, and execution.
"""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class McpServerConfig(BaseModel):
    """Configuration for a single external MCP server."""

    name: str = Field(..., min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_\-]+$")
    transport: Literal["stdio", "http"] = Field(default="stdio", description="Transport protocol")
    command: Optional[str] = Field(default=None, description="Executable command for stdio transport")
    args: List[str] = Field(default_factory=list, description="CLI arguments for stdio transport")
    env: Dict[str, str] = Field(default_factory=dict, description="Environment variables for stdio process")
    url: Optional[str] = Field(default=None, description="Endpoint URL for Streamable HTTP transport")
    enabled: bool = Field(default=True, description="Whether this server should connect")


class McpToolSchema(BaseModel):
    """Normalized tool schema exposed to the LLM and UI."""

    name: str
    server_name: str
    description: str = ""
    input_schema: Dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}})


class McpServerStatus(BaseModel):
    """Runtime connection status and discovered tools for an MCP server."""

    name: str
    transport: Literal["stdio", "http"]
    enabled: bool
    connected: bool
    error: Optional[str] = None
    command: Optional[str] = None
    args: List[str] = Field(default_factory=list)
    url: Optional[str] = None
    tools: List[McpToolSchema] = Field(default_factory=list)


class McpServersListResponse(BaseModel):
    """Response listing all configured MCP servers and built-in tools count."""

    servers: List[McpServerStatus] = Field(default_factory=list)
    builtin_tools: List[McpToolSchema] = Field(default_factory=list)


class McpCallResult(BaseModel):
    """Normalized result of invoking a built-in or MCP tool."""

    tool_name: str
    success: bool
    output: str
    is_error: bool = False
