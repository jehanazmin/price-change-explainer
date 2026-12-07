"""Start the system: pick a free port on 127.0.0.1, start the web server, open the browser.
Closing this window (or Ctrl+C) stops the system."""
from __future__ import annotations

import socket
import sys
import threading
import time
import webbrowser

import uvicorn

from .settings import load_settings


def free_port(preferred: int) -> int:
    for port in [preferred] + list(range(preferred + 1, preferred + 50)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> None:
    s = load_settings()
    port = free_port(int(s.get("APP_PORT", "8765")))
    url = f"http://127.0.0.1:{port}/"
    print("=" * 60)
    print(" Price Change Explainer is running at", url)
    print(" Keep this window open. Close it to stop the system.")
    print("=" * 60)
    if "--no-browser" not in sys.argv:
        threading.Thread(target=lambda: (time.sleep(1.5), webbrowser.open(url)), daemon=True).start()
    from .webapp import app
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)


if __name__ == "__main__":
    main()
