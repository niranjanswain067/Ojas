import React, { useCallback, useEffect, useState } from 'react';
import { Plug, Plus, RefreshCw, Trash2, Wrench, CheckCircle2, XCircle } from 'lucide-react';
import {
  deleteMcpServer,
  listMcpServers,
  reconnectMcpServer,
  upsertMcpServer,
  type McpServerStatus,
  type McpToolSchema,
} from '../../api/mcp';

export const McpServersCard: React.FC = () => {
  const [servers, setServers] = useState<McpServerStatus[]>([]);
  const [builtinTools, setBuiltinTools] = useState<McpToolSchema[]>([]);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Add server form
  const [name, setName] = useState('');
  const [transport, setTransport] = useState<'stdio' | 'http'>('stdio');
  const [command, setCommand] = useState('');
  const [argsText, setArgsText] = useState('');
  const [url, setUrl] = useState('');

  const loadServers = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await listMcpServers();
      setServers(Array.isArray(res?.servers) ? res.servers : []);
      setBuiltinTools(Array.isArray(res?.builtin_tools) ? res.builtin_tools : []);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadServers();
  }, [loadServers]);

  const handleAddServer = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;

    setSubmitting(true);
    setError(null);
    try {
      const parsedArgs = argsText
        .split(/\s+/)
        .map((s) => s.trim())
        .filter(Boolean);

      await upsertMcpServer({
        name: name.trim(),
        transport,
        command: transport === 'stdio' ? command.trim() : null,
        args: transport === 'stdio' ? parsedArgs : [],
        env: {},
        url: transport === 'http' ? url.trim() : null,
        enabled: true,
      });

      setName('');
      setCommand('');
      setArgsText('');
      setUrl('');
      await loadServers();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSubmitting(false);
    }
  };

  const handleReconnect = async (serverName: string) => {
    setError(null);
    try {
      await reconnectMcpServer(serverName);
      await loadServers();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const handleDelete = async (serverName: string) => {
    setError(null);
    try {
      await deleteMcpServer(serverName);
      await loadServers();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <section className="bg-surface border border-border rounded-xl p-5 space-y-5">
      <div className="flex items-center justify-between gap-2 border-b border-border pb-3">
        <div>
          <h2 className="text-base font-semibold text-text flex items-center gap-2">
            <Plug className="text-primary" size={18} />
            <span>MCP Client &amp; Agent Tools</span>
          </h2>
          <p className="text-xs text-muted mt-0.5">
            Connect local stdio or HTTP MCP servers to extend the MCP Agent alongside built-in workspace tools.
          </p>
        </div>
        <button
          type="button"
          onClick={loadServers}
          disabled={loading}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border border-border bg-bg hover:bg-surface text-text transition-colors disabled:opacity-50"
        >
          <RefreshCw size={13} className={loading ? 'animate-spin' : ''} />
          <span>Refresh</span>
        </button>
      </div>

      {error && (
        <div className="p-3 rounded-lg text-xs bg-red-500/10 border border-red-500/30 text-red-400">
          {error}
        </div>
      )}

      {/* Built-in Tools Summary */}
      <div className="space-y-2">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-muted flex items-center gap-1.5">
          <Wrench size={13} />
          <span>Built-in Ojas Workspace Tools ({builtinTools.length})</span>
        </h3>
        <div className="flex flex-wrap gap-2">
          {builtinTools.map((t) => (
            <span
              key={t.name}
              title={t.description}
              className="px-2.5 py-1 rounded-md text-xs font-mono bg-bg border border-border text-text"
            >
              {t.name}
            </span>
          ))}
        </div>
      </div>

      {/* Connected / Configured External MCP Servers */}
      <div className="space-y-2">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-muted">
          External MCP Servers ({servers.length})
        </h3>
        {servers.length === 0 ? (
          <p className="text-xs text-muted italic">
            No external MCP servers configured yet. Add one below (optional).
          </p>
        ) : (
          <div className="space-y-2">
            {servers.map((srv) => (
              <div
                key={srv.name}
                className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 p-3 rounded-lg bg-bg border border-border"
              >
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <span className="text-sm font-medium text-text">{srv.name}</span>
                    <span className="text-[11px] px-1.5 py-0.5 rounded bg-surface border border-border text-muted uppercase">
                      {srv.transport}
                    </span>
                    {srv.connected ? (
                      <span className="inline-flex items-center gap-1 text-[11px] text-emerald-400">
                        <CheckCircle2 size={12} /> Connected ({srv.tools.length} tools)
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-[11px] text-amber-400">
                        <XCircle size={12} /> Disconnected
                      </span>
                    )}
                  </div>
                  <div className="text-[11px] font-mono text-muted">
                    {srv.transport === 'stdio'
                      ? `${srv.command || ''} ${(srv.args || []).join(' ')}`.trim()
                      : srv.url}
                  </div>
                  {srv.error && <div className="text-[11px] text-red-400">{srv.error}</div>}
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => handleReconnect(srv.name)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 text-xs rounded border border-border hover:bg-surface text-text"
                  >
                    <RefreshCw size={12} /> Reconnect
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDelete(srv.name)}
                    className="inline-flex items-center gap-1 px-2.5 py-1 text-xs rounded border border-red-500/30 text-red-400 hover:bg-red-500/10"
                  >
                    <Trash2 size={12} /> Remove
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Add Server Form */}
      <form onSubmit={handleAddServer} className="pt-3 border-t border-border space-y-3">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-muted">
          Add External MCP Server
        </h3>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Server name (e.g. filesystem)"
            required
            className="px-3 py-2 text-xs rounded-lg bg-bg border border-border text-text focus:outline-none focus:border-primary"
          />
          <select
            value={transport}
            onChange={(e) => setTransport(e.target.value as 'stdio' | 'http')}
            className="px-3 py-2 text-xs rounded-lg bg-bg border border-border text-text focus:outline-none focus:border-primary"
          >
            <option value="stdio">stdio (local command)</option>
            <option value="http">http (Streamable HTTP)</option>
          </select>

          {transport === 'stdio' ? (
            <input
              type="text"
              value={command}
              onChange={(e) => setCommand(e.target.value)}
              placeholder="Command (e.g. npx or python)"
              required
              className="px-3 py-2 text-xs rounded-lg bg-bg border border-border text-text focus:outline-none focus:border-primary"
            />
          ) : (
            <input
              type="url"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="http://127.0.0.1:8080/mcp"
              required
              className="px-3 py-2 text-xs rounded-lg bg-bg border border-border text-text focus:outline-none focus:border-primary"
            />
          )}
        </div>

        {transport === 'stdio' && (
          <input
            type="text"
            value={argsText}
            onChange={(e) => setArgsText(e.target.value)}
            placeholder="Arguments separated by spaces (e.g. -m my_mcp_server)"
            className="w-full px-3 py-2 text-xs rounded-lg bg-bg border border-border text-text focus:outline-none focus:border-primary"
          />
        )}

        <button
          type="submit"
          disabled={submitting || !name.trim()}
          className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-medium rounded-lg bg-primary text-white hover:opacity-90 disabled:opacity-50"
        >
          <Plus size={14} />
          <span>{submitting ? 'Connecting…' : 'Add & Connect MCP Server'}</span>
        </button>
      </form>
    </section>
  );
};
