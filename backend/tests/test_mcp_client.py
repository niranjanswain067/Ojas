"""
Unit and integration tests for Ojas MCP Client, Built-in Workspace Tools,
Tool-Calling Parser, ReAct Agent Loop, and MCP API Routes.
"""

import json
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any, Iterator, List, Optional
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.app.events.event_bus import EventBus
from backend.app.llm.client import LLMClient, ToolCallRequest, ToolTurnResponse, parse_tool_calls_from_message
from backend.app.mcp.client import McpClientManager
from backend.app.mcp.router import ToolRegistry
from backend.app.orchestrator import Orchestrator
from backend.app.schemas.mcp import McpServerConfig
from backend.app.storage.db import init_database
from backend.app.storage.project_store import create_project, delete_project
from backend.app.tasks.task_manager import TaskManager


def setup_module():
    init_database()


def test_parse_tool_calls_openai_and_qwen_fallback():
    # OpenAI structured tool_calls
    msg1 = {
        "content": "",
        "tool_calls": [
            {
                "id": "tc_1",
                "function": {"name": "read_file", "arguments": '{"file_path": "index.html"}'},
            }
        ],
    }
    res1 = parse_tool_calls_from_message(msg1)
    assert len(res1.tool_calls) == 1
    assert res1.tool_calls[0].name == "read_file"
    assert res1.tool_calls[0].arguments == {"file_path": "index.html"}

    # Qwen/Hermes <tool_call> fallback
    msg2 = {
        "content": 'Checking files first.\n<tool_call>{"name": "list_files", "arguments": {}}</tool_call>'
    }
    res2 = parse_tool_calls_from_message(msg2)
    assert len(res2.tool_calls) == 1
    assert res2.tool_calls[0].name == "list_files"
    assert res2.content == "Checking files first."


def test_builtin_tools_and_path_traversal_guard():
    proj = create_project("MCP Builtin Test")
    project_id = proj["id"]
    try:
        registry = ToolRegistry(project_id=project_id, mcp_manager=McpClientManager(config_path=Path(tempfile.gettempdir()) / f"mcp_{uuid.uuid4().hex}.json"))
        names = {t.name for t in registry.list_tools()}
        assert {
            "list_files",
            "read_file",
            "write_file",
            "edit_file",
            "delete_file",
            "search_files",
            "run_static_check",
            "run_tests",
            "search_requirements",
        }.issubset(names)

        # Create
        w_res = registry.execute_tool("write_file", {"file_path": "calc.py", "content": "def add(a: int, b: int) -> int:\n    return a + b\n"})
        assert w_res.success is True
        assert "PASSED" in w_res.output

        # Read & Search
        l_res = registry.execute_tool("list_files", {})
        assert "calc.py" in l_res.output

        r_res = registry.execute_tool("read_file", {"file_path": "calc.py"})
        assert "def add" in r_res.output

        s_res = registry.execute_tool("search_files", {"query": "return a + b"})
        assert "calc.py:2:" in s_res.output

        # Update (targeted edit_file)
        e_res = registry.execute_tool(
            "edit_file",
            {
                "file_path": "calc.py",
                "old_text": "return a + b",
                "new_text": "return int(a + b)",
            },
        )
        assert e_res.success is True
        assert "int(a + b)" in registry.execute_tool("read_file", {"file_path": "calc.py"}).output

        # Delete
        d_res = registry.execute_tool("delete_file", {"file_path": "calc.py"})
        assert d_res.success is True
        assert "empty" in registry.execute_tool("list_files", {}).output.lower()

        # Traversal blocked
        bad_res = registry.execute_tool("read_file", {"file_path": "../../etc/passwd"})
        assert bad_res.success is False
        assert bad_res.is_error is True
    finally:
        delete_project(project_id)


def test_real_stdio_mcp_server_roundtrip():
    server_script = '''
from mcp.server.mcpserver import MCPServer
mcp = MCPServer("EchoTestServer")

@mcp.tool()
def echo_sum(a: int, b: int) -> str:
    """Return a + b as string."""
    return str(a + b)

if __name__ == "__main__":
    mcp.run(transport="stdio")
'''
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        srv_file = tmp / "echo_mcp.py"
        srv_file.write_text(server_script, encoding="utf-8")
        cfg_file = tmp / "mcp_servers.json"

        mgr = McpClientManager(config_path=cfg_file)
        try:
            status = mgr.upsert_server(
                McpServerConfig(
                    name="echo_srv",
                    transport="stdio",
                    command=sys.executable,
                    args=[str(srv_file)],
                    enabled=True,
                ),
                connect_now=True,
            )
            assert status.connected is True, f"Connection failed: {status.error}"
            assert any(t.name == "echo_sum" for t in status.tools)

            proj = create_project("MCP External Tool Test")
            try:
                registry = ToolRegistry(project_id=proj["id"], mcp_manager=mgr)
                tool_res = registry.execute_tool("mcp__echo_srv__echo_sum", {"a": 19, "b": 23})
                assert tool_res.success is True
                assert "42" in tool_res.output
            finally:
                delete_project(proj["id"])
        finally:
            mgr.disconnect_all()


class _MockToolLLM(LLMClient):
    def __init__(self, turns: List[ToolTurnResponse]) -> None:
        self._turns = list(turns)
        self.received_messages: List[Any] = []

    def generate(self, prompt: str, max_tokens: int = 512, temperature: float = 0.2, stop=None) -> str:
        return ""

    def stream(self, prompt: str, max_tokens: int = 512, temperature: float = 0.2, stop=None) -> Iterator[str]:
        yield ""

    def is_loaded(self) -> bool:
        return True

    def get_info(self) -> dict:
        return {"model_name": "mock-tool-llm", "load_time_seconds": 0.01}

    def generate_with_tools(self, messages, tools, max_tokens: int = 2048, temperature: float = 0.1) -> ToolTurnResponse:
        self.received_messages.append(list(messages))
        if self._turns:
            return self._turns.pop(0)
        return ToolTurnResponse(content="All done and verified.")


def test_orchestrator_run_mcp_agent_react_loop():
    proj = create_project("MCP ReAct Agent Test")
    project_id = proj["id"]
    try:
        turns = [
            ToolTurnResponse(
                content="Writing math.py and test_math.py",
                tool_calls=[
                    ToolCallRequest(
                        id="c1",
                        name="write_file",
                        arguments={
                            "file_path": "math_ops.py",
                            "content": "def mul(a: int, b: int) -> int:\n    return a * b\n",
                        },
                    ),
                    ToolCallRequest(
                        id="c2",
                        name="write_file",
                        arguments={
                            "file_path": "test_math_ops.py",
                            "content": "from math_ops import mul\ndef test_mul():\n    assert mul(6, 7) == 42\n",
                        },
                    ),
                ],
            ),
            # Deliberately omit explicit run_tests to verify the automated verification guard runs!
            ToolTurnResponse(content="Implemented mul(a, b) and unit tests.", tool_calls=[]),
        ]

        llm = _MockToolLLM(turns)
        mgr = McpClientManager(config_path=Path(tempfile.gettempdir()) / f"mcp_{uuid.uuid4().hex}.json")
        orch = Orchestrator(
            llm_client=llm,
            task_manager=TaskManager(),
            event_bus=EventBus(),
            mcp_manager=mgr,
        )

        res = orch.run_mcp_agent(
            project_id,
            prompt="Build mul function with tests",
            chat_history=[
                {"role": "user", "content": "Hello Ojas"},
                {"role": "assistant", "content": "Ready to help with this workspace."},
            ],
        )
        assert res.success is True
        assert res.status == "completed"
        assert "math_ops.py" in res.files_generated
        assert "test_math_ops.py" in res.files_generated
        sent_roles = [m["role"] for m in llm.received_messages[0]]
        assert sent_roles[:4] == ["system", "user", "assistant", "user"]
    finally:
        delete_project(project_id)


def test_orchestrator_run_mcp_agent_fast_greeting():
    proj = create_project("MCP Greeting Test")
    project_id = proj["id"]
    try:
        class _StreamGreetingLLM(_MockToolLLM):
            def stream_with_system(self, system: str, user: str, max_tokens: int = 512, temperature: float = 0.2, stop=None):
                assert "Current workspace files:" in system
                for w in ["Hello! ", "How ", "can I help?"]:
                    yield w

        llm = _StreamGreetingLLM([])
        mgr = McpClientManager(config_path=Path(tempfile.gettempdir()) / f"mcp_{uuid.uuid4().hex}.json")
        orch = Orchestrator(llm_client=llm, task_manager=TaskManager(), event_bus=EventBus(), mcp_manager=mgr)

        res = orch.run_mcp_agent(project_id, prompt="hi")
        assert res.success is True
        assert "Hello! How can I help?" in res.message
        assert len(llm.received_messages) == 0  # bypassed heavy tool-schema call
    finally:
        delete_project(project_id)


def test_orchestrator_run_mcp_agent_preloads_referenced_file():
    from backend.app.storage.file_store import write_file as fs_write

    proj = create_project("MCP Preload File Test")
    project_id = proj["id"]
    try:
        fs_write(project_id, "taskManager.js", "function addTask(t) { return [t]; }")
        llm = _MockToolLLM([ToolTurnResponse(content="taskManager.js defines addTask(t).", tool_calls=[])])
        mgr = McpClientManager(config_path=Path(tempfile.gettempdir()) / f"mcp_{uuid.uuid4().hex}.json")
        orch = Orchestrator(llm_client=llm, task_manager=TaskManager(), event_bus=EventBus(), mcp_manager=mgr)

        res = orch.run_mcp_agent(project_id, prompt="what does taskManager.js do?")
        assert res.success is True
        sys_msg = llm.received_messages[0][0]["content"]
        assert "function addTask(t)" in sys_msg
    finally:
        delete_project(project_id)


def test_orchestrator_run_mcp_agent_applies_labeled_markdown_fallback():
    from backend.app.storage.file_store import read_file as fs_read, write_file as fs_write

    proj = create_project("MCP Markdown Fallback Test")
    project_id = proj["id"]
    try:
        fs_write(project_id, "math_mod.py", "def add(a: int, b: int) -> int:\n    return a + b\n")
        fs_write(project_id, "index.html", "<html><body><h1>App</h1></body></html>")
        markdown_reply = (
            "Here's the updated `math_mod.py` file:\n\n"
            "```python\n"
            "def add(a: int, b: int) -> int:\n"
            "    return a + b\n\n"
            "def sub(a: int, b: int) -> int:\n"
            "    return a - b\n"
            "```\n\n"
            "### Updated `index.html`\n"
            "```html\n"
            "<html><body><h1>Updated App</h1></body></html>\n"
            "```\n"
        )
        llm = _MockToolLLM([ToolTurnResponse(content=markdown_reply, tool_calls=[])])
        mgr = McpClientManager(config_path=Path(tempfile.gettempdir()) / f"mcp_{uuid.uuid4().hex}.json")
        orch = Orchestrator(llm_client=llm, task_manager=TaskManager(), event_bus=EventBus(), mcp_manager=mgr)

        res = orch.run_mcp_agent(project_id, prompt="Add a sub function to math_mod.py and update index.html")
        assert res.success is True
        assert "math_mod.py" in res.files_generated
        assert "index.html" in res.files_generated
        assert "def sub(" in fs_read(project_id, "math_mod.py").content
        assert "Updated App" in fs_read(project_id, "index.html").content
    finally:
        delete_project(project_id)


def test_orchestrator_run_mcp_agent_labeled_blocks_with_run_tests_no_repeat():
    from backend.app.storage.file_store import read_file as fs_read, write_file as fs_write

    proj = create_project("MCP No Repeat Test")
    project_id = proj["id"]
    try:
        fs_write(
            project_id,
            "index.html",
            "<html><body><button onclick=\"addTask()\">Add</button><button onclick=\"editTask()\">Edit</button><ul id=\"task-list\"></ul><script src=\"script.js\"></script></body></html>",
        )
        fs_write(
            project_id,
            "script.js",
            "function addTask() {}\nfunction editTask() {}\n",
        )
        step1_reply = (
            "### Step 1: Update `index.html`\n\n"
            "```html\n"
            "<html><body><button onclick=\"addTask()\">Add</button><ul id=\"task-list\"></ul><script src=\"script.js\"></script></body></html>\n"
            "```\n\n"
            "### Step 2: Update `script.js`\n\n"
            "```javascript\n"
            "function addTask() {}\n"
            "```\n"
        )
        turns = [
            ToolTurnResponse(
                content=step1_reply,
                tool_calls=[ToolCallRequest(id="t1", name="run_tests", arguments={})],
            ),
            ToolTurnResponse(content="Removed the edit button and verified tests.", tool_calls=[]),
            # Should NEVER reach a 3rd turn (no repeat/nudge)
            ToolTurnResponse(content="REPEATED OUTPUT SHOULD NOT HAPPEN", tool_calls=[]),
        ]
        llm = _MockToolLLM(turns)
        mgr = McpClientManager(config_path=Path(tempfile.gettempdir()) / f"mcp_{uuid.uuid4().hex}.json")
        orch = Orchestrator(llm_client=llm, task_manager=TaskManager(), event_bus=EventBus(), mcp_manager=mgr)

        res = orch.run_mcp_agent(project_id, prompt="remove the edit button")
        assert res.success is True
        assert "index.html" in res.files_generated
        assert "script.js" in res.files_generated
        assert "editTask" not in fs_read(project_id, "index.html").content
        assert "editTask" not in fs_read(project_id, "script.js").content
        assert len(llm.received_messages) == 2
        assert "REPEATED OUTPUT" not in (res.message or "")
    finally:
        delete_project(project_id)


def test_orchestrator_run_mcp_agent_continues_after_truncated_code_block():
    from backend.app.storage.file_store import read_file as fs_read

    proj = create_project("MCP Truncation Continuation Test")
    project_id = proj["id"]
    try:
        truncated_step1 = (
            "### Step 1: Create `index.html`\n\n"
            "```html\n"
            "<html><body><h1>Library</h1><script src=\"script.js\"></script></body></html>\n"
            "```\n\n"
            "### Step 2: Create `script.js`\n\n"
            "```javascript\n"
            "function updateDashboard() {\n"
            "    render"
        )
        turns = [
            ToolTurnResponse(content=truncated_step1, tool_calls=[]),
            ToolTurnResponse(
                content="",
                tool_calls=[
                    ToolCallRequest(
                        id="w_js",
                        name="write_file",
                        arguments={
                            "file_path": "script.js",
                            "content": "function updateDashboard() { return true; }\n",
                        },
                    )
                ],
            ),
            ToolTurnResponse(content="All files created and verified.", tool_calls=[]),
        ]
        llm = _MockToolLLM(turns)
        mgr = McpClientManager(config_path=Path(tempfile.gettempdir()) / f"mcp_{uuid.uuid4().hex}.json")
        orch = Orchestrator(llm_client=llm, task_manager=TaskManager(), event_bus=EventBus(), mcp_manager=mgr)

        res = orch.run_mcp_agent(project_id, prompt="Build a library management system with index.html and script.js")
        assert res.success is True
        assert "index.html" in res.files_generated
        assert "script.js" in res.files_generated
        assert "return true" in fs_read(project_id, "script.js").content
    finally:
        delete_project(project_id)


def test_orchestrator_run_mcp_agent_infers_unlabeled_web_blocks_with_typo_prompt():
    from backend.app.storage.file_store import read_file as fs_read

    proj = create_project("MCP Unlabeled Blocks Test")
    project_id = proj["id"]
    try:
        reply = (
            "Here is the calculator code:\n\n"
            "```html\n"
            "<!DOCTYPE html><html><body><h1 id=\"title\">Calc</h1><script src=\"script.js\"></script></body></html>\n"
            "```\n\n"
            "```css\n"
            "body { font-family: sans-serif; }\n"
            "```\n\n"
            "```javascript\n"
            "function calc() { return 42; }\n"
            "```\n"
        )
        llm = _MockToolLLM([ToolTurnResponse(content=reply, tool_calls=[])])
        mgr = McpClientManager(config_path=Path(tempfile.gettempdir()) / f"mcp_{uuid.uuid4().hex}.json")
        orch = Orchestrator(llm_client=llm, task_manager=TaskManager(), event_bus=EventBus(), mcp_manager=mgr)

        res = orch.run_mcp_agent(project_id, prompt="builed a calculater")
        assert res.success is True
        assert set(["index.html", "style.css", "script.js"]).issubset(set(res.files_generated))
        assert "Calc" in fs_read(project_id, "index.html").content
        assert "font-family" in fs_read(project_id, "style.css").content
        assert "return 42" in fs_read(project_id, "script.js").content
    finally:
        delete_project(project_id)


def test_orchestrator_run_mcp_agent_smart_file_retrieval_large_project():
    from backend.app.storage.file_store import write_file as fs_write

    proj = create_project("MCP Smart Retrieval Test")
    project_id = proj["id"]
    try:
        # Create a >4500 char multi-folder project where only one nested file handles billing/invoice
        filler = "# filler line\n" * 200
        fs_write(project_id, "src/utils/helpers.py", filler)
        fs_write(project_id, "src/ui/dashboard.py", filler)
        fs_write(project_id, "src/billing/invoice.py", "def calculate_invoice_total(amount):\n    return amount * 1.18\n")

        llm = _MockToolLLM([ToolTurnResponse(content="calculate_invoice_total multiplies amount by 1.18.", tool_calls=[])])
        mgr = McpClientManager(config_path=Path(tempfile.gettempdir()) / f"mcp_{uuid.uuid4().hex}.json")
        orch = Orchestrator(llm_client=llm, task_manager=TaskManager(), event_bus=EventBus(), mcp_manager=mgr)

        res = orch.run_mcp_agent(project_id, prompt="How does invoice calculation work?")
        assert res.success is True
        sys_msg = llm.received_messages[0][0]["content"]
        assert "src/billing/invoice.py" in sys_msg
        assert "calculate_invoice_total" in sys_msg
    finally:
        delete_project(project_id)


def test_orchestrator_run_mcp_agent_targeted_edit_file_preserves_existing():
    from backend.app.storage.file_store import read_file as fs_read, write_file as fs_write

    proj = create_project("MCP Targeted Edit Test")
    project_id = proj["id"]
    try:
        original = "function keepMe() { return 1; }\nfunction targetMe() { return 2; }\n"
        fs_write(project_id, "app.py", original)
        turns = [
            ToolTurnResponse(
                content="",
                tool_calls=[
                    ToolCallRequest(
                        id="e1",
                        name="edit_file",
                        arguments={
                            "file_path": "app.py",
                            "old_text": "function targetMe() { return 2; }",
                            "new_text": "function targetMe() { return 42; }",
                        },
                    )
                ],
            ),
            ToolTurnResponse(content="Patched targetMe() only.", tool_calls=[]),
        ]
        llm = _MockToolLLM(turns)
        mgr = McpClientManager(config_path=Path(tempfile.gettempdir()) / f"mcp_{uuid.uuid4().hex}.json")
        orch = Orchestrator(llm_client=llm, task_manager=TaskManager(), event_bus=EventBus(), mcp_manager=mgr)

        res = orch.run_mcp_agent(project_id, prompt="Change targetMe to return 42")
        assert res.success is True
        assert "EDITING RULE:" in llm.received_messages[0][0]["content"]
        updated = fs_read(project_id, "app.py").content
        assert "function keepMe() { return 1; }" in updated
        assert "function targetMe() { return 42; }" in updated
    finally:
        delete_project(project_id)


def test_mcp_api_endpoints():
    with tempfile.TemporaryDirectory() as tmpdir:
        cfg_file = Path(tmpdir) / "mcp_servers.json"
        mgr = McpClientManager(config_path=cfg_file)
        try:
            mock_llm = MagicMock()
            mock_llm.is_loaded.return_value = True
            mock_llm.get_info.return_value = {"model_name": "mock", "load_time_seconds": 0.01}

            with patch("backend.app.llm.llama_cpp_client.LlamaCppClient", return_value=mock_llm), patch(
                "backend.app.api.mcp.get_mcp_manager", return_value=mgr
            ), patch("backend.app.mcp.client.get_mcp_manager", return_value=mgr):
                from backend.app.main import app

                with TestClient(app) as client:
                    r_list = client.get("/api/mcp/servers")
                    assert r_list.status_code == 200
                    body = r_list.json()
                    assert body["servers"] == []
                    assert len(body["builtin_tools"]) == 9

                    r_add = client.post(
                        "/api/mcp/servers",
                        json={
                            "name": "disabled_test",
                            "transport": "stdio",
                            "command": "python",
                            "args": ["--version"],
                            "env": {},
                            "enabled": False,
                        },
                    )
                    assert r_add.status_code == 201
                    assert r_add.json()["name"] == "disabled_test"

                    r_del = client.delete("/api/mcp/servers/disabled_test")
                    assert r_del.status_code == 200
                    assert r_del.json()["removed"] is True
        finally:
            mgr.disconnect_all()
