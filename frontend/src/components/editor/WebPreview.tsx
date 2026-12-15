/**
 * Live Web Preview component for Ojas Workspace.
 * Serves workspace HTML/CSS/JS files via /api/projects/{projectId}/preview/
 * inside a sandboxed iframe with entry-file selection and instant reload.
 */

import React, { useEffect, useMemo, useState } from 'react';
import { ExternalLink, Globe, RefreshCw } from 'lucide-react';
import type { FileNode } from '../../api/types';

interface WebPreviewProps {
  projectId: string;
  fileTree: FileNode[];
  activeFilePath?: string | null;
  revision?: number;
}

function collectHtmlFiles(nodes: FileNode[]): string[] {
  const results: string[] = [];
  const walk = (list: FileNode[]) => {
    for (const node of list) {
      if (node.type === 'directory') {
        if (node.name === 'documents' || node.name === 'tests') continue;
        if (node.children) walk(node.children);
      } else if (/\.html?$/i.test(node.name)) {
        results.push(node.path);
      }
    }
  };
  walk(nodes);
  return results;
}

export const WebPreview: React.FC<WebPreviewProps> = ({
  projectId,
  fileTree,
  activeFilePath,
  revision = 0,
}) => {
  const htmlFiles = useMemo(() => collectHtmlFiles(fileTree), [fileTree]);
  const [selectedHtml, setSelectedHtml] = useState<string>('');
  const [manualNonce, setManualNonce] = useState(0);

  useEffect(() => {
    if (htmlFiles.length === 0) {
      setSelectedHtml('');
      return;
    }
    if (activeFilePath && htmlFiles.includes(activeFilePath)) {
      setSelectedHtml(activeFilePath);
      return;
    }
    if (selectedHtml && htmlFiles.includes(selectedHtml)) {
      return;
    }
    const rootIndex = htmlFiles.find((p) => p.toLowerCase() === 'index.html');
    setSelectedHtml(rootIndex || htmlFiles[0]);
  }, [htmlFiles, activeFilePath, selectedHtml]);

  if (htmlFiles.length === 0 || !selectedHtml) {
    return (
      <div className="flex flex-col items-center justify-center h-full bg-neutral-900/40 text-neutral-400 p-8 select-none text-center">
        <Globe className="w-10 h-10 text-neutral-600 mb-3" />
        <h3 className="text-sm font-medium text-neutral-300">No HTML file to preview</h3>
        <p className="text-xs text-neutral-400 mt-1 max-w-sm">
          Create or ask Ojas to build an <code className="text-sky-400">index.html</code> file to see a live interactive preview here.
        </p>
      </div>
    );
  }

  const encodedPath = selectedHtml
    .split('/')
    .map((seg) => encodeURIComponent(seg))
    .join('/');
  const previewUrl = `/api/projects/${encodeURIComponent(projectId)}/preview/${encodedPath}`;

  return (
    <div className="flex flex-col h-full bg-neutral-950 overflow-hidden">
      {/* Preview Toolbar */}
      <div className="flex items-center justify-between gap-2 px-2.5 py-1.5 bg-neutral-900 border-b border-neutral-800 text-xs">
        <div className="flex items-center gap-2 min-w-0 flex-1">
          <Globe className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
          <span className="text-[11px] font-medium text-neutral-400 shrink-0">Preview:</span>
          {htmlFiles.length > 1 ? (
            <select
              value={selectedHtml}
              onChange={(e) => setSelectedHtml(e.target.value)}
              className="bg-neutral-800 border border-neutral-700 text-neutral-200 text-[11px] rounded px-2 py-0.5 focus:outline-none focus:border-sky-500 truncate max-w-[240px]"
            >
              {htmlFiles.map((fp) => (
                <option key={fp} value={fp}>
                  {fp}
                </option>
              ))}
            </select>
          ) : (
            <span className="text-[11px] font-mono text-neutral-200 truncate">{selectedHtml}</span>
          )}
        </div>

        <div className="flex items-center gap-1 shrink-0">
          <button
            type="button"
            onClick={() => setManualNonce((n) => n + 1)}
            title="Reload preview"
            aria-label="Reload preview"
            className="p-1 text-neutral-400 hover:text-white hover:bg-neutral-800 rounded transition-colors"
          >
            <RefreshCw className="w-3.5 h-3.5" />
          </button>
          <a
            href={previewUrl}
            target="_blank"
            rel="noopener noreferrer"
            title="Open preview in new browser tab"
            aria-label="Open in new tab"
            className="p-1 text-neutral-400 hover:text-white hover:bg-neutral-800 rounded transition-colors"
          >
            <ExternalLink className="w-3.5 h-3.5" />
          </a>
        </div>
      </div>

      {/* Sandboxed Live Preview Frame */}
      <div className="flex-1 bg-white overflow-hidden">
        <iframe
          key={`${selectedHtml}-${revision}-${manualNonce}`}
          src={previewUrl}
          title={`Live Preview: ${selectedHtml}`}
          className="w-full h-full border-0 bg-white"
          sandbox="allow-scripts allow-forms allow-modals allow-popups allow-same-origin"
        />
      </div>
    </div>
  );
};
