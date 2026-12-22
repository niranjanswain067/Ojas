"""
Ojas Desktop Application Entry Point.

Starts the local FastAPI backend on localhost and opens the Ojas IDE inside
a native Windows desktop window via pywebview (Edge WebView2).
"""

import socket
import sys
import threading
import time
import urllib.request
from pathlib import Path

import uvicorn
import webview


def _find_free_port(preferred: int = 8000) -> int:
    """Return `preferred` if available, otherwise bind an ephemeral port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        if sock.connect_ex(("127.0.0.1", preferred)) != 0:
            return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_server(url: str, timeout_s: float = 30.0) -> bool:
    """Poll the local FastAPI health endpoint until ready or timeout."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.25)
    return False


def main() -> None:
    # Ensure repo root is importable in non-frozen dev runs
    if not getattr(sys, "frozen", False):
        root = str(Path(__file__).resolve().parent)
        if root not in sys.path:
            sys.path.insert(0, root)

    port = _find_free_port(8000)
    base_url = f"http://127.0.0.1:{port}"

    from backend.app.main import app  # noqa: E402

    server = uvicorn.Server(
        uvicorn.Config(
            app=app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
        )
    )
    server_thread = threading.Thread(target=server.run, daemon=True, name="ojas-uvicorn")
    server_thread.start()

    _wait_for_server(f"{base_url}/api/health", timeout_s=30.0)

    try:
        webview.create_window(
            title="Ojas — Autonomous Local AI IDE",
            url=base_url,
            width=1360,
            height=860,
            min_size=(960, 640),
        )
        webview.start()
    finally:
        server.should_exit = True
        server_thread.join(timeout=3.0)


if __name__ == "__main__":
    main()
