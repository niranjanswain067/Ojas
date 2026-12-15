/**
 * Interactive Terminal / Run Console component for Ojas Workspace.
 * Executes commands inside the project's workspace directory via
 * POST /api/projects/{projectId}/terminal/exec.
 */

import React, { useEffect, useRef, useState } from 'react';
import { Loader2, Play, Trash2 } from 'lucide-react';
import { execTerminalCommand } from '../../api/files';

interface TerminalEntry {
  id: string;
  command: string;
  stdout: string;
  stderr: string;
  exitCode: number;
  durationMs: number;
}

interface TerminalViewProps {
  projectId: string;
}

export const TerminalView: React.FC<TerminalViewProps> = ({ projectId }) => {
  const [command, setCommand] = useState('');
  const [entries, setEntries] = useState<TerminalEntry[]>([]);
  const [history, setHistory] = useState<string[]>([]);
  const [historyIdx, setHistoryIdx] = useState<number>(-1);
  const [isRunning, setIsRunning] = useState(false);

  const endRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [entries, isRunning]);

  const runCommand = async (rawCmd: string) => {
    const trimmed = rawCmd.trim();
    if (!trimmed || isRunning) return;

    if (trimmed === 'clear' || trimmed === 'cls') {
      setEntries([]);
      setCommand('');
      return;
    }

    setHistory((prev) => [trimmed, ...prev.filter((c) => c !== trimmed)].slice(0, 50));
    setHistoryIdx(-1);
    setCommand('');
    setIsRunning(true);

    try {
      const res = await execTerminalCommand(projectId, trimmed);
      setEntries((prev) => [
        ...prev,
        {
          id: `${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
          command: res.command,
          stdout: res.stdout,
          stderr: res.stderr,
          exitCode: res.exit_code,
          durationMs: res.duration_ms,
        },
      ]);
    } catch (err: any) {
      setEntries((prev) => [
        ...prev,
        {
          id: `${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
          command: trimmed,
          stdout: '',
          stderr: err?.detail || err?.message || 'Failed to execute command.',
          exitCode: 1,
          durationMs: 0,
        },
      ]);
    } finally {
      setIsRunning(false);
      setTimeout(() => inputRef.current?.focus(), 0);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      void runCommand(command);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      if (history.length === 0) return;
      const nextIdx = Math.min(historyIdx + 1, history.length - 1);
      setHistoryIdx(nextIdx);
      setCommand(history[nextIdx]);
    } else if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (historyIdx <= 0) {
        setHistoryIdx(-1);
        setCommand('');
      } else {
        const nextIdx = historyIdx - 1;
        setHistoryIdx(nextIdx);
        setCommand(history[nextIdx]);
      }
    }
  };

  return (
    <div
      className="flex flex-col h-full font-mono text-xs select-text"
      onClick={() => inputRef.current?.focus()}
    >
      {/* Quick-Run Bar */}
      <div className="flex items-center justify-between gap-2 pb-2 mb-2 border-b border-neutral-800/80">
        <div className="flex items-center gap-1.5 flex-wrap">
          <span className="text-[10px] uppercase tracking-wider text-neutral-500 mr-1">
            Quick Run:
          </span>
          <button
            type="button"
            disabled={isRunning}
            onClick={() => void runCommand('python main.py')}
            className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-neutral-800 hover:bg-neutral-700 text-emerald-300 text-[11px] disabled:opacity-50"
          >
            <Play className="w-2.5 h-2.5" /> python main.py
          </button>
          <button
            type="button"
            disabled={isRunning}
            onClick={() => void runCommand('node script.js')}
            className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-neutral-800 hover:bg-neutral-700 text-amber-300 text-[11px] disabled:opacity-50"
          >
            <Play className="w-2.5 h-2.5" /> node script.js
          </button>
          <button
            type="button"
            disabled={isRunning}
            onClick={() => void runCommand('pytest')}
            className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-neutral-800 hover:bg-neutral-700 text-sky-300 text-[11px] disabled:opacity-50"
          >
            <Play className="w-2.5 h-2.5" /> pytest
          </button>
        </div>

        {entries.length > 0 && (
          <button
            type="button"
            onClick={() => setEntries([])}
            className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-neutral-400 hover:text-white hover:bg-neutral-800 text-[11px]"
            title="Clear terminal"
          >
            <Trash2 className="w-3 h-3" /> Clear
          </button>
        )}
      </div>

      {/* Output History */}
      <div className="flex-1 overflow-y-auto space-y-2.5 pr-1">
        {entries.length === 0 && (
          <div className="text-neutral-500 text-[11px]">
            Workspace terminal ready. Type a command (e.g. <code>python main.py</code>,{' '}
            <code>node script.js</code>, <code>pytest</code>, <code>dir</code>) and press Enter.
          </div>
        )}

        {entries.map((entry) => (
          <div key={entry.id} className="space-y-1">
            <div className="flex items-center justify-between gap-2">
              <div className="text-sky-400">
                <span className="text-emerald-400 mr-1.5">$</span>
                {entry.command}
              </div>
              <span
                className={`text-[10px] px-1.5 py-0.2 rounded ${
                  entry.exitCode === 0
                    ? 'bg-emerald-950/70 text-emerald-400'
                    : 'bg-rose-950/70 text-rose-400'
                }`}
              >
                exit {entry.exitCode} · {entry.durationMs}ms
              </span>
            </div>
            {entry.stdout && (
              <pre className="whitespace-pre-wrap break-words text-neutral-200 pl-3">
                {entry.stdout}
              </pre>
            )}
            {entry.stderr && (
              <pre className="whitespace-pre-wrap break-words text-rose-400 pl-3">
                {entry.stderr}
              </pre>
            )}
          </div>
        ))}

        {isRunning && (
          <div className="flex items-center gap-1.5 text-sky-400 text-[11px]">
            <Loader2 className="w-3 h-3 animate-spin" />
            <span>Running command...</span>
          </div>
        )}
        <div ref={endRef} />
      </div>

      {/* Prompt Input */}
      <div className="flex items-center gap-2 pt-2 mt-1 border-t border-neutral-800/80">
        <span className="text-emerald-400 font-bold">$</span>
        <input
          ref={inputRef}
          type="text"
          value={command}
          onChange={(e) => setCommand(e.target.value)}
          onKeyDown={handleKeyDown}
          disabled={isRunning}
          placeholder="Enter command to run in workspace..."
          className="flex-1 bg-transparent text-neutral-100 placeholder:text-neutral-500 focus:outline-none text-xs"
        />
      </div>
    </div>
  );
};
