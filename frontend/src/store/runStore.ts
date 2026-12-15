/**
 * Zustand store for tracking current execution run state, stage stepper,
 * live SSE event stream, plan review modal, and execution logs.
 */

import { create } from 'zustand';
import type { TestResult } from '../api/tests';
import type { BugReport } from '../api/bugs';

export type RunStatus = 'idle' | 'queued' | 'running' | 'completed' | 'failed' | 'cancelled';
export type RunType = 'plan' | 'develop' | 'test' | 'fix_loop' | 'agent' | 'edit' | 'mcp_agent' | null;

export interface LogEntry {
  timestamp: string;
  message: string;
  level?: 'info' | 'warn' | 'error';
}

export interface DiffData {
  original: string;
  modified: string;
  filePath: string;
}

export interface ToolEventItem {
  id: string;
  tool: string;
  argsPreview: string;
  status: 'running' | 'done' | 'error';
  outputPreview?: string;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  tools: ToolEventItem[];
  timestamp: string;
}

export interface RunState {
  activeRunId: string | null;
  runType: RunType;
  status: RunStatus;
  currentStage: string;
  currentStageIndex: number;
  activeFile: string | null;
  iteration: number;
  iterationLimit: number;
  planText: string | null;
  isPlanReviewOpen: boolean;
  logs: LogEntry[];
  filesGenerated: string[];
  testResults: TestResult[];
  bugReports: BugReport[];
  fixLoopStopReason: string | null;
  failingTestsCount: number;
  diffData: DiffData | null;
  pendingDiffs: Record<string, DiffData>;
  error: string | null;
  modelOutput: string;
  chatMessages: ChatMessage[];

  // Actions
  startRun: (runId: string, runType: RunType, prompt?: string) => void;
  addUserChatMessage: (content: string) => void;
  appendAssistantChatText: (text: string) => void;
  addChatToolCall: (tool: string, argsPreview: string) => void;
  resolveChatToolResult: (tool: string, success: boolean, outputPreview: string) => void;
  clearChatMessages: () => void;
  setStage: (stage: string, stageIndex?: number) => void;
  setActiveFile: (filePath: string | null) => void;
  setPlan: (planText: string | null) => void;
  setPlanReviewOpen: (isOpen: boolean) => void;
  addLog: (message: string, level?: 'info' | 'warn' | 'error') => void;
  addGeneratedFile: (filePath: string) => void;
  setTestResults: (results: TestResult[]) => void;
  addTestResult: (result: TestResult) => void;
  setBugReports: (bugs: BugReport[]) => void;
  addBugReport: (bug: BugReport) => void;
  setDiffData: (diff: DiffData | null) => void;
  upsertPendingDiff: (diff: DiffData) => void;
  removePendingDiff: (filePath: string) => void;
  clearPendingDiffs: () => void;
  setFixLoopStopReason: (reason: string | null) => void;
  setIteration: (iteration: number) => void;
  appendModelOutput: (token: string) => void;
  clearModelOutput: () => void;
  completeRun: (status: RunStatus, error?: string, stopReason?: string) => void;
  reset: () => void;
}

const STAGE_ORDER: Record<string, number> = {
  idle: 0,
  index: 0,
  indexing: 0,
  plan: 1,
  planning: 1,
  generate: 2,
  generating: 2,
  check: 3,
  checking: 3,
  test: 4,
  testing: 4,
  fix: 5,
  fixing: 5,
  done: 6,
  completed: 6,
};

function formatTimestamp(): string {
  const d = new Date();
  return d.toTimeString().split(' ')[0];
}

export const useRunStore = create<RunState>((set) => ({
  activeRunId: null,
  runType: null,
  status: 'idle',
  currentStage: 'Idle',
  currentStageIndex: 0,
  activeFile: null,
  iteration: 0,
  iterationLimit: 5,
  planText: null,
  isPlanReviewOpen: false,
  logs: [
    {
      timestamp: formatTimestamp(),
      message: 'Workspace initialized. Ready for execution.',
      level: 'info',
    },
  ],
  filesGenerated: [],
  testResults: [],
  bugReports: [],
  fixLoopStopReason: null,
  failingTestsCount: 0,
  diffData: null,
  pendingDiffs: {},
  error: null,
  modelOutput: '',
  chatMessages: [],

  addUserChatMessage: (content: string) =>
    set((state) => ({
      chatMessages: [
        ...state.chatMessages,
        {
          id: `u_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
          role: 'user',
          content,
          tools: [],
          timestamp: formatTimestamp(),
        },
        {
          id: `a_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
          role: 'assistant',
          content: '',
          tools: [],
          timestamp: formatTimestamp(),
        },
      ],
    })),

  appendAssistantChatText: (text: string) =>
    set((state) => {
      const msgs = [...state.chatMessages];
      const last = msgs[msgs.length - 1];
      if (!last || last.role !== 'assistant') {
        msgs.push({
          id: `a_${Date.now()}`,
          role: 'assistant',
          content: text,
          tools: [],
          timestamp: formatTimestamp(),
        });
      } else {
        msgs[msgs.length - 1] = {
          ...last,
          content: last.content ? `${last.content}${text}` : text,
        };
      }
      return { chatMessages: msgs };
    }),

  addChatToolCall: (tool: string, argsPreview: string) =>
    set((state) => {
      const msgs = [...state.chatMessages];
      let last = msgs[msgs.length - 1];
      if (!last || last.role !== 'assistant') {
        last = {
          id: `a_${Date.now()}`,
          role: 'assistant',
          content: '',
          tools: [],
          timestamp: formatTimestamp(),
        };
        msgs.push(last);
      }
      const nextTool: ToolEventItem = {
        id: `t_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`,
        tool,
        argsPreview,
        status: 'running',
      };
      msgs[msgs.length - 1] = {
        ...last,
        tools: [...last.tools, nextTool],
      };
      return { chatMessages: msgs };
    }),

  resolveChatToolResult: (tool: string, success: boolean, outputPreview: string) =>
    set((state) => {
      const msgs = [...state.chatMessages];
      const last = msgs[msgs.length - 1];
      if (!last || last.role !== 'assistant') return {};
      const tools = [...last.tools];
      const idx = [...tools].reverse().findIndex((t) => t.tool === tool && t.status === 'running');
      if (idx !== -1) {
        const realIdx = tools.length - 1 - idx;
        tools[realIdx] = {
          ...tools[realIdx],
          status: success ? 'done' : 'error',
          outputPreview,
        };
      }
      msgs[msgs.length - 1] = { ...last, tools };
      return { chatMessages: msgs };
    }),

  clearChatMessages: () => set({ chatMessages: [] }),

  startRun: (runId: string, runType: RunType, prompt?: string) =>
    set((state) => ({
      activeRunId: runId,
      runType,
      status: 'running',
      currentStage: runType === 'plan' ? 'Plan' : runType === 'test' ? 'Test' : runType === 'fix_loop' ? 'Fix' : 'Generate',
      currentStageIndex: runType === 'plan' ? 1 : runType === 'test' ? 4 : runType === 'fix_loop' ? 5 : 2,
      activeFile: null,
      error: null,
      fixLoopStopReason: null,
      logs: [
        ...state.logs,
        {
          timestamp: formatTimestamp(),
          message: `Started ${runType} run [${runId}]${prompt ? `: "${prompt.slice(0, 60)}..."` : ''}`,
          level: 'info',
        },
      ],
    })),

  setStage: (stage: string, stageIndex?: number) =>
    set((state) => {
      const normalized = stage.toLowerCase();
      const idx = stageIndex !== undefined ? stageIndex : (STAGE_ORDER[normalized] ?? state.currentStageIndex);
      const displayStage = stage ? stage.charAt(0).toUpperCase() + stage.slice(1) : stage;
      return {
        currentStage: displayStage,
        currentStageIndex: idx,
      };
    }),

  setActiveFile: (filePath: string | null) => set({ activeFile: filePath }),

  setPlan: (planText: string | null) =>
    set({
      planText,
      isPlanReviewOpen: Boolean(planText),
    }),

  setPlanReviewOpen: (isOpen: boolean) => set({ isPlanReviewOpen: isOpen }),

  addLog: (message: string, level: 'info' | 'warn' | 'error' = 'info') =>
    set((state) => ({
      logs: [
        ...state.logs,
        {
          timestamp: formatTimestamp(),
          message,
          level,
        },
      ],
    })),

  addGeneratedFile: (filePath: string) =>
    set((state) => {
      if (state.filesGenerated.includes(filePath)) return state;
      return { filesGenerated: [...state.filesGenerated, filePath] };
    }),

  setTestResults: (results: TestResult[]) =>
    set({
      testResults: results,
      failingTestsCount: results.filter((r) => r.result === 'failed' || r.result === 'error').length,
    }),

  addTestResult: (result: TestResult) =>
    set((state) => {
      const updated = [...state.testResults.filter((r) => r.id !== result.id && !(r.tc_id === result.tc_id && r.iteration === result.iteration)), result];
      return {
        testResults: updated,
        failingTestsCount: updated.filter((r) => r.result === 'failed' || r.result === 'error').length,
      };
    }),

  setBugReports: (bugs: BugReport[]) => set({ bugReports: bugs }),

  addBugReport: (bug: BugReport) =>
    set((state) => ({
      bugReports: [...state.bugReports.filter((b) => b.id !== bug.id && b.bug_id !== bug.bug_id), bug],
    })),

  setDiffData: (diff: DiffData | null) => set({ diffData: diff }),

  upsertPendingDiff: (diff: DiffData) =>
    set((state) => ({
      pendingDiffs: { ...state.pendingDiffs, [diff.filePath]: diff },
      diffData: state.diffData ?? diff,
    })),

  removePendingDiff: (filePath: string) =>
    set((state) => {
      const next = { ...state.pendingDiffs };
      delete next[filePath];
      const remaining = Object.values(next);
      const nextDiff =
        state.diffData?.filePath === filePath ? remaining[0] ?? null : state.diffData;
      return { pendingDiffs: next, diffData: nextDiff };
    }),

  clearPendingDiffs: () => set({ pendingDiffs: {}, diffData: null }),

  setFixLoopStopReason: (reason: string | null) => set({ fixLoopStopReason: reason }),

  setIteration: (iteration: number) => set({ iteration }),

  appendModelOutput: (token: string) =>
    set((state) => ({ modelOutput: state.modelOutput + token })),

  clearModelOutput: () => set({ modelOutput: '' }),

  completeRun: (status: RunStatus, error?: string, stopReason?: string) =>
    set((state) => {
      const isPlanOnly = state.runType === 'plan' || stopReason === 'plan_ready';
      return {
        status,
        currentStage: status === 'completed' && !isPlanOnly ? 'Done' : state.currentStage,
        currentStageIndex: status === 'completed' && !isPlanOnly ? 6 : state.currentStageIndex,
        error: error || null,
        fixLoopStopReason: stopReason || state.fixLoopStopReason,
        logs: [
          ...state.logs,
          {
            timestamp: formatTimestamp(),
            message: `Run ${state.activeRunId} ended with status: ${status}${stopReason ? ` [${stopReason}]` : ''}${error ? ` (${error})` : ''}`,
            level: status === 'failed' ? 'error' : 'info',
          },
        ],
      };
    }),

  reset: () =>
    set({
      activeRunId: null,
      runType: null,
      status: 'idle',
      currentStage: 'Idle',
      currentStageIndex: 0,
      activeFile: null,
      iteration: 0,
      fixLoopStopReason: null,
      failingTestsCount: 0,
      diffData: null,
      pendingDiffs: {},
      error: null,
    }),
}));
