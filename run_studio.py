"""Start Agent Studio on http://127.0.0.1:<port> (loopback only).

  python run_studio.py [--port 8765 | --port 0] [--no-browser] [--ready-file PATH]

--port 0 lets Windows pick a free port; the socket is bound before anything else uses it (no race). --ready-file
receives {"port", "pid"} once the service listens (used by the desktop shell). Interrupted sessions from a previous
run are marked 'interrupted' and never re-dispatched automatically.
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
ap.add_argument("--ready-file")
args = ap.parse_args()
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from studio import lifecycle  # noqa: E402

lifecycle.contain_in_job()                 # before any agent process can start
sock = lifecycle.bind_loopback(args.port)  # before the app module reads the port
port = sock.getsockname()[1]
os.environ["STUDIO_PORT"] = str(port)

import uvicorn  # noqa: E402
from studio import config, server  # noqa: E402

config.PORT = port
server.mgr.recover()
uv = uvicorn.Server(uvicorn.Config(server.app, log_level="warning", access_log=False))
server.on_shutdown_request = lambda: setattr(uv, "should_exit", True)
lifecycle.watch_parent(lambda: server.shutdown_all("desktop shell ended"))
url = f"http://{config.HOST}:{port}/"
print(f"Agent Studio: {url}  (loopback only; adapter: {server.adapter.name}; job: {lifecycle.STATE['job']})", flush=True)
lifecycle.write_ready(args.ready_file, port)


def start_phone_link():
    """10-Nov-2026 (Tarek): the phone app. tools/studio_link.py runs beside the app (same job object, so it ends with
    it) once the link is paired, and only for the real data folder (never for tests or temp copies)."""
    from pathlib import Path
    real = Path(os.environ.get("LOCALAPPDATA", "")) / "AgentStudio" / "data"
    secret = real.parent / "secrets" / "phone_link.dpapi"
    if os.environ.get("STUDIO_LINK", "1") == "0" or not secret.is_file():
        return
    try:
        if Path(config.DATA).resolve() != real.resolve():
            return
        import subprocess
        log = open(Path(config.DATA) / "phone_link.log", "a", encoding="utf-8")
        subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "tools", "studio_link.py"),
                          "--url", url.rstrip("/")], stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as ex:   # the phone link must never stop the app from starting
        print("phone link not started:", ex, flush=True)


start_phone_link()
if not args.no_browser:
    threading.Timer(1.5, lambda: webbrowser.open(url)).start()
uv.run(sockets=[sock])
