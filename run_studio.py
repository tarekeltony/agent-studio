"""Start Agent Studio on http://127.0.0.1:8765 (loopback only).

  python run_studio.py [--port 8765] [--no-browser]

Interrupted sessions from a previous run are marked 'interrupted' (never re-dispatched automatically).
"""
import argparse
import os
import sys
import threading
import webbrowser

sys.stdout.reconfigure(encoding="utf-8")
ap = argparse.ArgumentParser()
ap.add_argument("--port", type=int, default=int(os.environ.get("STUDIO_PORT", "8765")))
ap.add_argument("--no-browser", action="store_true")
args = ap.parse_args()
os.environ["STUDIO_PORT"] = str(args.port)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import uvicorn  # noqa: E402
from studio import config, server  # noqa: E402

server.mgr.recover()
url = f"http://{config.HOST}:{config.PORT}/"
print(f"Agent Studio: {url}  (loopback only; adapter: {server.adapter.name})", flush=True)
if not args.no_browser:
    threading.Timer(1.5, lambda: webbrowser.open(url)).start()
uvicorn.run(server.app, host=config.HOST, port=config.PORT, log_level="warning", access_log=False)
