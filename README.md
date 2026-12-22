# Ojas

**Local Autonomous AI Software Engineering IDE.**

> An offline-first, local-LLM-driven IDE and coding agent that builds, inspects, edits, previews, and verifies software projects directly inside your local workspace. Nothing leaves your machine.

---

## Features

- **100% Offline Execution**: Powered by `llama-cpp-python` (GGUF models, e.g. Qwen2.5-Coder) with **256 MB RAM Prompt Prefix KV Caching** (`LlamaRAMCache`) for faster multi-step CPU inference, plus local embeddings (`fastembed` + `ChromaDB` + SQLite `FTS5`).
- **Autonomous MCP & Workspace Agent**:
  - Conversational IDE agent with full File & Folder CRUD (`list_files`, `read_file`, `write_file`, `edit_file`, `delete_file`, `search_files`, `run_static_check`, `run_tests`, `search_requirements`) and external MCP server support (`config/mcp_servers.json`).
  - **Smart File Retrieval**: Automatically ranks and preloads relevant files across larger multi-folder projects based on prompt keywords.
  - **Cross-File Verification**: Validates Python (`ast.parse`, `ruff`), HTML ↔ JS event/ID contracts, CSS, and runs `pytest` / Node.js DOM verification.
- **Interactive IDE Workspace**:
  - **Monaco Editor** with offline syntax highlighting (HTML, CSS, JavaScript, TypeScript, Python, JSON, Markdown).
  - **Live Web Preview**: **`Code` | `Split` | `Preview`** toggle serving HTML/CSS/JS apps live inside a sandboxed `<iframe>` with auto-reload on save or agent edits.
  - **Accept / Reject Diff View**: Side-by-side diff review for AI edits with **Accept**, **Accept All**, and **Reject & Revert** actions.
  - **Interactive Terminal**: Run `python`, `node`, `pytest`, and shell commands directly inside each project's workspace.
  - **Explorer File & Folder Management**: Create, rename, delete, drag-and-drop, and upload files or entire folders.
- **Project Dashboard & Export**:
  - Searchable project dashboard with light/dark/system themes, one-click **Download Project** (`.zip`), and **Delete All** management.
- **Windows Desktop Application (`.exe`)**:
  - Packageable into a native Windows desktop app (`Ojas.exe` via `pywebview` + PyInstaller) and installer (`OjasSetup.exe` via Inno Setup).

---

## Quick Start (Windows)

### Prerequisites
- Python virtual environment at `runtime/venv/` (Python 3.10–3.14)
- GGUF model placed at `models/ojas.gguf` (configured in `config/settings.json`)
- Built frontend bundle in `frontend/dist/`

### Option 1: Launch Web Mode
Double-click **`start.bat`** or run:
```bat
start.bat
```
Starts the FastAPI + Uvicorn server on `http://127.0.0.1:8000` and opens Ojas in your browser.

### Option 2: Launch or Build Desktop `.exe`
- **Run built desktop app**: Double-click `dist\Ojas\Ojas.exe` (reads `models\ojas.gguf` from `dist\Ojas\models\` or `%LOCALAPPDATA%\Ojas\models\`).
- **Rebuild `.exe` / Installer**:
```bat
build_desktop.bat
```
Builds `frontend/dist/`, packages `dist\Ojas\Ojas.exe` via `Ojas.spec`, and compiles `dist\installer\OjasSetup.exe` if Inno Setup 6 is installed.

---

## Project Structure

```text
Ojas/
├── backend/          # FastAPI backend, MCP client, orchestrator, RAG, validation, tests
├── frontend/         # React + TypeScript + Tailwind + Monaco IDE UI
├── config/           # settings.json (model & inference config) & mcp_servers.json
├── installer/        # Inno Setup script (ojas_setup.iss)
├── models/           # Local GGUF model files (e.g. ojas.gguf)
├── desktop_app.py    # Native desktop window launcher (pywebview + uvicorn)
├── Ojas.spec         # PyInstaller build specification
├── build_desktop.bat # One-click .exe / installer build script
├── run_server.py     # Local web server entry point
└── start.bat         # One-click browser launcher
```

---

## Development & Testing

### Backend Tests
```bat
runtime\venv\Scripts\pytest.exe backend/tests/ -v
```

### Frontend Build & Tests
```bat
cd frontend
npm test -- --run
npm run build
```

---

## Documentation

See the [docs/](docs/) directory for technical specifications:
- `01_Project_Requirement_Documentation.md` — System requirements
- `02_System_Architecture.md` — Component architecture and data flow
- `03_UI_Design.md` — UI layout and design system
- `05_Database_Schema.md` — SQLite + FTS5 schema
- `06_API_Specification.md` — REST & SSE API contracts
- `08_Setup_Guide.md` — Machine setup instructions
- `09_Implementation_Plan.md` — 20-phase roadmap
