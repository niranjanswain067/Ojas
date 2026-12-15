"""
Built-in workspace, static check, test execution, and RAG tools exposed to the
Ojas autonomous tool-calling agent in MCP schema format.
"""

import json
import logging
from typing import Any, Callable, Dict, List, Optional

from backend.app.schemas.mcp import McpCallResult, McpToolSchema
from backend.app.storage.file_store import (
    delete_file as fs_delete_file,
    get_all_workspace_files,
    get_workspace_folders,
    read_file as fs_read_file,
    resolve_safe_path,
    write_file as fs_write_file,
)
from backend.app.validation.static_check import check_file
from backend.app.validation.test_runner import TestRunner

logger = logging.getLogger(__name__)


class BuiltinWorkspaceTools:
    """
    Project-scoped local tools giving the agent safe access to read, write,
    inspect, statically check, and test files inside workspace/<project_id>/.
    """

    def __init__(
        self,
        project_id: str,
        search_engine: Optional[Any] = None,
    ) -> None:
        self.project_id = project_id
        self.search_engine = search_engine
        self._handlers: Dict[str, Callable[[Dict[str, Any]], McpCallResult]] = {
            "list_files": self._tool_list_files,
            "read_file": self._tool_read_file,
            "write_file": self._tool_write_file,
            "edit_file": self._tool_edit_file,
            "delete_file": self._tool_delete_file,
            "search_files": self._tool_search_files,
            "run_static_check": self._tool_run_static_check,
            "run_tests": self._tool_run_tests,
            "search_requirements": self._tool_search_requirements,
        }

    @staticmethod
    def get_schemas() -> List[McpToolSchema]:
        """Return schemas for all built-in Ojas tools."""
        return [
            McpToolSchema(
                name="list_files",
                server_name="builtin",
                description="List workspace files.",
                input_schema={"type": "object", "properties": {}, "required": []},
            ),
            McpToolSchema(
                name="read_file",
                server_name="builtin",
                description="Read a workspace file.",
                input_schema={
                    "type": "object",
                    "properties": {"file_path": {"type": "string"}},
                    "required": ["file_path"],
                },
            ),
            McpToolSchema(
                name="write_file",
                server_name="builtin",
                description="Create or overwrite a file and check syntax.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "file_path": {"type": "string"},
                        "content": {"type": "string"},
                    },
                    "required": ["file_path", "content"],
                },
            ),
            McpToolSchema(
                name="edit_file",
                server_name="builtin",
                description="Replace exact old_text with new_text in an existing file.",
                input_schema={
                    "type": "object",
                    "properties": {
                        "file_path": {"type": "string"},
                        "old_text": {"type": "string"},
                        "new_text": {"type": "string"},
                    },
                    "required": ["file_path", "old_text", "new_text"],
                },
            ),
            McpToolSchema(
                name="delete_file",
                server_name="builtin",
                description="Delete a workspace file.",
                input_schema={
                    "type": "object",
                    "properties": {"file_path": {"type": "string"}},
                    "required": ["file_path"],
                },
            ),
            McpToolSchema(
                name="search_files",
                server_name="builtin",
                description="Search text across workspace files.",
                input_schema={
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                },
            ),
            McpToolSchema(
                name="run_static_check",
                server_name="builtin",
                description="Run syntax and HTML<->JS checks on a file.",
                input_schema={
                    "type": "object",
                    "properties": {"file_path": {"type": "string"}},
                    "required": ["file_path"],
                },
            ),
            McpToolSchema(
                name="run_tests",
                server_name="builtin",
                description="Run pytest or Node web verification tests.",
                input_schema={"type": "object", "properties": {}, "required": []},
            ),
            McpToolSchema(
                name="search_requirements",
                server_name="builtin",
                description="Search uploaded requirement docs.",
                input_schema={
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                },
            ),
        ]

    def has_tool(self, name: str) -> bool:
        return name in self._handlers

    def execute(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> McpCallResult:
        """Execute a built-in tool safely within the project workspace."""
        handler = self._handlers.get(name)
        if handler is None:
            return McpCallResult(
                tool_name=name,
                success=False,
                is_error=True,
                output=f"Unknown built-in tool: {name}",
            )
        try:
            return handler(arguments or {})
        except Exception as exc:
            return McpCallResult(
                tool_name=name,
                success=False,
                is_error=True,
                output=f"Tool '{name}' error: {type(exc).__name__}: {exc}",
            )

    def _tool_list_files(self, args: Dict[str, Any]) -> McpCallResult:
        files = get_all_workspace_files(self.project_id)
        folders = get_workspace_folders(self.project_id)
        if not files and not folders:
            return McpCallResult(tool_name="list_files", success=True, output="Workspace is currently empty (0 files).")
        parts: List[str] = []
        if folders:
            parts.append("Folders:\n" + "\n".join(f"- {d}/" for d in folders))
        if files:
            parts.append("Files:\n" + "\n".join(f"- {path} ({len(content)} chars)" for path, content in sorted(files.items())))
        return McpCallResult(tool_name="list_files", success=True, output="\n\n".join(parts))

    def _tool_read_file(self, args: Dict[str, Any]) -> McpCallResult:
        fp = str(args.get("file_path") or "").strip()
        if not fp:
            return McpCallResult(tool_name="read_file", success=False, is_error=True, output="Missing 'file_path'.")
        resolve_safe_path(self.project_id, fp)
        res = fs_read_file(self.project_id, fp)
        return McpCallResult(tool_name="read_file", success=True, output=res.content)

    def _tool_write_file(self, args: Dict[str, Any]) -> McpCallResult:
        fp = str(args.get("file_path") or "").strip()
        content = args.get("content")
        if not fp or content is None:
            return McpCallResult(
                tool_name="write_file",
                success=False,
                is_error=True,
                output="Both 'file_path' and 'content' are required.",
            )
        resolve_safe_path(self.project_id, fp)
        text = str(content)
        fs_write_file(self.project_id, fp, text)
        ws_files = get_all_workspace_files(self.project_id)
        check_res = check_file(text, fp, related_files=ws_files)
        if check_res.passed:
            return McpCallResult(
                tool_name="write_file",
                success=True,
                output=f"Wrote '{fp}' ({len(text)} chars). Static & contract checks PASSED.",
            )
        return McpCallResult(
            tool_name="write_file",
            success=False,
            is_error=True,
            output=f"Wrote '{fp}', but static check failed — fix these issues:\n{check_res.to_prompt_message()}",
        )

    def _tool_edit_file(self, args: Dict[str, Any]) -> McpCallResult:
        fp = str(args.get("file_path") or "").strip()
        old_text = args.get("old_text")
        new_text = args.get("new_text")
        if not fp or old_text is None or new_text is None:
            return McpCallResult(
                tool_name="edit_file",
                success=False,
                is_error=True,
                output="'file_path', 'old_text', and 'new_text' are all required.",
            )
        resolve_safe_path(self.project_id, fp)
        current = fs_read_file(self.project_id, fp).content
        old_s = str(old_text)
        new_s = str(new_text)
        if old_s not in current:
            return McpCallResult(
                tool_name="edit_file",
                success=False,
                is_error=True,
                output=f"'old_text' was not found in '{fp}'. Call read_file('{fp}') first to check exact contents.",
            )
        updated = current.replace(old_s, new_s, 1)
        fs_write_file(self.project_id, fp, updated)
        ws_files = get_all_workspace_files(self.project_id)
        check_res = check_file(updated, fp, related_files=ws_files)
        if check_res.passed:
            return McpCallResult(
                tool_name="edit_file",
                success=True,
                output=f"Edited '{fp}' successfully. Static & contract checks PASSED.",
            )
        return McpCallResult(
            tool_name="edit_file",
            success=False,
            is_error=True,
            output=f"Edited '{fp}', but static check failed — fix these issues:\n{check_res.to_prompt_message()}",
        )

    def _tool_delete_file(self, args: Dict[str, Any]) -> McpCallResult:
        fp = str(args.get("file_path") or "").strip()
        if not fp:
            return McpCallResult(tool_name="delete_file", success=False, is_error=True, output="Missing 'file_path'.")
        resolve_safe_path(self.project_id, fp)
        fs_delete_file(self.project_id, fp)
        return McpCallResult(
            tool_name="delete_file",
            success=True,
            output=f"Deleted '{fp}' from workspace.",
        )

    def _tool_search_files(self, args: Dict[str, Any]) -> McpCallResult:
        query = str(args.get("query") or "").strip()
        if not query:
            return McpCallResult(tool_name="search_files", success=False, is_error=True, output="Missing 'query'.")
        files = get_all_workspace_files(self.project_id)
        if not files:
            return McpCallResult(tool_name="search_files", success=True, output="Workspace is empty.")
        q_lower = query.lower()
        hits: List[str] = []
        for path, content in sorted(files.items()):
            for idx, line in enumerate(content.splitlines(), start=1):
                if q_lower in line.lower():
                    hits.append(f"{path}:{idx}: {line.strip()[:160]}")
                    if len(hits) >= 40:
                        break
            if len(hits) >= 40:
                break
        if not hits:
            return McpCallResult(tool_name="search_files", success=True, output=f"No matches for '{query}'.")
        return McpCallResult(tool_name="search_files", success=True, output="\n".join(hits))

    def _tool_run_static_check(self, args: Dict[str, Any]) -> McpCallResult:
        fp = str(args.get("file_path") or "").strip()
        if not fp:
            return McpCallResult(tool_name="run_static_check", success=False, is_error=True, output="Missing 'file_path'.")
        resolve_safe_path(self.project_id, fp)
        content = fs_read_file(self.project_id, fp).content
        ws_files = get_all_workspace_files(self.project_id)
        check_res = check_file(content, fp, related_files=ws_files)
        if check_res.passed:
            return McpCallResult(tool_name="run_static_check", success=True, output=f"'{fp}' passed all static checks.")
        return McpCallResult(tool_name="run_static_check", success=False, is_error=True, output=check_res.to_prompt_message())

    def _tool_run_tests(self, args: Dict[str, Any]) -> McpCallResult:
        res = TestRunner().run_tests(self.project_id)
        details = [f"Summary: {res.summary}"]
        for tc in res.results:
            status_line = f"- {tc.name}: {tc.result}"
            if tc.error_message:
                status_line += f" -> {tc.error_message}"
            details.append(status_line)
        return McpCallResult(
            tool_name="run_tests",
            success=res.success,
            is_error=not res.success,
            output="\n".join(details),
        )

    def _tool_search_requirements(self, args: Dict[str, Any]) -> McpCallResult:
        query = str(args.get("query") or "").strip()
        if not query:
            return McpCallResult(tool_name="search_requirements", success=False, is_error=True, output="Missing 'query'.")
        if not self.search_engine:
            return McpCallResult(tool_name="search_requirements", success=True, output="No requirement documents indexed for this project.")
        hits = self.search_engine.search(query, top_k=5)
        if not hits:
            return McpCallResult(tool_name="search_requirements", success=True, output="No matching requirements found.")
        formatted = []
        for h in hits:
            if hasattr(h, "req_id") and hasattr(h, "content"):
                formatted.append(f"[{h.req_id}] {h.content}")
            elif isinstance(h, dict):
                formatted.append(json.dumps(h))
            else:
                formatted.append(str(h))
        return McpCallResult(tool_name="search_requirements", success=True, output="\n\n".join(formatted))
