/**
 * Workspace Files API client functions for Ojas.
 */

import { apiDelete, apiGet, apiPatch, apiPost, apiPut } from './client';
import type {
  FileContentResponse,
  FileSaveResponse,
  FileTreeResponse,
} from './types';

/**
 * Fetch the recursive file tree for a project workspace.
 */
export async function getFileTree(projectId: string): Promise<FileTreeResponse> {
  return apiGet<FileTreeResponse>(`/projects/${projectId}/files`);
}

/**
 * Read the content and metadata of a file.
 */
export async function getFileContent(
  projectId: string,
  filePath: string
): Promise<FileContentResponse> {
  const cleanPath = filePath.replace(/^\/+/, '');
  return apiGet<FileContentResponse>(`/projects/${projectId}/files/${cleanPath}`);
}

/**
 * Save or overwrite a file in the project workspace.
 */
export async function saveFile(
  projectId: string,
  filePath: string,
  content: string
): Promise<FileSaveResponse> {
  const cleanPath = filePath.replace(/^\/+/, '');
  return apiPut<FileSaveResponse>(`/projects/${projectId}/files/${cleanPath}`, {
    content,
  });
}

/**
 * Delete a file from the project workspace.
 */
export async function deleteFile(
  projectId: string,
  filePath: string
): Promise<void> {
  const cleanPath = filePath.replace(/^\/+/, '');
  return apiDelete<void>(`/projects/${projectId}/files/${cleanPath}`);
}

/**
 * Create a folder in the project workspace.
 */
export async function createFolder(
  projectId: string,
  folderPath: string
): Promise<{ path: string; created: boolean }> {
  const cleanPath = folderPath.replace(/^\/+/, '');
  return apiPost<{ path: string; created: boolean }>(
    `/projects/${projectId}/folders`,
    { path: cleanPath }
  );
}

/**
 * Delete a folder and all its contents from the project workspace.
 */
export async function deleteFolder(
  projectId: string,
  folderPath: string
): Promise<void> {
  const cleanPath = folderPath.replace(/^\/+/, '');
  return apiDelete<void>(`/projects/${projectId}/folders/${cleanPath}`);
}

/**
 * Rename or move a file or folder in the project workspace.
 */
export async function renameEntry(
  projectId: string,
  oldPath: string,
  newPath: string
): Promise<{ old_path: string; new_path: string; type: 'file' | 'directory' }> {
  const cleanOld = oldPath.replace(/^\/+/, '');
  const cleanNew = newPath.replace(/^\/+/, '');
  return apiPatch<{ old_path: string; new_path: string; type: 'file' | 'directory' }>(
    `/projects/${projectId}/rename`,
    { old_path: cleanOld, new_path: cleanNew }
  );
}

export interface TerminalExecResponse {
  command: string;
  stdout: string;
  stderr: string;
  exit_code: number;
  duration_ms: number;
}

/**
 * Execute a shell command inside the project's workspace directory.
 */
export async function execTerminalCommand(
  projectId: string,
  command: string
): Promise<TerminalExecResponse> {
  return apiPost<TerminalExecResponse>(`/projects/${projectId}/terminal/exec`, {
    command,
  });
}
