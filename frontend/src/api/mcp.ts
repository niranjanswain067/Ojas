/**
 * API client helpers for managing external MCP servers and inspecting built-in tools.
 */

import { apiDelete, apiGet, apiPost } from './client';

export interface McpToolSchema {
  name: string;
  server_name: string;
  description: string;
  input_schema: Record<string, unknown>;
}

export interface McpServerConfig {
  name: string;
  transport: 'stdio' | 'http';
  command?: string | null;
  args: string[];
  env: Record<string, string>;
  url?: string | null;
  enabled: boolean;
}

export interface McpServerStatus {
  name: string;
  transport: 'stdio' | 'http';
  enabled: boolean;
  connected: boolean;
  error?: string | null;
  command?: string | null;
  args: string[];
  url?: string | null;
  tools: McpToolSchema[];
}

export interface McpServersListResponse {
  servers: McpServerStatus[];
  builtin_tools: McpToolSchema[];
}

export function listMcpServers(): Promise<McpServersListResponse> {
  return apiGet<McpServersListResponse>('/mcp/servers');
}

export function upsertMcpServer(cfg: McpServerConfig): Promise<McpServerStatus> {
  return apiPost<McpServerStatus>('/mcp/servers', cfg);
}

export function deleteMcpServer(name: string): Promise<{ removed: boolean; name: string }> {
  return apiDelete<{ removed: boolean; name: string }>(`/mcp/servers/${encodeURIComponent(name)}`);
}

export function reconnectMcpServer(name: string): Promise<McpServerStatus> {
  return apiPost<McpServerStatus>(`/mcp/servers/${encodeURIComponent(name)}/reconnect`);
}
