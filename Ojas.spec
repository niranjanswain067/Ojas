# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for Ojas Desktop Application (Windows --onedir)."""

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_dynamic_libs

datas = [
    ("frontend/dist", "frontend/dist"),
    ("backend/app/agents/prompts", "backend/app/agents/prompts"),
    ("config", "config"),
]
binaries = []
hiddenimports = [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "pydantic_settings",
    "webview",
    "pythonnet",
    "clr_loader",
]

for pkg in ("llama_cpp", "chromadb", "onnxruntime", "tokenizers", "mcp"):
    try:
        p_datas, p_bins, p_hidden = collect_all(pkg)
        datas += p_datas
        binaries += p_bins
        hiddenimports += p_hidden
    except Exception:
        pass

binaries += collect_dynamic_libs("llama_cpp")
datas += collect_data_files("llama_cpp")

a = Analysis(
    ["desktop_app.py"],
    pathex=["."],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Ojas",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="Ojas",
)
