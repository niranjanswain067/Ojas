/**
 * Left Sidebar component for Ojas Workspace.
 * Displays the Code Explorer (FileTree).
 */

import React from 'react';
import { FileCode2 } from 'lucide-react';
import type { FileNode } from '../../api/types';
import type { SidebarTab } from '../../store/uiStore';
import { FileTree, type UploadedWorkspaceFile } from './FileTree';

interface SidebarProps {
  projectId?: string;
  currentTab: SidebarTab;
  onTabChange: (tab: SidebarTab) => void;
  fileTree: FileNode[];
  activeFilePath?: string | null;
  isLoadingFiles?: boolean;
  onSelectFile: (node: FileNode) => void;
  onSelectTest?: (filePath: string, functionName?: string | null) => void;
  onCreateFile?: (path: string) => void;
  onCreateFolder?: (path: string) => void | Promise<void>;
  onUploadFiles?: (files: UploadedWorkspaceFile[]) => void | Promise<void>;
  onDeleteFile?: (path: string) => void;
  onDeleteFolder?: (path: string) => void | Promise<void>;
  onRenameEntry?: (oldPath: string, newPath: string, isDirectory: boolean) => void | Promise<void>;
  onRefreshFiles?: () => void;
}

export const Sidebar: React.FC<SidebarProps> = ({
  onTabChange,
  fileTree,
  activeFilePath,
  isLoadingFiles = false,
  onSelectFile,
  onCreateFile,
  onCreateFolder,
  onUploadFiles,
  onDeleteFile,
  onDeleteFolder,
  onRenameEntry,
  onRefreshFiles,
}) => {
  return (
    <aside className="flex flex-col h-full bg-neutral-900 border-r border-neutral-800 text-neutral-200 select-none overflow-hidden">
      {/* Sidebar Header */}
      <div className="flex border-b border-neutral-800 bg-neutral-950/60 p-1 gap-1">
        <button
          type="button"
          onClick={() => onTabChange('code')}
          className="flex-1 flex items-center justify-center gap-1.5 py-1.5 text-xs font-medium rounded transition-colors bg-neutral-800 text-white shadow-sm"
        >
          <FileCode2 className="w-3.5 h-3.5 text-sky-400" />
          <span>Code</span>
        </button>
      </div>

      {/* File Tree */}
      <div className="flex-1 overflow-hidden">
        <FileTree
          tree={fileTree}
          activePath={activeFilePath}
          isLoading={isLoadingFiles}
          onSelectFile={onSelectFile}
          onCreateFile={onCreateFile}
          onCreateFolder={onCreateFolder}
          onUploadFiles={onUploadFiles}
          onDeleteFile={onDeleteFile}
          onDeleteFolder={onDeleteFolder}
          onRenameEntry={onRenameEntry}
          onRefresh={onRefreshFiles}
        />
      </div>
    </aside>
  );
};
