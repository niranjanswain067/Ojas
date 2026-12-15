/**
 * Main WorkspacePage component for Ojas.
 * Hosts the 4-panel resizable layout:
 *   1. Left Sidebar (Docs, Code, Tests) with recursive FileTree
 *   2. Center Top: EditorTabs + Monaco CodeEditor
 *   3. Center Bottom: BottomPanel (Logs, Tests, Bugs, Model)
 *   4. Right: RunPanel (Prompt, Plan, Develop, Test, Fix loop)
 */

import React, { useState } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Panel, PanelGroup, PanelResizeHandle } from 'react-resizable-panels';
import { Code2, ArrowRight, CheckCheck, Columns2, Download, Eye, GitCompare, Loader2 } from 'lucide-react';

import { getProject, downloadProjectZip } from '../api/projects';
import { getFileTree, getFileContent, saveFile, deleteFile, createFolder, deleteFolder, renameEntry } from '../api/files';
import type { FileNode } from '../api/types';
import { useUIStore } from '../store/uiStore';
import { useRunStore } from '../store/runStore';

import { Sidebar } from '../components/workspace/Sidebar';
import { EditorTabs } from '../components/editor/EditorTabs';
import { CodeEditor } from '../components/editor/CodeEditor';
import { DiffEditorView } from '../components/editor/DiffEditorView';
import { WebPreview } from '../components/editor/WebPreview';
import { RunPanel } from '../components/workspace/RunPanel';
import { BottomPanel } from '../components/workspace/BottomPanel';
import { EmptyState } from '../components/shared/EmptyState';

export const WorkspacePage: React.FC = () => {
  const { projectId } = useParams<{ projectId?: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [isSaving, setIsSaving] = useState(false);
  const [isDownloading, setIsDownloading] = useState(false);
  const [centerViewMode, setCenterViewMode] = useState<'code' | 'split' | 'preview'>('code');
  const [previewRevision, setPreviewRevision] = useState(0);

  // Run store state
  const { diffData, setDiffData, pendingDiffs, removePendingDiff, clearPendingDiffs } = useRunStore();
  const pendingDiffList = Object.values(pendingDiffs);

  const handleDownloadProject = async () => {
    if (!projectId || isDownloading) return;
    setIsDownloading(true);
    try {
      await downloadProjectZip(projectId, project?.name);
    } catch (err) {
      console.error('Failed to download project:', err);
    } finally {
      setIsDownloading(false);
    }
  };

  // UI state from Zustand
  const {
    openFiles,
    activeFilePath,
    sidebarTab,
    bottomPanelTab,
    isBottomPanelOpen,
    openFile,
    closeFile,
    setActiveFile,
    updateFileContent,
    markFileSaved,
    setSidebarTab,
    setBottomPanelTab,
    toggleBottomPanel,
  } = useUIStore();

  // Fetch project details
  const { data: project } = useQuery({
    queryKey: ['project', projectId],
    queryFn: () => getProject(projectId!),
    enabled: Boolean(projectId),
  });

  // Fetch workspace file tree
  const {
    data: fileTreeData,
    dataUpdatedAt: fileTreeUpdatedAt,
    isLoading: isLoadingFiles,
    refetch: refetchFiles,
  } = useQuery({
    queryKey: ['files', projectId],
    queryFn: () => getFileTree(projectId!),
    enabled: Boolean(projectId),
  });

  if (!projectId) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center p-8">
        <h1 className="text-2xl font-bold tracking-tight text-white mb-6">Workspace</h1>
        <EmptyState
          icon={Code2}
          title="No project selected"
          description="Open a project from the Projects dashboard to launch its workspace editor."
          action={{
            label: 'Go to Projects',
            icon: ArrowRight,
            onClick: () => navigate('/projects'),
          }}
        />
      </div>
    );
  }

  const activeFile = openFiles.find((f) => f.path === activeFilePath) ?? null;

  // Handle clicking a file in FileTree
  const handleSelectFile = async (node: FileNode) => {
    if (node.type === 'directory') return;

    const alreadyOpen = openFiles.find((f) => f.path === node.path);
    if (alreadyOpen && alreadyOpen.isDirty) {
      setActiveFile(node.path);
      return;
    }

    try {
      const fileData = await getFileContent(projectId, node.path);
      if (alreadyOpen) {
        updateFileContent(node.path, fileData.content);
        markFileSaved(node.path);
        setActiveFile(node.path);
      } else {
        openFile({
          path: node.path,
          name: node.name,
          language: fileData.language,
          content: fileData.content,
          isGenerated: fileData.is_generated,
        });
      }
    } catch {
      if (alreadyOpen) {
        setActiveFile(node.path);
      }
    }
  };

  // Handle selecting a test or bug to view in editor
  const handleSelectTestOrBug = async (filePath: string, _functionName?: string | null) => {
    const alreadyOpen = openFiles.find((f) => f.path === filePath);
    if (alreadyOpen) {
      setActiveFile(filePath);
      return;
    }

    try {
      const fileData = await getFileContent(projectId, filePath);
      openFile({
        path: filePath,
        name: filePath.split('/').pop() || filePath,
        language: fileData.language,
        content: fileData.content,
        isGenerated: fileData.is_generated,
      });
    } catch {
      // Handled gracefully
    }
  };

  // Handle creating a new file
  const handleCreateFile = async (filePath: string) => {
    try {
      await saveFile(projectId, filePath, '');
      await queryClient.invalidateQueries({ queryKey: ['files', projectId] });
      const filename = filePath.split('/').pop() || filePath;
      openFile({
        path: filePath,
        name: filename,
        language: 'plaintext',
        content: '',
      });
    } catch {
      // File creation error handled gracefully
    }
  };

  // Handle creating a new folder
  const handleCreateFolder = async (folderPath: string) => {
    try {
      await createFolder(projectId, folderPath);
      await queryClient.invalidateQueries({ queryKey: ['files', projectId] });
    } catch {
      // Folder creation error handled gracefully
    }
  };

  // Handle uploading one or more files into the workspace
  const handleUploadFiles = async (files: Array<{ path: string; content: string }>) => {
    try {
      for (const file of files) {
        await saveFile(projectId, file.path, file.content);
      }
      await queryClient.invalidateQueries({ queryKey: ['files', projectId] });
      const first = files[0];
      if (first) {
        const res = await getFileContent(projectId, first.path);
        const filename = first.path.split('/').pop() || first.path;
        openFile({
          path: first.path,
          name: filename,
          language: res.language,
          content: res.content,
        });
      }
    } catch {
      // File upload error handled gracefully
    }
  };

  // Handle deleting a file
  const handleDeleteFile = async (filePath: string) => {
    try {
      await deleteFile(projectId, filePath);
      closeFile(filePath);
      await queryClient.invalidateQueries({ queryKey: ['files', projectId] });
    } catch {
      // File deletion error handled gracefully
    }
  };

  // Handle deleting a folder
  const handleDeleteFolder = async (folderPath: string) => {
    try {
      await deleteFolder(projectId, folderPath);
      const prefix = folderPath.replace(/\/+$/, '') + '/';
      useUIStore
        .getState()
        .openFiles.filter((f) => f.path === folderPath || f.path.startsWith(prefix))
        .forEach((f) => closeFile(f.path));
      await queryClient.invalidateQueries({ queryKey: ['files', projectId] });
    } catch {
      // Folder deletion error handled gracefully
    }
  };

  // Handle renaming a file or folder
  const handleRenameEntry = async (
    oldPath: string,
    newPath: string,
    isDirectory: boolean
  ) => {
    await renameEntry(projectId, oldPath, newPath);
    const ui = useUIStore.getState();
    if (isDirectory) {
      const prefix = oldPath.replace(/\/+$/, '') + '/';
      const newPrefix = newPath.replace(/\/+$/, '') + '/';
      const affected = ui.openFiles.filter((f) => f.path.startsWith(prefix));
      for (const tab of affected) {
        const updatedPath = newPrefix + tab.path.slice(prefix.length);
        closeFile(tab.path);
        openFile({
          path: updatedPath,
          name: updatedPath.split('/').pop() || updatedPath,
          language: tab.language,
          content: tab.content,
          isGenerated: tab.isGenerated,
        });
      }
    } else {
      const existing = ui.openFiles.find((f) => f.path === oldPath);
      if (existing) {
        closeFile(oldPath);
        openFile({
          path: newPath,
          name: newPath.split('/').pop() || newPath,
          language: existing.language,
          content: existing.content,
          isGenerated: existing.isGenerated,
        });
      }
    }
    await queryClient.invalidateQueries({ queryKey: ['files', projectId] });
  };

  // Handle saving the currently active file
  const handleSaveActiveFile = async () => {
    if (!activeFile || isSaving) return;

    setIsSaving(true);
    try {
      await saveFile(projectId, activeFile.path, activeFile.content);
      markFileSaved(activeFile.path);
      await queryClient.invalidateQueries({ queryKey: ['files', projectId] });
      setPreviewRevision((r) => r + 1);
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div className="flex flex-col flex-1 min-h-0 h-full w-full bg-neutral-950 overflow-hidden">
      {/* Workspace Top Mini-Bar */}
      <div className="flex items-center justify-between px-3 py-1.5 bg-neutral-900 border-b border-neutral-800 text-xs">
        <div className="flex items-center gap-2">
          <span className="font-semibold text-white">
            {project?.name || 'Workspace'}
          </span>
          {project?.description && (
            <span className="text-neutral-400 truncate max-w-md hidden sm:inline">
              — {project.description}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          <div className="inline-flex items-center rounded bg-neutral-800 p-0.5 border border-neutral-700/70">
            <button
              type="button"
              onClick={() => setCenterViewMode('code')}
              className={`inline-flex items-center gap-1 px-2 py-0.5 text-[11px] font-medium rounded transition-colors ${
                centerViewMode === 'code'
                  ? 'bg-sky-600 text-white'
                  : 'text-neutral-300 hover:text-white'
              }`}
              title="Code Editor only"
            >
              <Code2 className="w-3 h-3" />
              <span>Code</span>
            </button>
            <button
              type="button"
              onClick={() => setCenterViewMode('split')}
              className={`inline-flex items-center gap-1 px-2 py-0.5 text-[11px] font-medium rounded transition-colors ${
                centerViewMode === 'split'
                  ? 'bg-sky-600 text-white'
                  : 'text-neutral-300 hover:text-white'
              }`}
              title="Code + Live Preview side-by-side"
            >
              <Columns2 className="w-3 h-3" />
              <span>Split</span>
            </button>
            <button
              type="button"
              onClick={() => setCenterViewMode('preview')}
              className={`inline-flex items-center gap-1 px-2 py-0.5 text-[11px] font-medium rounded transition-colors ${
                centerViewMode === 'preview'
                  ? 'bg-emerald-600 text-white'
                  : 'text-neutral-300 hover:text-white'
              }`}
              title="Live Web Preview"
            >
              <Eye className="w-3 h-3" />
              <span>Preview</span>
            </button>
          </div>

          <button
            type="button"
            onClick={handleDownloadProject}
            disabled={isDownloading}
            className="flex items-center gap-1.5 px-2.5 py-1 text-xs font-medium bg-neutral-800 hover:bg-neutral-700 text-neutral-200 hover:text-white rounded transition-colors disabled:opacity-50"
            title="Download project code as ZIP folder"
            aria-label="Download project"
          >
            {isDownloading ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Download className="w-3.5 h-3.5 text-sky-400" />
            )}
            <span>Download Project</span>
          </button>
        </div>
      </div>

      {/* 4-Panel Resizable Workspace Layout */}
      <div className="flex-1 min-h-0 overflow-hidden">
        <PanelGroup direction="horizontal" autoSaveId={`ojas-ws-h-${projectId}`}>
          {/* Left Panel: Sidebar (Tabs: Docs, Code, Tests) */}
          <Panel defaultSize={20} minSize={15} maxSize={35}>
            <Sidebar
              projectId={projectId}
              currentTab={sidebarTab}
              onTabChange={setSidebarTab}
              fileTree={fileTreeData?.tree ?? []}
              activeFilePath={activeFilePath}
              isLoadingFiles={isLoadingFiles}
              onSelectFile={handleSelectFile}
              onSelectTest={handleSelectTestOrBug}
              onCreateFile={handleCreateFile}
              onCreateFolder={handleCreateFolder}
              onUploadFiles={handleUploadFiles}
              onDeleteFile={handleDeleteFile}
              onDeleteFolder={handleDeleteFolder}
              onRenameEntry={handleRenameEntry}
              onRefreshFiles={() => refetchFiles()}
            />
          </Panel>

          <PanelResizeHandle className="w-1 bg-neutral-800 hover:bg-sky-500/80 active:bg-sky-500 transition-colors cursor-col-resize select-none" />

          {/* Center Panel: Editor + Bottom Panel */}
          <Panel defaultSize={55} minSize={30}>
            <PanelGroup direction="vertical" autoSaveId={`ojas-ws-v-${projectId}`}>
              {/* Top Center: Tabs + Monaco Editor */}
              <Panel defaultSize={isBottomPanelOpen ? 70 : 100} minSize={30}>
                <div className="flex flex-col h-full bg-neutral-900">
                  <EditorTabs
                    files={openFiles}
                    activeFilePath={activeFilePath}
                    onSelectTab={setActiveFile}
                    onCloseTab={closeFile}
                  />
                  {pendingDiffList.length > 0 && (
                    <div className="flex items-center justify-between gap-2 px-3 py-1 bg-sky-950/40 border-b border-sky-800/50 text-[11px]">
                      <div className="flex items-center gap-1.5 overflow-x-auto">
                        <GitCompare className="w-3.5 h-3.5 text-sky-400 shrink-0" />
                        <span className="text-sky-200 font-medium shrink-0">
                          AI Edits ({pendingDiffList.length}):
                        </span>
                        {pendingDiffList.map((d) => (
                          <button
                            key={d.filePath}
                            type="button"
                            onClick={() => setDiffData(d)}
                            className={`px-2 py-0.5 rounded font-mono transition-colors shrink-0 ${
                              diffData?.filePath === d.filePath
                                ? 'bg-sky-600 text-white'
                                : 'bg-neutral-800 text-neutral-300 hover:bg-neutral-700'
                            }`}
                          >
                            {d.filePath}
                          </button>
                        ))}
                      </div>
                      <button
                        type="button"
                        onClick={() => clearPendingDiffs()}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-emerald-600/80 hover:bg-emerald-600 text-white font-medium shrink-0"
                        title="Accept all AI edits"
                      >
                        <CheckCheck className="w-3 h-3" />
                        <span>Accept All</span>
                      </button>
                    </div>
                  )}
                  <div className="flex-1 overflow-hidden">
                    {diffData ? (
                      <DiffEditorView
                        original={diffData.original}
                        modified={diffData.modified}
                        filePath={diffData.filePath}
                        onAccept={async () => {
                          try {
                            await saveFile(projectId, diffData.filePath, diffData.modified);
                            updateFileContent(diffData.filePath, diffData.modified);
                            markFileSaved(diffData.filePath);
                            await queryClient.invalidateQueries({ queryKey: ['files', projectId] });
                            setPreviewRevision((r) => r + 1);
                          } finally {
                            removePendingDiff(diffData.filePath);
                          }
                        }}
                        onReject={async () => {
                          try {
                            await saveFile(projectId, diffData.filePath, diffData.original);
                            updateFileContent(diffData.filePath, diffData.original);
                            markFileSaved(diffData.filePath);
                            await queryClient.invalidateQueries({ queryKey: ['files', projectId] });
                            setPreviewRevision((r) => r + 1);
                          } finally {
                            removePendingDiff(diffData.filePath);
                          }
                        }}
                        onClose={() => setDiffData(null)}
                      />
                    ) : centerViewMode === 'preview' ? (
                      <WebPreview
                        projectId={projectId}
                        fileTree={fileTreeData?.tree ?? []}
                        activeFilePath={activeFilePath}
                        revision={previewRevision + fileTreeUpdatedAt}
                      />
                    ) : centerViewMode === 'split' ? (
                      <PanelGroup direction="horizontal" autoSaveId={`ojas-ws-split-${projectId}`}>
                        <Panel defaultSize={50} minSize={25}>
                          <CodeEditor
                            activeFile={activeFile}
                            onChangeContent={(content) =>
                              activeFile && updateFileContent(activeFile.path, content)
                            }
                            onSaveFile={handleSaveActiveFile}
                            isSaving={isSaving}
                          />
                        </Panel>
                        <PanelResizeHandle className="w-1 bg-neutral-800 hover:bg-sky-500/80 active:bg-sky-500 transition-colors cursor-col-resize select-none" />
                        <Panel defaultSize={50} minSize={25}>
                          <WebPreview
                            projectId={projectId}
                            fileTree={fileTreeData?.tree ?? []}
                            activeFilePath={activeFilePath}
                            revision={previewRevision + fileTreeUpdatedAt}
                          />
                        </Panel>
                      </PanelGroup>
                    ) : (
                      <CodeEditor
                        activeFile={activeFile}
                        onChangeContent={(content) =>
                          activeFile && updateFileContent(activeFile.path, content)
                        }
                        onSaveFile={handleSaveActiveFile}
                        isSaving={isSaving}
                      />
                    )}
                  </div>
                </div>
              </Panel>

              <PanelResizeHandle className="h-1 bg-neutral-800 hover:bg-sky-500/80 active:bg-sky-500 transition-colors cursor-row-resize select-none" />

              {/* Bottom Center: Logs, Test Results, Bugs, Model Output */}
              <Panel
                defaultSize={30}
                minSize={8}
                collapsible
                collapsedSize={0}
              >
                <BottomPanel
                  projectId={projectId}
                  currentTab={bottomPanelTab}
                  onTabChange={setBottomPanelTab}
                  isOpen={isBottomPanelOpen}
                  onToggleOpen={toggleBottomPanel}
                  onSelectBug={handleSelectTestOrBug}
                />
              </Panel>
            </PanelGroup>
          </Panel>

          <PanelResizeHandle className="w-1 bg-neutral-800 hover:bg-sky-500/80 active:bg-sky-500 transition-colors cursor-col-resize select-none" />

          {/* Right Panel: Agent Execution Run Panel */}
          <Panel defaultSize={25} minSize={18} maxSize={35}>
            <RunPanel projectId={projectId} />
          </Panel>
        </PanelGroup>
      </div>
    </div>
  );
};
