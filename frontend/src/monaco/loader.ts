/**
 * Monaco Editor Offline Configuration for Ojas.
 *
 * Configures @monaco-editor/react to use locally bundled monaco-editor
 * and Vite ?worker imports, completely eliminating CDN dependencies.
 */

import { loader } from '@monaco-editor/react';
import * as monaco from 'monaco-editor';

import 'monaco-editor/esm/vs/basic-languages/html/html.contribution';
import 'monaco-editor/esm/vs/basic-languages/css/css.contribution';
import 'monaco-editor/esm/vs/basic-languages/javascript/javascript.contribution';
import 'monaco-editor/esm/vs/basic-languages/typescript/typescript.contribution';
import 'monaco-editor/esm/vs/basic-languages/python/python.contribution';
import 'monaco-editor/esm/vs/basic-languages/markdown/markdown.contribution';
import 'monaco-editor/esm/vs/language/html/monaco.contribution';
import 'monaco-editor/esm/vs/language/css/monaco.contribution';
import 'monaco-editor/esm/vs/language/typescript/monaco.contribution';
import 'monaco-editor/esm/vs/language/json/monaco.contribution';

import editorWorker from 'monaco-editor/esm/vs/editor/editor.worker?worker';
import jsonWorker from 'monaco-editor/esm/vs/language/json/json.worker?worker';
import cssWorker from 'monaco-editor/esm/vs/language/css/css.worker?worker';
import htmlWorker from 'monaco-editor/esm/vs/language/html/html.worker?worker';
import tsWorker from 'monaco-editor/esm/vs/language/typescript/ts.worker?worker';

let isInitialized = false;

interface MonacoJsonLanguage {
  jsonDefaults?: {
    setDiagnosticsOptions: (opts: { validate: boolean; allowComments: boolean }) => void;
  };
}

export function initMonaco(): typeof monaco {
  if (isInitialized) {
    return monaco;
  }

  // Configure worker provider for Monaco using its native Environment interface
  window.MonacoEnvironment = {
    getWorker(_: unknown, label: string): Worker {
      switch (label) {
        case 'json':
          return new jsonWorker();
        case 'css':
        case 'scss':
        case 'less':
          return new cssWorker();
        case 'html':
        case 'handlebars':
        case 'razor':
          return new htmlWorker();
        case 'typescript':
        case 'javascript':
          return new tsWorker();
        default:
          return new editorWorker();
      }
    },
  };

  // Configure @monaco-editor/react loader to use local instance
  loader.config({ monaco });

  // Define Ojas dark theme (vibrant One Dark / VS Code Dark+ syntax colors)
  monaco.editor.defineTheme('ojas-dark', {
    base: 'vs-dark',
    inherit: true,
    rules: [
      { token: 'comment', foreground: '6B7280', fontStyle: 'italic' },
      { token: 'keyword', foreground: 'C678DD', fontStyle: 'bold' },
      { token: 'keyword.control', foreground: 'C678DD' },
      { token: 'string', foreground: '98C379' },
      { token: 'string.html', foreground: '98C379' },
      { token: 'number', foreground: 'D19A66' },
      { token: 'tag', foreground: 'E06C75' },
      { token: 'tag.html', foreground: 'E06C75' },
      { token: 'metatag', foreground: 'E06C75' },
      { token: 'metatag.html', foreground: 'E06C75' },
      { token: 'attribute.name', foreground: 'D19A66' },
      { token: 'attribute.name.html', foreground: 'D19A66' },
      { token: 'attribute.value', foreground: '98C379' },
      { token: 'attribute.value.html', foreground: '98C379' },
      { token: 'delimiter', foreground: 'ABB2BF' },
      { token: 'delimiter.html', foreground: 'ABB2BF' },
      { token: 'type', foreground: 'E5C07B' },
      { token: 'type.identifier', foreground: 'E5C07B' },
      { token: 'identifier', foreground: '61AFEF' },
      { token: 'variable', foreground: 'E06C75' },
      { token: 'operator', foreground: '56B6C2' },
    ],
    colors: {
      'editor.background': '#14181F',
      'editor.foreground': '#E6EAF0',
      'editorLineNumber.foreground': '#4B5563',
      'editorLineNumber.activeForeground': '#9CA3AF',
      'editor.lineHighlightBackground': '#1C222B',
      'editorCursor.foreground': '#6FA0E0',
      'editor.selectionBackground': '#2D3541',
    },
  });

  // Define Ojas light theme
  monaco.editor.defineTheme('ojas-light', {
    base: 'vs',
    inherit: true,
    rules: [
      { token: 'comment', foreground: '6B7280', fontStyle: 'italic' },
      { token: 'keyword', foreground: '1F3A5F', fontStyle: 'bold' },
      { token: 'string', foreground: '15803D' },
      { token: 'number', foreground: 'B45309' },
    ],
    colors: {
      'editor.background': '#FFFFFF',
      'editor.foreground': '#1B2430',
      'editorLineNumber.foreground': '#9CA3AF',
      'editorLineNumber.activeForeground': '#374151',
      'editor.lineHighlightBackground': '#F5F7FA',
      'editorCursor.foreground': '#1F3A5F',
      'editor.selectionBackground': '#E2E8F0',
    },
  });

  // JSON language defaults if available
  const languagesWithJson = monaco.languages as unknown as { json?: MonacoJsonLanguage };
  if (languagesWithJson.json?.jsonDefaults) {
    languagesWithJson.json.jsonDefaults.setDiagnosticsOptions({
      validate: true,
      allowComments: true,
    });
  }

  isInitialized = true;
  return monaco;
}

// Auto-initialize when module is loaded
initMonaco();

export { monaco };
