/**
 * RunPanel component for Ojas Workspace.
 * Right panel providing task prompt input, agent execution triggers (Plan, Develop, Test, Fix loop),
 * active run status display, StageStepper, cooperative stop button, and PlanReview modal.
 */

import React, { useState, useEffect, useRef } from 'react';
import {
  Square,
  Sparkles,
  Send,
  Trash2,
  CheckCircle2,
  XCircle,
  Loader2,
} from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';

import { useRunStore } from '../../store/runStore';
import { useUIStore } from '../../store/uiStore';
import { startRun, approvePlan, type ChatTurn } from '../../api/runs';
import { getFileContent } from '../../api/files';
import { subscribeRunEvents, cancelRun } from '../../api/sse';
import { PlanReview } from './PlanReview';
import { EscalationBanner } from './EscalationBanner';

interface RunPanelProps {
  projectId?: string;
}

export const RunPanel: React.FC<RunPanelProps> = ({ projectId = 'default-project' }) => {
  const queryClient = useQueryClient();

  const [prompt, setPrompt] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const unsubscribeRef = useRef<(() => void) | null>(null);
  const chatEndRef = useRef<HTMLDivElement | null>(null);

  const {
    activeRunId,
    status,
    planText,
    isPlanReviewOpen,
    fixLoopStopReason,
    chatMessages,
    startRun: storeStartRun,
    setStage,
    setActiveFile,
    setPlan,
    setPlanReviewOpen,
    addLog,
    addGeneratedFile,
    addTestResult,
    addBugReport,
    setIteration,
    setFixLoopStopReason,
    appendModelOutput,
    clearModelOutput,
    addUserChatMessage,
    appendAssistantChatText,
    addChatToolCall,
    resolveChatToolResult,
    clearChatMessages,
    completeRun,
  } = useRunStore();

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [chatMessages, status]);

  const { setBottomPanelTab } = useUIStore();

  const isRunActive = status === 'running' || status === 'queued';

  // Cleanup SSE on unmount
  useEffect(() => {
    return () => {
      if (unsubscribeRef.current) {
        unsubscribeRef.current();
      }
    };
  }, []);

  // Refresh open editor tabs (or auto-open a newly created/edited file) from disk
  const syncEditorFileFromDisk = async (filePath: string) => {
    try {
      const fileData = await getFileContent(projectId, filePath);
      const uiState = useUIStore.getState();
      const existingTab = uiState.openFiles.find((f) => f.path === filePath);
      if (existingTab) {
        uiState.updateFileContent(filePath, fileData.content);
        uiState.markFileSaved(filePath);
      } else {
        uiState.openFile({
          path: filePath,
          name: filePath.split('/').pop() || filePath,
          language: fileData.language,
          content: fileData.content,
          isGenerated: fileData.is_generated,
        });
      }
    } catch {
      // Ignore transient read errors
    }
  };

  // Connect to live SSE progress stream for a run
  const attachSseListener = (runId: string) => {
    if (unsubscribeRef.current) {
      unsubscribeRef.current();
    }

    const unsub = subscribeRunEvents(runId, {
      onEvent: (event) => {
        const { event_type, data } = event;

        if (event_type === 'stage') {
          if (data?.stage) {
            setStage(data.stage);
            addLog(`Stage [${data.stage}]: ${data.message || data.status || ''}`, 'info');
          }
        } else if (event_type === 'file') {
          if (data?.path) {
            setActiveFile(data.path);
            if (data.action === 'deleted') {
              useUIStore.getState().closeFile(data.path);
              addLog(`Deleted file: ${data.path}`, 'info');
              queryClient.invalidateQueries({ queryKey: ['files', projectId] });
            } else if (data.action === 'created' || data.action === 'edited' || data.action === 'fixed') {
              addGeneratedFile(data.path);
              addLog(`${data.action === 'edited' ? 'Edited' : data.action === 'fixed' ? 'Fixed' : 'Created'} file: ${data.path} (${data.status || 'ast_ok'})`, 'info');
              if (
                typeof data.original === 'string' &&
                typeof data.modified === 'string' &&
                data.original !== data.modified
              ) {
                useRunStore.getState().upsertPendingDiff({
                  filePath: data.path,
                  original: data.original,
                  modified: data.modified,
                });
              }
              void syncEditorFileFromDisk(data.path);
              queryClient.invalidateQueries({ queryKey: ['files', projectId] });
            } else {
              addLog(`Working on file: ${data.path}...`, 'info');
            }
          }
        } else if (event_type === 'test') {
          if (data) {
            addTestResult(data);
            addLog(`Test [${data.tc_id || ''}]: ${data.name || ''} → ${data.result || ''}`, data.result === 'passed' ? 'info' : 'warn');
          }
        } else if (event_type === 'bug') {
          if (data) {
            addBugReport(data);
            addLog(`Bug recorded [${data.bug_id}]: ${data.probable_cause || data.actual_result || ''}`, 'warn');
          }
        } else if (event_type === 'iteration') {
          if (data?.iteration) {
            setIteration(data.iteration);
            addLog(`Fix loop iteration: ${data.iteration} / ${data.limit || 5}`, 'info');
          }
        } else if (event_type === 'plan_ready') {
          if (data?.plan_text) {
            setPlan(data.plan_text);
            addLog('Development plan generated and ready for review.', 'info');
          }
        } else if (event_type === 'token') {
          if (data?.token) {
            appendModelOutput(data.token);
            appendAssistantChatText(data.token);
          }
        } else if (event_type === 'tool_call') {
          if (data?.tool) {
            const argsStr = JSON.stringify(data.arguments || {});
            const shortArgs = argsStr.length > 80 ? `${argsStr.slice(0, 77)}...` : argsStr;
            addChatToolCall(data.tool, shortArgs);
            addLog(`🔌 Tool Call [Step ${data.step || ''}]: ${data.tool}(${shortArgs})`, 'info');
          }
        } else if (event_type === 'tool_result') {
          if (data?.tool) {
            const outPreview = (data.output || '').slice(0, 180);
            resolveChatToolResult(data.tool, Boolean(data.success), outPreview);
            addLog(
              `↳ ${data.tool} [${data.success ? 'OK' : 'ERR'}]: ${outPreview}`,
              data.success ? 'info' : 'warn'
            );
          }
        } else if (event_type === 'error') {
          addLog(data?.message || 'Execution error encountered', 'error');
          appendAssistantChatText(`\n⚠️ ${data?.message || 'Execution error encountered'}`);
        } else if (event_type === 'done') {
          if (data?.message && useRunStore.getState().chatMessages.length > 0) {
            const lastMsg = useRunStore.getState().chatMessages.slice(-1)[0];
            if (lastMsg && lastMsg.role === 'assistant' && !lastMsg.content.trim()) {
              appendAssistantChatText(data.message);
            }
          }
          completeRun(data?.status || 'completed', undefined, data?.stop_reason);
          addLog(`Execution completed: ${data?.status || 'done'}${data?.stop_reason ? ` (${data.stop_reason})` : ''}`, 'info');
          // Refresh any open non-dirty tabs from disk so Monaco never shows stale code
          const openTabs = useUIStore.getState().openFiles;
          openTabs.forEach((tab) => {
            if (!tab.isDirty) {
              void syncEditorFileFromDisk(tab.path);
            }
          });
          // Invalidate workspace files, runs, tests, and bugs query cache
          queryClient.invalidateQueries({ queryKey: ['files', projectId] });
          queryClient.invalidateQueries({ queryKey: ['runs', projectId] });
          queryClient.invalidateQueries({ queryKey: ['tests', projectId] });
          queryClient.invalidateQueries({ queryKey: ['test-results', projectId] });
          queryClient.invalidateQueries({ queryKey: ['bugs', projectId] });
        }
      },
      onError: (err) => {
        addLog(`SSE connection error: ${err}`, 'warn');
      },
    });

    unsubscribeRef.current = unsub;
  };

  // Primary Agent action: MCP Tool-Calling ReAct Loop with conversation memory
  const handleRunAgent = async () => {
    const trimmed = prompt.trim();
    if (isRunActive || isSubmitting || !trimmed) return;

    const history: ChatTurn[] = chatMessages
      .filter((m) => m.content.trim().length > 0)
      .slice(-8)
      .map((m) => ({ role: m.role, content: m.content }));

    setIsSubmitting(true);
    clearModelOutput();
    addUserChatMessage(trimmed);
    setPrompt('');

    try {
      const res = await startRun(projectId, 'mcp_agent', trimmed, undefined, history);
      storeStartRun(res.run_id, 'mcp_agent', trimmed);
      attachSseListener(res.run_id);
      addLog('🤖 MCP Agent started with workspace & MCP tools...', 'info');
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err);
      addLog(`Failed to start agent run: ${msg}`, 'error');
      appendAssistantChatText(`❌ Failed to start run: ${msg}`);
      completeRun('failed', msg);
    } finally {
      setIsSubmitting(false);
    }
  };

  // Trigger Cooperative Run Cancellation
  const handleStopRun = async () => {
    if (!activeRunId) return;

    try {
      addLog('Requesting run cancellation...', 'warn');
      await cancelRun(activeRunId);
      completeRun('cancelled', 'User stopped run');
      if (unsubscribeRef.current) {
        unsubscribeRef.current();
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err);
      addLog(`Failed to cancel run: ${msg}`, 'error');
    }
  };

  // Handle plan approval from modal
  const handleApprovePlan = async (editedPlan: string, proceed: boolean) => {
    setIsSubmitting(true);
    try {
      const res = await approvePlan(projectId, editedPlan, proceed);
      setPlanReviewOpen(false);

      if (proceed && res.run_id) {
        storeStartRun(res.run_id, 'develop', 'Approved plan execution');
        attachSseListener(res.run_id);
      } else {
        addLog('Plan approved and saved.', 'info');
      }
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : String(err);
      addLog(`Failed to approve plan: ${msg}`, 'error');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <aside className="flex flex-col h-full bg-neutral-900 border-l border-neutral-800 text-neutral-200 p-3 overflow-y-auto">
      {/* Panel Header */}
      <div className="flex items-center justify-between pb-2 border-b border-neutral-800">
        <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-neutral-300">
          <Sparkles className="w-3.5 h-3.5 text-sky-400" />
          <span>Ojas Agent</span>
        </div>
        <div className="flex items-center gap-2">
          {chatMessages.length > 0 && !isRunActive && (
            <button
              type="button"
              onClick={clearChatMessages}
              title="Clear conversation"
              className="text-neutral-500 hover:text-neutral-300 transition-colors"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Conversational Agent Thread (Antigravity-style chat + inline tool pills) */}
      <div className="mt-2.5 flex-1 min-h-0 overflow-y-auto space-y-2.5 pr-1">
        {chatMessages.map((msg) => (
          <div
            key={msg.id}
            className={`rounded-lg p-2.5 text-xs ${
              msg.role === 'user'
                ? 'bg-sky-950/50 border border-sky-800/50 text-sky-100 ml-3'
                : 'bg-neutral-950 border border-neutral-800 text-neutral-200 mr-1'
            }`}
          >
            <div className="flex items-center justify-between text-[10px] text-neutral-400 mb-1">
              <span className="font-semibold uppercase tracking-wide">
                {msg.role === 'user' ? 'You' : 'Ojas Agent'}
              </span>
              <span>{msg.timestamp}</span>
            </div>

            {msg.tools.length > 0 && (
              <div className="space-y-1 mb-1.5">
                {msg.tools.map((t) => (
                  <div
                    key={t.id}
                    className="flex items-center gap-1.5 px-2 py-1 rounded bg-neutral-900 border border-neutral-800 text-[11px] font-mono"
                    title={t.outputPreview || t.argsPreview}
                  >
                    {t.status === 'running' ? (
                      <Loader2 className="w-3 h-3 text-sky-400 animate-spin shrink-0" />
                    ) : t.status === 'done' ? (
                      <CheckCircle2 className="w-3 h-3 text-emerald-400 shrink-0" />
                    ) : (
                      <XCircle className="w-3 h-3 text-rose-400 shrink-0" />
                    )}
                    <span className="text-cyan-300 truncate">{t.tool}</span>
                    <span className="text-neutral-500 truncate">{t.argsPreview}</span>
                  </div>
                ))}
              </div>
            )}

            {msg.content ? (
              <div className="whitespace-pre-wrap break-words leading-relaxed">{msg.content}</div>
            ) : (
              msg.role === 'assistant' &&
              isRunActive && (
                <div className="text-[11px] text-neutral-400 italic">Thinking…</div>
              )
            )}
          </div>
        ))}
        <div ref={chatEndRef} />
      </div>

      {/* Chat Input + Send Button (Antigravity-style) */}
      <div className="mt-2.5 flex items-end gap-2">
        <textarea
          id="prompt-input"
          rows={3}
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter' && !e.shiftKey) {
              e.preventDefault();
              handleRunAgent();
            }
          }}
          placeholder="Ask Ojas to build, inspect, edit, or test (Enter to send)..."
          disabled={isRunActive || isSubmitting}
          className="flex-1 p-2.5 text-xs bg-neutral-950 border border-neutral-800 rounded-lg text-white placeholder-neutral-500 focus:outline-none focus:border-sky-500 resize-none disabled:opacity-50"
        />
        {isRunActive ? (
          <button
            type="button"
            onClick={handleStopRun}
            className="flex items-center justify-center p-2.5 h-10 w-10 rounded-lg text-rose-200 bg-rose-700 hover:bg-rose-600 transition-colors shadow-sm shrink-0"
            title="Stop active run"
            aria-label="Stop Run"
          >
            <Square className="w-4 h-4 fill-current" />
          </button>
        ) : (
          <button
            type="button"
            onClick={handleRunAgent}
            disabled={isSubmitting || !prompt.trim()}
            className="flex items-center justify-center p-2.5 h-10 w-10 rounded-lg bg-gradient-to-r from-indigo-600 to-sky-600 hover:from-indigo-500 hover:to-sky-500 text-white transition-all disabled:opacity-40 shadow-sm shrink-0"
            title="Send prompt to Ojas Agent"
            aria-label="Send"
          >
            <Send className="w-4 h-4 text-white" />
          </button>
        )}
      </div>

      {/* Escalation Banner on repeated failure or iteration limit */}
      {fixLoopStopReason && (
        <div className="mt-3">
          <EscalationBanner
            stopReason={fixLoopStopReason}
            onViewBugs={() => setBottomPanelTab('bugs')}
            onDismiss={() => setFixLoopStopReason(null)}
          />
        </div>
      )}

      {/* Plan Review Modal */}
      <PlanReview
        isOpen={isPlanReviewOpen}
        planText={planText || ''}
        onApprove={handleApprovePlan}
        onClose={() => setPlanReviewOpen(false)}
        isLoading={isSubmitting}
      />
    </aside>
  );
};
