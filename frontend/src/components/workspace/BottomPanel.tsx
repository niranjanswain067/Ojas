/**
 * BottomPanel component for Ojas Workspace.
 * Hosts live execution Logs and an interactive Workspace Terminal.
 */

import React from 'react';
import { Terminal, SquareTerminal, ChevronUp, ChevronDown } from 'lucide-react';
import type { BottomPanelTab } from '../../store/uiStore';
import { useRunStore } from '../../store/runStore';
import { LogView } from './LogView';
import { TerminalView } from './TerminalView';

interface BottomPanelProps {
  projectId?: string;
  currentTab: BottomPanelTab;
  onTabChange: (tab: BottomPanelTab) => void;
  isOpen: boolean;
  onToggleOpen: () => void;
  logs?: Array<{ timestamp: string; message: string; level?: 'info' | 'warn' | 'error' }>;
  onSelectTest?: (testName: string) => void;
  onSelectBug?: (filePath: string, functionName?: string | null) => void;
}

export const BottomPanel: React.FC<BottomPanelProps> = ({
  projectId = 'default-project',
  currentTab,
  onTabChange,
  isOpen,
  onToggleOpen,
  logs: propLogs,
}) => {
  const storeLogs = useRunStore((s) => s.logs);
  const logs = propLogs || storeLogs;
  return (
    <div className="flex flex-col h-full bg-neutral-950 border-t border-neutral-800 text-neutral-300 overflow-hidden select-none">
      {/* Panel Tab Header */}
      <div className="flex items-center justify-between px-2 bg-neutral-900 border-b border-neutral-800 h-9">
        <div className="flex items-center gap-1 h-full">
          <button
            type="button"
            onClick={() => onTabChange('logs')}
            className={`flex items-center gap-1.5 px-3 h-full text-xs font-medium border-b-2 transition-colors ${
              currentTab === 'logs'
                ? 'border-sky-500 text-white bg-neutral-800/60'
                : 'border-transparent text-neutral-400 hover:text-white'
            }`}
          >
            <Terminal className="w-3.5 h-3.5 text-sky-400" />
            <span>Logs</span>
          </button>

          <button
            type="button"
            onClick={() => onTabChange('terminal')}
            className={`flex items-center gap-1.5 px-3 h-full text-xs font-medium border-b-2 transition-colors ${
              currentTab === 'terminal'
                ? 'border-emerald-500 text-white bg-neutral-800/60'
                : 'border-transparent text-neutral-400 hover:text-white'
            }`}
          >
            <SquareTerminal className="w-3.5 h-3.5 text-emerald-400" />
            <span>Terminal</span>
          </button>
        </div>

        <button
          type="button"
          onClick={onToggleOpen}
          title={isOpen ? 'Collapse Bottom Panel' : 'Expand Bottom Panel'}
          className="p-1 text-neutral-400 hover:text-white hover:bg-neutral-800 rounded transition-colors"
        >
          {isOpen ? <ChevronDown className="w-4 h-4" /> : <ChevronUp className="w-4 h-4" />}
        </button>
      </div>

      {/* Panel Content (Visible when open) */}
      {isOpen && (
        <div className="flex-1 overflow-y-auto p-2.5 font-mono text-xs">
          {currentTab === 'terminal' ? (
            <TerminalView projectId={projectId} />
          ) : (
            <LogView logs={logs} />
          )}
        </div>
      )}
    </div>
  );
};
