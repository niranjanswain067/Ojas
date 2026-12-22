"""
Centralized runtime path resolution for Ojas.

In development mode (`not getattr(sys, "frozen", False)`):
  - `get_bundle_root()` and `get_data_root()` both return the repository root.

In packaged desktop `.exe` mode (`getattr(sys, "frozen", False)`):
  - `get_bundle_root()` returns `sys._MEIPASS` (read-only bundled assets:
    `frontend/dist`, `backend/app/agents/prompts`, default `config/`).
  - `get_data_root()` returns `%LOCALAPPDATA%\\Ojas` (or `OJAS_DATA_DIR`),
    ensuring SQLite, workspaces, logs, reports, and user config are writable
    even when installed in `C:\\Program Files\\Ojas`.
"""

import os
import shutil
import sys
from pathlib import Path


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False))


def get_bundle_root() -> Path:
    """Return the root directory containing bundled read-only assets."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent.parent


def get_install_dir() -> Path:
    """Return the folder containing the executable (or repo root in dev)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent.parent


def get_data_root() -> Path:
    """Return the writable root directory for database, workspaces, logs, and config."""
    override = os.environ.get("OJAS_DATA_DIR", "").strip()
    if override:
        p = Path(override).expanduser().resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p

    if is_frozen():
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Ojas"
        base.mkdir(parents=True, exist_ok=True)
        return base

    return Path(__file__).resolve().parent.parent.parent


def get_config_file(filename: str) -> Path:
    """
    Return path to a writable config file (e.g. 'settings.json').
    When frozen, seeds from bundled default config if absent in data root.
    """
    data_cfg = get_data_root() / "config" / filename
    if is_frozen() and not data_cfg.exists():
        bundled_cfg = get_bundle_root() / "config" / filename
        if bundled_cfg.is_file():
            data_cfg.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(bundled_cfg, data_cfg)
    return data_cfg


def resolve_model_path(model_path_str: str) -> Path:
    """
    Resolve a configured GGUF model path across:
      1. Absolute path (if given)
      2. Writable user data root (`%LOCALAPPDATA%\\Ojas\\...`)
      3. Executable install directory (`<install_dir>\\...`)
      4. PyInstaller bundle root (`_MEIPASS\\...`)
    """
    candidate = Path(model_path_str)
    if candidate.is_absolute():
        return candidate

    for root in (get_data_root(), get_install_dir(), get_bundle_root()):
        resolved = root / candidate
        if resolved.exists():
            return resolved

    return get_data_root() / candidate
