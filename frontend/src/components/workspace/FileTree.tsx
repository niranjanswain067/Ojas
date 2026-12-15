/**
 * Recursive FileTree component for Ojas Workspace.
 * Fetches workspace hierarchy from API, handles folder expansion,
 * file selection, creation of new files, and deletion.
 */

import React, { useEffect, useRef, useState } from 'react';
import {
  ChevronRight,
  ChevronDown,
  Folder,
  FolderOpen,
  FolderPlus,
  FolderUp,
  FileCode,
  FileText,
  FileJson,
  File,
  Pencil,
  Plus,
  RefreshCw,
  Trash2,
  Upload,
} from 'lucide-react';
import type { FileNode } from '../../api/types';
import { ConfirmDialog } from '../shared/ConfirmDialog';

export interface UploadedWorkspaceFile {
  path: string;
  content: string;
}

interface FileTreeProps {
  tree: FileNode[];
  activePath?: string | null;
  isLoading?: boolean;
  onSelectFile: (node: FileNode) => void;
  onCreateFile?: (path: string) => void;
  onCreateFolder?: (path: string) => void | Promise<void>;
  onUploadFiles?: (files: UploadedWorkspaceFile[]) => void | Promise<void>;
  onDeleteFile?: (path: string) => void;
  onDeleteFolder?: (path: string) => void | Promise<void>;
  onRenameEntry?: (oldPath: string, newPath: string, isDirectory: boolean) => void | Promise<void>;
  onRefresh?: () => void;
}

function getFileIcon(filename: string) {
  const ext = filename.split('.').pop()?.toLowerCase();
  switch (ext) {
    case 'py':
      return <FileCode className="w-4 h-4 text-emerald-400 shrink-0" />;
    case 'ts':
    case 'tsx':
    case 'js':
    case 'jsx':
      return <FileCode className="w-4 h-4 text-sky-400 shrink-0" />;
    case 'json':
      return <FileJson className="w-4 h-4 text-amber-400 shrink-0" />;
    case 'md':
    case 'txt':
      return <FileText className="w-4 h-4 text-neutral-400 shrink-0" />;
    default:
      return <File className="w-4 h-4 text-neutral-400 shrink-0" />;
  }
}

interface TreeNodeProps {
  node: FileNode;
  level: number;
  activePath?: string | null;
  expandedFolders: Set<string>;
  toggleFolder: (path: string) => void;
  onSelectFile: (node: FileNode) => void;
  onRequestDelete: (path: string, isDirectory: boolean, name: string, e: React.MouseEvent) => void;
  onRequestRename: (path: string, isDirectory: boolean, name: string, e: React.MouseEvent) => void;
  onRequestCreateInFolder?: (folderPath: string, asFolder: boolean, e: React.MouseEvent) => void;
}

const TreeNode: React.FC<TreeNodeProps> = ({
  node,
  level,
  activePath,
  expandedFolders,
  toggleFolder,
  onSelectFile,
  onRequestDelete,
  onRequestRename,
  onRequestCreateInFolder,
}) => {
  const isDirectory = node.type === 'directory';
  const isExpanded = isDirectory && expandedFolders.has(node.path);
  const isActive = node.path === activePath;

  const handleClick = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (isDirectory) {
      toggleFolder(node.path);
    } else {
      onSelectFile(node);
    }
  };

  return (
    <div>
      <div
        role="button"
        tabIndex={0}
        onClick={handleClick}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            handleClick(e as unknown as React.MouseEvent);
          }
        }}
        style={{ paddingLeft: `${Math.max(8, level * 16)}px` }}
        className={`group flex items-center justify-between py-1 px-2 text-xs cursor-pointer select-none rounded transition-colors ${
          isActive
            ? 'bg-neutral-800 text-white font-medium'
            : 'text-neutral-300 hover:bg-neutral-800/60 hover:text-white'
        }`}
      >
        <div className="flex items-center gap-1.5 min-w-0">
          {isDirectory ? (
            <>
              {isExpanded ? (
                <ChevronDown className="w-3.5 h-3.5 text-neutral-400 shrink-0" />
              ) : (
                <ChevronRight className="w-3.5 h-3.5 text-neutral-400 shrink-0" />
              )}
              {isExpanded ? (
                <FolderOpen className="w-4 h-4 text-amber-300 shrink-0" />
              ) : (
                <Folder className="w-4 h-4 text-amber-400 shrink-0" />
              )}
            </>
          ) : (
            <>
              <span className="w-3.5 h-3.5 shrink-0" />
              {getFileIcon(node.name)}
            </>
          )}
          <span className="truncate">{node.name}</span>
          {node.is_generated && (
            <span className="px-1 text-[9px] font-semibold tracking-wider text-emerald-400 bg-emerald-950/60 border border-emerald-800/60 rounded">
              AI
            </span>
          )}
        </div>

        <div className="flex items-center gap-0.5 opacity-0 group-hover:opacity-100 transition-opacity shrink-0">
          {isDirectory && onRequestCreateInFolder && (
            <>
              <button
                type="button"
                title={`New file in ${node.name}`}
                onClick={(e) => onRequestCreateInFolder(node.path, false, e)}
                className="p-0.5 text-neutral-400 hover:text-sky-400 rounded"
              >
                <Plus className="w-3 h-3" />
              </button>
              <button
                type="button"
                title={`New folder in ${node.name}`}
                onClick={(e) => onRequestCreateInFolder(node.path, true, e)}
                className="p-0.5 text-neutral-400 hover:text-amber-400 rounded"
              >
                <FolderPlus className="w-3 h-3" />
              </button>
            </>
          )}
          <button
            type="button"
            title={`Rename ${node.name}`}
            onClick={(e) => onRequestRename(node.path, isDirectory, node.name, e)}
            className="p-0.5 text-neutral-400 hover:text-sky-400 rounded"
          >
            <Pencil className="w-3 h-3" />
          </button>
          <button
            type="button"
            title={`Delete ${node.name}`}
            onClick={(e) => onRequestDelete(node.path, isDirectory, node.name, e)}
            className="p-0.5 text-neutral-400 hover:text-rose-400 rounded"
          >
            <Trash2 className="w-3 h-3" />
          </button>
        </div>
      </div>

      {isDirectory && isExpanded && node.children && node.children.length > 0 && (
        <div>
          {node.children.map((child) => (
            <TreeNode
              key={child.path}
              node={child}
              level={level + 1}
              activePath={activePath}
              expandedFolders={expandedFolders}
              toggleFolder={toggleFolder}
              onSelectFile={onSelectFile}
              onRequestDelete={onRequestDelete}
              onRequestRename={onRequestRename}
              onRequestCreateInFolder={onRequestCreateInFolder}
            />
          ))}
        </div>
      )}
    </div>
  );
};

export const FileTree: React.FC<FileTreeProps> = ({
  tree,
  activePath,
  isLoading = false,
  onSelectFile,
  onCreateFile,
  onCreateFolder,
  onUploadFiles,
  onDeleteFile,
  onDeleteFolder,
  onRenameEntry,
  onRefresh,
}) => {
  const [expandedFolders, setExpandedFolders] = useState<Set<string>>(() => {
    // Default expand all top-level directories
    const initial = new Set<string>();
    tree.forEach((node) => {
      if (node.type === 'directory') {
        initial.add(node.path);
      }
    });
    return initial;
  });

  const [isNewFileDialogOpen, setIsNewFileDialogOpen] = useState(false);
  const [newFilePath, setNewFilePath] = useState('');
  const [isNewFolderDialogOpen, setIsNewFolderDialogOpen] = useState(false);
  const [newFolderPath, setNewFolderPath] = useState('');
  const [deleteTarget, setDeleteTarget] = useState<{ path: string; isDirectory: boolean; name: string } | null>(null);
  const [renameTarget, setRenameTarget] = useState<{ path: string; isDirectory: boolean; name: string } | null>(null);
  const [renameValue, setRenameValue] = useState('');
  const [renameError, setRenameError] = useState<string | null>(null);
  const [isDragOver, setIsDragOver] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const folderInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (folderInputRef.current) {
      folderInputRef.current.setAttribute('webkitdirectory', '');
      folderInputRef.current.setAttribute('directory', '');
    }
  }, [onUploadFiles]);

  const visibleTree = tree.filter(
    (node) => !(node.type === 'directory' && (node.name === 'documents' || node.name === 'tests'))
  );

  const shouldSkipUploadedPath = (relPath: string): boolean => {
    const parts = relPath.replace(/\\/g, '/').split('/');
    return parts.some(
      (p) =>
        p === 'node_modules' ||
        p === '.git' ||
        p === '__pycache__' ||
        p === '.venv' ||
        p === 'venv' ||
        p === '.DS_Store'
    );
  };

  const handleFilesPicked = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0 || !onUploadFiles) return;
    const uploaded: UploadedWorkspaceFile[] = [];
    for (const file of Array.from(fileList)) {
      const relPath = (file.webkitRelativePath || file.name).replace(/\\/g, '/').replace(/^\/+/, '');
      if (!relPath || shouldSkipUploadedPath(relPath) || file.size > 2 * 1024 * 1024) {
        continue;
      }
      const content = await file.text();
      uploaded.push({
        path: relPath,
        content,
      });
    }
    if (uploaded.length > 0) {
      await onUploadFiles(uploaded);
    }
  };

  const readDroppedEntry = async (entry: FileSystemEntry, prefix = ''): Promise<UploadedWorkspaceFile[]> => {
    const relPath = prefix ? `${prefix}/${entry.name}` : entry.name;
    if (shouldSkipUploadedPath(relPath)) return [];
    if (entry.isFile) {
      const fileEntry = entry as FileSystemFileEntry;
      const file = await new Promise<File>((resolve, reject) => fileEntry.file(resolve, reject));
      if (file.size > 2 * 1024 * 1024) return [];
      const content = await file.text();
      return [{ path: relPath, content }];
    }
    if (entry.isDirectory) {
      const dirEntry = entry as FileSystemDirectoryEntry;
      const reader = dirEntry.createReader();
      const entries: FileSystemEntry[] = [];
      let batch: FileSystemEntry[] = [];
      do {
        batch = await new Promise<FileSystemEntry[]>((resolve, reject) => reader.readEntries(resolve, reject));
        entries.push(...batch);
      } while (batch.length > 0);
      const nested: UploadedWorkspaceFile[] = [];
      for (const child of entries) {
        nested.push(...(await readDroppedEntry(child, relPath)));
      }
      return nested;
    }
    return [];
  };

  const toggleFolder = (path: string) => {
    setExpandedFolders((prev) => {
      const next = new Set(prev);
      if (next.has(path)) {
        next.delete(path);
      } else {
        next.add(path);
      }
      return next;
    });
  };

  const handleCreateSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = newFilePath.trim();
    if (trimmed && onCreateFile) {
      onCreateFile(trimmed);
      const parts = trimmed.replace(/\\/g, '/').split('/');
      if (parts.length > 1) {
        setExpandedFolders((prev) => {
          const next = new Set(prev);
          next.add(parts.slice(0, -1).join('/'));
          return next;
        });
      }
      setNewFilePath('');
      setIsNewFileDialogOpen(false);
    }
  };

  const handleRequestCreateInFolder = (
    folderPath: string,
    asFolder: boolean,
    e: React.MouseEvent
  ) => {
    e.stopPropagation();
    const prefix = folderPath.replace(/\/+$/, '') + '/';
    if (asFolder) {
      setNewFolderPath(prefix);
      setIsNewFolderDialogOpen(true);
    } else {
      setNewFilePath(prefix);
      setIsNewFileDialogOpen(true);
    }
  };

  const handleCreateFolderSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = newFolderPath.trim();
    if (trimmed && onCreateFolder) {
      await onCreateFolder(trimmed);
      setExpandedFolders((prev) => {
        const next = new Set(prev);
        next.add(trimmed.replace(/\\/g, '/').replace(/^\/+|\/+$/g, ''));
        return next;
      });
      setNewFolderPath('');
      setIsNewFolderDialogOpen(false);
    }
  };

  const handleRequestDelete = (
    path: string,
    isDirectory: boolean,
    name: string,
    e: React.MouseEvent
  ) => {
    e.stopPropagation();
    setDeleteTarget({ path, isDirectory, name });
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    if (deleteTarget.isDirectory && onDeleteFolder) {
      await onDeleteFolder(deleteTarget.path);
    } else if (!deleteTarget.isDirectory && onDeleteFile) {
      onDeleteFile(deleteTarget.path);
    }
    setDeleteTarget(null);
  };

  const handleRequestRename = (
    path: string,
    isDirectory: boolean,
    name: string,
    e: React.MouseEvent
  ) => {
    e.stopPropagation();
    setRenameError(null);
    setRenameTarget({ path, isDirectory, name });
    setRenameValue(path);
  };

  const handleRenameSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = renameValue.trim().replace(/\\/g, '/').replace(/^\/+|\/+$/g, '');
    if (renameTarget && trimmed && trimmed !== renameTarget.path && onRenameEntry) {
      try {
        setRenameError(null);
        await onRenameEntry(renameTarget.path, trimmed, renameTarget.isDirectory);
        setRenameTarget(null);
        setRenameValue('');
      } catch (err: any) {
        setRenameError(err?.detail || err?.message || 'Failed to rename.');
      }
      return;
    }
    setRenameTarget(null);
    setRenameValue('');
  };

  return (
    <div className="flex flex-col h-full bg-neutral-900/60 select-none">
      {/* File Tree Header */}
      <div className="flex items-center justify-between px-3 py-2 border-b border-neutral-800 text-xs font-semibold text-neutral-400">
        <span className="uppercase tracking-wider">Explorer</span>
        <div className="flex items-center gap-1">
          {onUploadFiles && (
            <>
              <input
                ref={fileInputRef}
                type="file"
                multiple
                className="hidden"
                onChange={async (e) => {
                  await handleFilesPicked(e.target.files);
                  e.target.value = '';
                }}
              />
              <input
                ref={folderInputRef}
                type="file"
                multiple
                className="hidden"
                onChange={async (e) => {
                  await handleFilesPicked(e.target.files);
                  e.target.value = '';
                }}
              />
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                title="Upload File(s)"
                aria-label="Upload File"
                className="p-1 text-neutral-400 hover:text-white hover:bg-neutral-800 rounded transition-colors"
              >
                <Upload className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                onClick={() => folderInputRef.current?.click()}
                title="Upload Folder"
                aria-label="Upload Folder"
                className="p-1 text-neutral-400 hover:text-white hover:bg-neutral-800 rounded transition-colors"
              >
                <FolderUp className="w-3.5 h-3.5" />
              </button>
            </>
          )}
          {onCreateFolder && (
            <button
              type="button"
              onClick={() => setIsNewFolderDialogOpen(true)}
              title="New Folder"
              aria-label="New Folder"
              className="p-1 text-neutral-400 hover:text-white hover:bg-neutral-800 rounded transition-colors"
            >
              <FolderPlus className="w-3.5 h-3.5" />
            </button>
          )}
          {onCreateFile && (
            <button
              type="button"
              onClick={() => setIsNewFileDialogOpen(true)}
              title="New File"
              className="p-1 text-neutral-400 hover:text-white hover:bg-neutral-800 rounded transition-colors"
            >
              <Plus className="w-3.5 h-3.5" />
            </button>
          )}
          {onRefresh && (
            <button
              type="button"
              onClick={onRefresh}
              title="Refresh Tree"
              className="p-1 text-neutral-400 hover:text-white hover:bg-neutral-800 rounded transition-colors"
            >
              <RefreshCw className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Tree Content */}
      <div
        className={`flex-1 overflow-y-auto p-1 py-2 transition-colors ${
          isDragOver ? 'bg-sky-500/10 ring-1 ring-inset ring-sky-500/50' : ''
        }`}
        onDragOver={(e) => {
          if (!onUploadFiles) return;
          e.preventDefault();
          setIsDragOver(true);
        }}
        onDragLeave={() => setIsDragOver(false)}
        onDrop={async (e) => {
          if (!onUploadFiles) return;
          e.preventDefault();
          setIsDragOver(false);
          const items = e.dataTransfer.items;
          if (items && items.length > 0 && typeof items[0].webkitGetAsEntry === 'function') {
            const dropped: UploadedWorkspaceFile[] = [];
            for (const item of Array.from(items)) {
              const entry = item.webkitGetAsEntry();
              if (entry) {
                dropped.push(...(await readDroppedEntry(entry)));
              }
            }
            if (dropped.length > 0) {
              await onUploadFiles(dropped);
              return;
            }
          }
          await handleFilesPicked(e.dataTransfer.files);
        }}
      >
        {isLoading ? (
          <div className="p-3 space-y-2">
            <div className="h-4 bg-neutral-800 rounded animate-pulse w-3/4" />
            <div className="h-4 bg-neutral-800 rounded animate-pulse w-1/2 ml-4" />
            <div className="h-4 bg-neutral-800 rounded animate-pulse w-2/3 ml-4" />
          </div>
        ) : visibleTree.length === 0 ? (
          <div className="p-4 text-center text-xs text-neutral-400 space-y-2.5">
            <p>No files in workspace yet.</p>
            <div className="flex flex-wrap items-center justify-center gap-x-3 gap-y-1.5">
              {onCreateFile && (
                <button
                  type="button"
                  onClick={() => setIsNewFileDialogOpen(true)}
                  className="text-sky-400 hover:underline"
                >
                  Create a file
                </button>
              )}
              {onCreateFolder && (
                <button
                  type="button"
                  onClick={() => setIsNewFolderDialogOpen(true)}
                  className="inline-flex items-center gap-1 text-amber-400 hover:underline"
                >
                  <FolderPlus className="w-3 h-3" />
                  <span>New folder</span>
                </button>
              )}
              {onUploadFiles && (
                <>
                  <button
                    type="button"
                    onClick={() => fileInputRef.current?.click()}
                    className="inline-flex items-center gap-1 text-emerald-400 hover:underline"
                  >
                    <Upload className="w-3 h-3" />
                    <span>Upload file</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => folderInputRef.current?.click()}
                    className="inline-flex items-center gap-1 text-emerald-400 hover:underline"
                  >
                    <FolderUp className="w-3 h-3" />
                    <span>Upload folder</span>
                  </button>
                </>
              )}
            </div>
          </div>
        ) : (
          visibleTree.map((node) => (
            <TreeNode
              key={node.path}
              node={node}
              level={0}
              activePath={activePath}
              expandedFolders={expandedFolders}
              toggleFolder={toggleFolder}
              onSelectFile={onSelectFile}
              onRequestDelete={handleRequestDelete}
              onRequestRename={handleRequestRename}
              onRequestCreateInFolder={handleRequestCreateInFolder}
            />
          ))
        )}
      </div>

      {/* New File Modal */}
      {isNewFileDialogOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="w-full max-w-sm bg-neutral-900 border border-neutral-800 rounded-lg shadow-xl p-4">
            <h3 className="text-sm font-medium text-white mb-2">Create New File</h3>
            <form onSubmit={handleCreateSubmit} className="space-y-3">
              <div>
                <input
                  type="text"
                  autoFocus
                  placeholder="e.g. src/app.py"
                  value={newFilePath}
                  onChange={(e) => setNewFilePath(e.target.value)}
                  className="w-full px-3 py-1.5 text-xs bg-neutral-800 border border-neutral-700 rounded text-white focus:outline-none focus:border-sky-500"
                />
                <p className="mt-1 text-[11px] text-neutral-400">
                  Nested paths will create folders automatically.
                </p>
              </div>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setIsNewFileDialogOpen(false)}
                  className="px-2.5 py-1 text-xs text-neutral-300 hover:bg-neutral-800 rounded"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={!newFilePath.trim()}
                  className="px-3 py-1 text-xs font-medium text-white bg-sky-600 hover:bg-sky-500 disabled:opacity-50 rounded"
                >
                  Create
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* New Folder Modal */}
      {isNewFolderDialogOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="w-full max-w-sm bg-neutral-900 border border-neutral-800 rounded-lg shadow-xl p-4">
            <h3 className="text-sm font-medium text-white mb-2">Create New Folder</h3>
            <form onSubmit={handleCreateFolderSubmit} className="space-y-3">
              <div>
                <input
                  type="text"
                  autoFocus
                  placeholder="e.g. src/components"
                  value={newFolderPath}
                  onChange={(e) => setNewFolderPath(e.target.value)}
                  className="w-full px-3 py-1.5 text-xs bg-neutral-800 border border-neutral-700 rounded text-white focus:outline-none focus:border-sky-500"
                />
                <p className="mt-1 text-[11px] text-neutral-400">
                  Nested folder paths (e.g. app/utils) will be created automatically.
                </p>
              </div>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setIsNewFolderDialogOpen(false)}
                  className="px-2.5 py-1 text-xs text-neutral-300 hover:bg-neutral-800 rounded"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={!newFolderPath.trim()}
                  className="px-3 py-1 text-xs font-medium text-white bg-sky-600 hover:bg-sky-500 disabled:opacity-50 rounded"
                >
                  Create
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Rename File / Folder Modal */}
      {renameTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="w-full max-w-sm bg-neutral-900 border border-neutral-800 rounded-lg shadow-xl p-4">
            <h3 className="text-sm font-medium text-white mb-2">
              Rename {renameTarget.isDirectory ? 'Folder' : 'File'}
            </h3>
            <form onSubmit={handleRenameSubmit} className="space-y-3">
              <div>
                <input
                  type="text"
                  autoFocus
                  value={renameValue}
                  onChange={(e) => setRenameValue(e.target.value)}
                  className="w-full px-3 py-1.5 text-xs bg-neutral-800 border border-neutral-700 rounded text-white focus:outline-none focus:border-sky-500"
                />
                <p className="mt-1 text-[11px] text-neutral-400">
                  Enter the new name or path within the workspace.
                </p>
                {renameError && (
                  <p className="mt-1.5 text-[11px] text-rose-400">{renameError}</p>
                )}
              </div>
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setRenameTarget(null)}
                  className="px-2.5 py-1 text-xs text-neutral-300 hover:bg-neutral-800 rounded"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={!renameValue.trim() || renameValue.trim() === renameTarget.path}
                  className="px-3 py-1 text-xs font-medium text-white bg-sky-600 hover:bg-sky-500 disabled:opacity-50 rounded"
                >
                  Rename
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Confirm Delete Dialog */}
      <ConfirmDialog
        isOpen={Boolean(deleteTarget)}
        title={deleteTarget?.isDirectory ? 'Delete Folder' : 'Delete File'}
        message={
          deleteTarget?.isDirectory
            ? `Are you sure you want to permanently delete folder "${deleteTarget.path}" and all files inside it? This cannot be undone.`
            : `Are you sure you want to permanently delete "${deleteTarget?.path}"? This cannot be undone.`
        }
        confirmLabel="Delete"
        isDestructive
        onConfirm={handleConfirmDelete}
        onCancel={() => setDeleteTarget(null)}
      />
    </div>
  );
};
