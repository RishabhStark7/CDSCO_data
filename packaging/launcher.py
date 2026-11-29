"""PyInstaller entry point for standalone Windows executable packaging."""

from __future__ import annotations

import threading
import time
import webbrowser

import uvicorn

from backend.main import app


def _open_browser() -> None:
    time.sleep(1.8)
    webbrowser.open("http://127.0.0.1:8000")


def main() -> None:
    threading.Thread(target=_open_browser, daemon=True).start()
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="info")


if __name__ == "__main__":
    main()
