"""
MCP Server Management API router.

Endpoints:
    GET    /api/mcp/servers                 - List configured MCP servers and built-in tools
    POST   /api/mcp/servers                 - Add or update an MCP server and connect
    DELETE /api/mcp/servers/{name}          - Disconnect and remove an MCP server
    POST   /api/mcp/servers/{name}/reconnect - Reconnect an MCP server and refresh its tools
"""

import logging
from fastapi import APIRouter, HTTPException, status

from backend.app.mcp.builtin_tools import BuiltinWorkspaceTools
from backend.app.mcp.client import get_mcp_manager
from backend.app.schemas.mcp import McpServerConfig, McpServerStatus, McpServersListResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/mcp", tags=["mcp"])


@router.get(
    "/servers",
    response_model=McpServersListResponse,
    summary="List MCP servers and built-in agent tools",
)
def list_mcp_servers() -> McpServersListResponse:
    mgr = get_mcp_manager()
    return McpServersListResponse(
        servers=mgr.list_server_statuses(),
        builtin_tools=BuiltinWorkspaceTools.get_schemas(),
    )


@router.post(
    "/servers",
    response_model=McpServerStatus,
    status_code=status.HTTP_201_CREATED,
    summary="Add or update an MCP server configuration",
)
def upsert_mcp_server(cfg: McpServerConfig) -> McpServerStatus:
    if cfg.transport == "stdio" and not (cfg.command and cfg.command.strip()):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A 'command' is required for stdio MCP servers.",
        )
    if cfg.transport == "http" and not (cfg.url and cfg.url.strip()):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="A 'url' is required for HTTP MCP servers.",
        )
    mgr = get_mcp_manager()
    return mgr.upsert_server(cfg, connect_now=True)


@router.delete(
    "/servers/{name}",
    summary="Remove an MCP server",
)
def delete_mcp_server(name: str) -> dict:
    mgr = get_mcp_manager()
    removed = mgr.remove_server(name)
    if not removed:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"MCP server '{name}' not found.",
        )
    return {"removed": True, "name": name}


@router.post(
    "/servers/{name}/reconnect",
    response_model=McpServerStatus,
    summary="Reconnect a configured MCP server",
)
def reconnect_mcp_server(name: str) -> McpServerStatus:
    mgr = get_mcp_manager()
    try:
        return mgr.connect_server(name)
    except KeyError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"MCP server '{name}' not found.",
        )
