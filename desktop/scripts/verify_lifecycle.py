"""Lifecycle verification for the Agent Studio desktop shell (test-only; never touches %LOCALAPPDATA%\\AgentStudio).

  python scripts/verify_lifecycle.py "dist/win-unpacked/Agent Studio.exe"            # packaged app
  python scripts/verify_lifecycle.py node_modules/electron/dist/electron.exe .        # dev shell

Runs with STUDIO_TEST_FIXTURES=1 (fake agents, no costs), STUDIO_DATA / STUDIO_MIGRATE_FROM / STUDIO_LOG_DIR in a
scratch folder under %TEMP%. Only processes started by this script are ever touched: the Electron main process it
launched and that process's own service (matched by `ready-<electron pid>-` in the python command line).
Checks: b) splash then main window + /api/health 200, c) second launch focuses + exits, d) normal close cleans up,
e) forced kill of the shell -> service exits by itself (watchdog), f) relaunch after the forced kill works, g) closing with a busy fixture session shows the dialog: 'Keep working' keeps
everything running, 'Stop agents and quit' cancels and exits. g uses uia_click.ps1 (UI Automation) to press the buttons.
"""
import ctypes
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from ctypes import wintypes as wt
from pathlib import Path

import psutil

sys.stdout.reconfigure(encoding="utf-8")
U = ctypes.WinDLL("user32", use_last_error=True)
ctypes.windll.shcore.SetProcessDpiAwareness(2)        # window rects and screenshots in physical pixels
WNDENUM = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
U.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
U.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
U.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
U.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
U.IsWindowVisible.argtypes = [wt.HWND]
U.GetForegroundWindow.restype = wt.HWND
U.GetDpiForWindow.argtypes = [wt.HWND]
U.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
U.IsIconic.argtypes = [wt.HWND]
U.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]

EXE = str(Path(sys.argv[1]).resolve())
ARGS = sys.argv[2:]
RUN_DIR = Path(tempfile.gettempdir()) / "AgentStudio"
SCRATCH = Path(tempfile.gettempdir()) / f"agentstudio-verify-{int(time.time())}"
OUT = Path(os.environ.get("VERIFY_OUT", SCRATCH))
ENV = {**os.environ, "STUDIO_DATA": str(SCRATCH / "data"), "STUDIO_MIGRATE_FROM": str(SCRATCH / "empty-src"),
       "STUDIO_LOG_DIR": str(SCRATCH / "logs"), "STUDIO_TEST_FIXTURES": "1"}
(SCRATCH / "empty-src").mkdir(parents=True, exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)
T0 = time.time()
results = {}


def say(*a):
    print(f"[{time.time() - T0:7.2f}s]", *a, flush=True)


def windows(pid):
    out = []

    def cb(h, _):
        p = wt.DWORD()
        U.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and U.IsWindowVisible(h):
            buf = ctypes.create_unicode_buffer(256)
            U.GetWindowTextW(h, buf, 256)
            r = wt.RECT()
            U.GetWindowRect(h, ctypes.byref(r))
            k = 96 / (U.GetDpiForWindow(h) or 96)          # report logical (DIP) sizes
            out.append({"hwnd": h, "title": buf.value, "w": round((r.right - r.left) * k), "h": round((r.bottom - r.top) * k),
                        "rect": (r.left, r.top, r.right, r.bottom)})
        return True
    U.EnumWindows(WNDENUM(cb), 0)
    return out


def shell_mains():
    """Electron main processes running EXE (renderers/GPU carry --type=)."""
    res = []
    for p in psutil.process_iter(["pid", "exe", "cmdline"]):
        try:
            if p.info["exe"] and os.path.normcase(p.info["exe"]) == os.path.normcase(EXE) and \
                    not any(a.startswith("--type=") for a in (p.info["cmdline"] or [])):
                res.append(p)
        except psutil.Error:
            pass
    return res


def services_of(shell_pid):
    res = []
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if p.pid != os.getpid() and "python" in (p.info["name"] or "").lower() and \
                    any(f"ready-{shell_pid}-" in a for a in (p.info["cmdline"] or [])):
                res.append(p)
        except psutil.Error:
            pass
    return res


def tree(p):
    try:
        return [p] + p.children(recursive=True)
    except psutil.Error:
        return [p]


def wait_gone(procs, limit):
    t = time.time()
    gone, alive = psutil.wait_procs(procs, timeout=limit)
    return time.time() - t, alive


def ready_info(shell_pid):
    for f in sorted(RUN_DIR.glob(f"ready-{shell_pid}-*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            return json.loads(f.read_text(encoding="utf-8")), f
        except Exception:
            pass
    return None, None


def http(url, token=None, method="GET", body=None):
    req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode())
    if token:
        req.add_header("X-Studio-Token", token)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status, r.read().decode("utf-8")


def launch(label):
    """Start the shell; wait for splash then main window; return (Popen, main hwnd, service proc, port, token)."""
    t = time.time()
    pr = subprocess.Popen([EXE, *ARGS], env=ENV, cwd=str(Path(EXE).parent) if not ARGS else os.getcwd())
    say(f"{label}: launched shell pid {pr.pid}")
    splash_at = main_at = None
    main = None
    while time.time() - t < 60:
        ws = windows(pr.pid)
        if not splash_at and any(w["w"] < 600 and w["title"] == "Agent Studio" for w in ws):
            splash_at = time.time() - t
            say(f"{label}: splash visible ({[(w['w'], w['h']) for w in ws]}) at +{splash_at:.2f}s")
        big = [w for w in ws if w["w"] >= 900 and w["title"] == "Agent Studio"]
        if big:
            main, main_at = big[0], time.time() - t
            break
        if pr.poll() is not None:
            raise SystemExit(f"{label}: shell exited early with {pr.returncode}")
        time.sleep(0.05)
    if not main:
        raise SystemExit(f"{label}: main window did not appear within 60 s")
    say(f"{label}: main window '{main['title']}' {main['w']}x{main['h']} visible at +{main_at:.2f}s "
        f"(splash before main: {splash_at is not None and splash_at < main_at})")
    svcs = services_of(pr.pid)
    info, rf = ready_info(pr.pid)
    port = info["port"]
    st, html = http(f"http://127.0.0.1:{port}/")
    token = re.search(r'name="studio-token" content="([^"]+)"', html).group(1)
    fixture = re.search(r'name="studio-fixture" content="([^"]+)"', html).group(1)
    hs, hb = http(f"http://127.0.0.1:{port}/api/health", token)
    h = json.loads(hb)
    say(f"{label}: service pid(s) {[p.pid for p in svcs]} ready-file pid {info['pid']} port {port}; GET / {st} "
        f"(fixture meta {fixture}); /api/health {hs} fixture={h.get('fixture')} lifecycle={h.get('lifecycle')} data={h.get('data')}")
    try:
        from PIL import ImageGrab
        time.sleep(2.0)
        shot = OUT / f"{label}-main-window.png"
        ImageGrab.grab(bbox=main["rect"], all_screens=True).save(shot)
        say(f"{label}: screenshot {shot}")
    except Exception as ex:
        say(f"{label}: screenshot failed: {ex}")
    return pr, main, svcs[0], port, token, {"splash_s": splash_at, "main_s": main_at, "health": hs}


def dialogs(pid):
    out = []

    def cb(h, _):
        p = wt.DWORD()
        U.GetWindowThreadProcessId(h, ctypes.byref(p))
        c = ctypes.create_unicode_buffer(64)
        U.GetClassNameW(h, c, 64)
        if p.value == pid and U.IsWindowVisible(h) and c.value == "#32770":
            out.append(h)
        return True
    U.EnumWindows(WNDENUM(cb), 0)
    return out


def choose(pid, button, limit):
    t = time.time()
    while time.time() - t < limit:
        for h in dialogs(pid):
            r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                                str(Path(__file__).with_name("uia_click.ps1")), "-Hwnd", str(h), "-Button", button],
                               capture_output=True, text=True)
            if r.returncode == 0:
                say(f"g: dialog after {time.time() - t:.2f}s: {' | '.join(r.stdout.strip().splitlines())}")
                return True
        time.sleep(0.3)
    raise SystemExit(f"g: dialog button '{button}' not found in {limit}s")


def uia(hwnd, button):
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                           str(Path(__file__).with_name("uia_click.ps1")), "-Hwnd", str(hwnd), "-Button", button],
                          capture_output=True, text=True)


def service_crash(pr, main_w, svc):
    """h) the service dies while the window is open: error page, no automatic restart, 'Restart service' works."""
    old_port = ready_info(pr.pid)[0]["port"]
    out = subprocess.run(["taskkill", "/F", "/PID", str(svc.pid)], capture_output=True, text=True)
    say(f"h: killed our service pid {svc.pid}: {out.stdout.strip()}")
    t = time.time()
    found = False
    while time.time() - t < 15 and not found:
        found = "button" in uia(main_w["hwnd"], "__list_only__").stdout and "Restart service" in uia(main_w["hwnd"], "__list_only__").stdout
        time.sleep(0.5)
    say(f"h: error page with 'Restart service' shown: {found} ({time.time() - t:.2f}s)")
    try:
        from PIL import ImageGrab
        ImageGrab.grab(bbox=main_w["rect"], all_screens=True).save(OUT / "h-service-stopped-page.png")
    except Exception:
        pass
    time.sleep(5)
    auto = services_of(pr.pid)
    say(f"h: service processes 5 s later without user action: {[p.pid for p in auto]} (expected none: no auto-restart)")
    t = time.time()
    r = uia(main_w["hwnd"], "Restart service")
    say(f"h: {r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr.strip()[:200]}")
    new = []
    while time.time() - t < 45:
        new = services_of(pr.pid)
        info, _ = ready_info(pr.pid)
        if new and info and info["port"] != old_port and "New session" in uia(main_w["hwnd"], "__list_only__").stdout:
            break
        time.sleep(0.5)
    info, _ = ready_info(pr.pid)
    say(f"h: after Restart: service {[p.pid for p in new]} port {info and info['port']} (old {old_port}); UI reloaded "
        f"after {time.time() - t:.2f}s")
    results["h"] = {"error_page": found, "auto_restarted": bool(auto), "restarted_pid": new[0].pid if new else None,
                    "new_port": info and info["port"], "old_port": old_port}


def busy_dialog(pr, main_w, svc, port, token):
    """g) close with a busy (fixture) session: dialog appears; 'Keep working' keeps everything running."""
    st, body = http(f"http://127.0.0.1:{port}/api/sessions", token, "POST",
                    {"request": "[fixture:timeout] lifecycle test", "mode": "direct", "coordinator": "claude", "confirmed": True})
    say(f"g: created fixture session: {st} {body}")
    live = {}
    for _ in range(50):
        live = json.loads(http(f"http://127.0.0.1:{port}/api/live", token)[1])
        if live["count"]:
            break
        time.sleep(0.2)
    say(f"g: /api/live {live}")
    U.PostMessageW(main_w["hwnd"], 0x0010, 0, 0)
    choose(pr.pid, "Keep working", 15)
    time.sleep(1.5)
    still = psutil.pid_exists(pr.pid) and svc.is_running() and bool(U.IsWindowVisible(main_w["hwnd"]))
    live2 = json.loads(http(f"http://127.0.0.1:{port}/api/live", token)[1])
    say(f"g: after 'Keep working': shell+service+window alive {still}; /api/live count {live2['count']}")
    results["g"] = {"busy_count": live.get("count"), "keep_working_ok": still and live2["count"] > 0}


def main():
    say(f"exe {EXE}; scratch {SCRATCH}")
    # b) launch
    pr, main_w, svc, port, token, b = launch("b")
    results["b"] = b

    # c) second launch (window minimized first: the second launch must restore and focus it)
    U.ShowWindow(main_w["hwnd"], 6)                  # SW_MINIMIZE
    time.sleep(0.5)
    was_min = bool(U.IsIconic(main_w["hwnd"]))
    t = time.time()
    p2 = subprocess.Popen([EXE, *ARGS], env=ENV, cwd=str(Path(EXE).parent) if not ARGS else os.getcwd())
    code = p2.wait(timeout=30)
    dt = time.time() - t
    time.sleep(1.0)
    mains = shell_mains()
    svcs = [s for m in mains for s in services_of(m.pid)]
    fg = U.GetForegroundWindow()
    fgp = wt.DWORD()
    U.GetWindowThreadProcessId(fg, ctypes.byref(fgp))
    say(f"c: second instance pid {p2.pid} exited code {code} after {dt:.2f}s; shell mains now {[m.pid for m in mains]}; "
        f"service pythons {[s.pid for s in svcs]}; foreground window pid {fgp.value} (shell {pr.pid})")
    restored = not U.IsIconic(main_w["hwnd"]) and bool(U.IsWindowVisible(main_w["hwnd"]))
    say(f"c: main window minimized before second launch: {was_min}; restored after: {restored}")
    results["c"] = {"minimized_before": was_min, "restored_after": restored, "second_exit": code, "mains": len(mains), "services": len(svcs), "foreground_is_shell": fgp.value == pr.pid}

    # d) normal close (WM_CLOSE on the main window), nothing busy
    st, live = http(f"http://127.0.0.1:{port}/api/live", token)
    watch = tree(svc)
    say(f"d: /api/live {st} {live}; service tree before close: {[(p.pid, p.name()) for p in watch]}")
    t = time.time()
    U.PostMessageW(main_w["hwnd"], 0x0010, 0, 0)
    took, alive = wait_gone(watch, 25)
    shell_took, shell_alive = wait_gone([psutil.Process(pr.pid)] if psutil.pid_exists(pr.pid) else [], 25)
    say(f"d: service tree gone after {took:.2f}s (still alive: {[p.pid for p in alive]}); shell exited "
        f"{time.time() - t:.2f}s after WM_CLOSE (alive: {[p.pid for p in shell_alive]}); exit code {pr.wait(5)}")
    results["d"] = {"service_gone_s": round(took, 2), "left": [p.pid for p in alive], "shell_left": [p.pid for p in shell_alive]}

    # e) forced kill of the shell (no /T)
    pr, main_w, svc, port, token, e0 = launch("e")
    watch = tree(svc)
    t = time.time()
    out = subprocess.run(["taskkill", "/F", "/PID", str(pr.pid)], capture_output=True, text=True)
    say(f"e: taskkill /F /PID {pr.pid}: rc {out.returncode} {out.stdout.strip()} {out.stderr.strip()}")
    took, alive = wait_gone(watch, 30)
    say(f"e: service tree {[p.pid for p in watch]} gone after {took:.2f}s (still alive: {[p.pid for p in alive]})")
    results["e"] = {"service_gone_s": round(took, 2), "left": [p.pid for p in alive]}
    leftovers = [m.pid for m in shell_mains()]
    say(f"e: shell mains after kill: {leftovers}")

    # f) relaunch after the forced kill, then clean close
    pr, main_w, svc, port, token, f0 = launch("f")
    results["f"] = f0
    service_crash(pr, main_w, svc)
    svc = services_of(pr.pid)[0]
    info, _ = ready_info(pr.pid)
    port = info["port"]
    token = re.search(r'name="studio-token" content="([^"]+)"', http(f"http://127.0.0.1:{port}/")[1]).group(1)
    busy_dialog(pr, main_w, svc, port, token)
    watch = tree(svc)
    t = time.time()
    U.PostMessageW(main_w["hwnd"], 0x0010, 0, 0)
    choose(pr.pid, "Stop agents and quit", 15)
    took, alive = wait_gone(watch, 25)
    pr.wait(25)
    say(f"g: 'Stop agents and quit' -> service tree {[p.pid for p in watch]} gone {took:.2f}s after the choice "
        f"({time.time() - t:.2f}s after WM_CLOSE); alive {[p.pid for p in alive]}")
    results["g"]["stop_and_quit_s"] = round(took, 2)
    results["g"]["left"] = [p.pid for p in alive]
    say(f"f: cleanup close: service gone after {took:.2f}s (alive {[p.pid for p in alive]}); shell exit {pr.returncode}")
    results["f"]["cleanup_s"] = round(took, 2)
    print(json.dumps(results, indent=1))
    print("log:", *(SCRATCH / "logs").glob("*.log"))


if __name__ == "__main__":
    main()
