"""
FastAPI router for Workspace File Management.
Provides endpoints for file tree inspection, reading file contents,
saving/updating files, and deleting workspace files.
Strictly enforces workspace containment and rejects path traversal.
"""

import logging
import mimetypes
import subprocess
import sys
import time
from pathlib import Path
from fastapi import APIRouter, HTTPException, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from backend.app.schemas.files import (
    FileContentResponse,
    FileSaveRequest,
    FileSaveResponse,
    FileTreeResponse,
)
from backend.app.storage.file_store import (
    create_folder,
    delete_file,
    delete_folder,
    get_file_tree,
    read_file,
    rename_entry,
    resolve_safe_path,
    write_file,
)

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/projects/{project_id}/files",
    tags=["files"],
)

folders_router = APIRouter(
    prefix="/api/projects/{project_id}/folders",
    tags=["files"],
)


class FolderCreateRequest(BaseModel):
    path: str


@folders_router.post("", status_code=status.HTTP_201_CREATED)
@folders_router.post("/", status_code=status.HTTP_201_CREATED, include_in_schema=False)
def create_workspace_folder(project_id: str, body: FolderCreateRequest):
    """Create a folder (and parent folders) inside the project workspace."""
    try:
        rel_path = create_folder(project_id, body.path)
        return {"path": rel_path, "created": True}
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        logger.exception("Failed to create folder '%s' in project '%s'", body.path, project_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create folder: {exc}",
        )


@folders_router.delete("/{path:path}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workspace_folder(project_id: str, path: str):
    """Delete a folder and all its contents from the project workspace."""
    try:
        delete_folder(project_id, path)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except (ValueError, NotADirectoryError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        logger.exception("Failed to delete folder '%s' in project '%s'", path, project_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete folder: {exc}",
        )


rename_router = APIRouter(
    prefix="/api/projects/{project_id}/rename",
    tags=["files"],
)


class RenameEntryRequest(BaseModel):
    old_path: str
    new_path: str


@rename_router.patch("")
@rename_router.patch("/", include_in_schema=False)
def rename_workspace_entry(project_id: str, body: RenameEntryRequest):
    """Rename or move a file or folder inside the project workspace."""
    try:
        return rename_entry(project_id, body.old_path, body.new_path)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except Exception as exc:
        logger.exception("Failed to rename '%s' -> '%s' in project '%s'", body.old_path, body.new_path, project_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to rename: {exc}",
        )


preview_router = APIRouter(
    prefix="/api/projects/{project_id}/preview",
    tags=["files"],
)

_PREVIEW_MIME_OVERRIDES = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
}


@preview_router.get("/{file_path:path}")
def preview_workspace_file(project_id: str, file_path: str):
    """Serve static workspace files (HTML, CSS, JS, images) for live IDE preview."""
    clean_path = (file_path or "index.html").strip().lstrip("/") or "index.html"
    try:
        target = resolve_safe_path(project_id, clean_path)
    except KeyError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    if target.is_dir():
        target = target / "index.html"
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"File '{clean_path}' not found.")

    suffix = target.suffix.lower()
    media_type = _PREVIEW_MIME_OVERRIDES.get(suffix) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
    return FileResponse(
        path=target,
        media_type=media_type,
        headers={"Cache-Control": "no-store, max-age=0"},
    )


terminal_router = APIRouter(
    prefix="/api/projects/{project_id}/terminal",
    tags=["files"],
)


class TerminalExecRequest(BaseModel):
    command: str


@terminal_router.post("/exec")
def exec_workspace_command(project_id: str, body: TerminalExecRequest):
    """Execute a command inside the project's workspace directory."""
    from backend.app.storage.project_store import get_project, get_workspace_dir

    project = get_project(project_id)
    if not project:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Project '{project_id}' not found.")

    cmd = (body.command or "").strip()
    if not cmd:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Command cannot be empty.")

    lowered = cmd.lower()
    blocked_patterns = ("shutdown", "format ", "rm -rf /", "del /s /q c:\\", "rd /s /q c:\\")
    if any(b in lowered for b in blocked_patterns):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Command blocked by workspace safety policy.")

    ws_dir = get_workspace_dir(project_id).resolve()
    ws_dir.mkdir(parents=True, exist_ok=True)

    # Route `python ...` / `pytest ...` through the active runtime interpreter automatically
    effective_cmd = cmd
    if lowered == "python" or lowered.startswith("python "):
        effective_cmd = f'"{sys.executable}"{cmd[6:]}'
    elif lowered == "pytest" or lowered.startswith("pytest "):
        effective_cmd = f'"{sys.executable}" -m pytest{cmd[6:]}'

    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            effective_cmd,
            cwd=str(ws_dir),
            shell=True,
            capture_output=True,
            text=True,
            timeout=30,
            encoding="utf-8",
            errors="replace",
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "command": cmd,
            "stdout": proc.stdout or "",
            "stderr": proc.stderr or "",
            "exit_code": proc.returncode,
            "duration_ms": duration_ms,
        }
    except subprocess.TimeoutExpired as exc:
        duration_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "command": cmd,
            "stdout": (exc.stdout or "") if isinstance(exc.stdout, str) else "",
            "stderr": "Command timed out after 30 seconds.",
            "exit_code": 124,
            "duration_ms": duration_ms,
        }
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to execute command: {exc}",
        )


@router.get("", response_model=FileTreeResponse)
@router.get("/", response_model=FileTreeResponse, include_in_schema=False)
def list_workspace_files(project_id: str) -> FileTreeResponse:
    """
    Get recursive file tree of the project workspace.
    """
    try:
        return get_file_tree(project_id)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except Exception as exc:
        logger.exception("Failed to build file tree for project '%s'", project_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to read workspace tree: {exc}",
        )


@router.get("/{path:path}", response_model=FileContentResponse)
def get_file_content(project_id: str, path: str) -> FileContentResponse:
    """
    Read the content and metadata of a specific file in the project workspace.
    """
    clean_path = path.strip()
    if not clean_path:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File path cannot be empty.",
        )

    try:
        return read_file(project_id, clean_path)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except IsADirectoryError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except Exception as exc:
        logger.exception("Error reading file '%s' in project '%s'", path, project_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to read file: {exc}",
        )


@router.put("/{path:path}", response_model=FileSaveResponse)
def save_workspace_file(
    project_id: str,
    path: str,
    body: FileSaveRequest,
) -> FileSaveResponse:
    """
    Create or save content to a file in the project workspace.
    Automatically creates any missing parent directories.
    """
    clean_path = path.strip()
    if not clean_path:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File path cannot be empty.",
        )

    try:
        return write_file(project_id, clean_path, body.content)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except IsADirectoryError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except Exception as exc:
        logger.exception("Error writing file '%s' in project '%s'", path, project_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to save file: {exc}",
        )


@router.delete("/{path:path}", status_code=status.HTTP_204_NO_CONTENT)
def remove_workspace_file(project_id: str, path: str) -> Response:
    """
    Delete a file from the project workspace.
    Prunes empty parent directories up to the workspace root.
    """
    clean_path = path.strip()
    if not clean_path:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File path cannot be empty.",
        )

    try:
        delete_file(project_id, clean_path)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except KeyError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        )
    except Exception as exc:
        logger.exception("Error deleting file '%s' in project '%s'", path, project_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete file: {exc}",
        )
