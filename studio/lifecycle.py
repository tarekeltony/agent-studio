"""Process lifecycle for the service: OS containment, parent watchdog, race-free port, graceful shutdown.

- Job Object (Windows): the service puts itself in a job with KILL_ON_JOB_CLOSE. Every agent process it starts
  (ask_peer.py and the CLI trees below it) inherits the job. If the service ends for ANY reason, including a forced
  kill, Windows closes the job handle and terminates every process still in the job. No orphan agents.
- Parent watchdog: when STUDIO_PARENT_PID is set (the desktop shell), the service opens a SYNCHRONIZE handle to that
  exact process at startup. A handle refers to one process instance, so PID reuse cannot fool it. When the shell
  ends, the service cancels its sessions and exits.
- Port: bind 127.0.0.1:0 ourselves and hand the open socket to uvicorn, so there is no gap between choosing a free
  port and using it.
"""
import ctypes
import json
import os
import socket
import sys
import threading
import time
from ctypes import wintypes as wt

STATE = {"job": "not attempted", "watchdog": "off"}
_keep = []          # handles that must stay open for the life of the process

if sys.platform == "win32":
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class _IO(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in ("r", "w", "o", "rb", "wb", "ob")]

    class _BASIC(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wt.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wt.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wt.DWORD), ("SchedulingClass", wt.DWORD)]

    class _EXT(ctypes.Structure):
        _fields_ = [("Basic", _BASIC), ("Io", _IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k32.CreateJobObjectW.restype = wt.HANDLE
    k32.OpenProcess.restype = wt.HANDLE
    k32.GetCurrentProcess.restype = wt.HANDLE
    k32.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
    k32.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
    k32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
    k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]


def contain_in_job():
    """Put this process (and therefore every child it starts) in a kill-on-close Job Object. Never fatal: a failure is
    reported in /api/health and the service still runs (taskkill /T remains the fallback for cancels)."""
    try:
        return _contain()
    except Exception as ex:
        STATE["job"] = f"failed: {type(ex).__name__}: {ex}"
        return False


def _contain():
    if sys.platform != "win32":
        STATE["job"] = "not Windows"
        return False
    h = k32.CreateJobObjectW(None, None)
    if not h:
        STATE["job"] = f"CreateJobObject failed ({ctypes.get_last_error()})"
        return False
    info = _EXT()
    info.Basic.LimitFlags = 0x2000          # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (no breakaway allowed)
    if not k32.SetInformationJobObject(h, 9, ctypes.byref(info), ctypes.sizeof(info)):
        STATE["job"] = f"SetInformationJobObject failed ({ctypes.get_last_error()})"
        return False
    if not k32.AssignProcessToJobObject(h, k32.GetCurrentProcess()):
        STATE["job"] = f"AssignProcessToJobObject failed ({ctypes.get_last_error()})"
        return False
    _keep.append(h)                          # never closed: closing it would end the service itself
    STATE["job"] = "active (kill-on-close)"
    return True


def watch_parent(on_gone):
    """Call on_gone() once the desktop shell process ends. Uses a process handle, not a PID poll."""
    pid = os.environ.get("STUDIO_PARENT_PID")
    if not pid or sys.platform != "win32":
        return
    h = k32.OpenProcess(0x00100000, False, int(pid))   # SYNCHRONIZE
    if not h:
        STATE["watchdog"] = f"parent {pid} not found at startup"
        on_gone()
        return
    _keep.append(h)
    STATE["watchdog"] = f"watching shell process {pid}"

    def wait():
        k32.WaitForSingleObject(h, 0xFFFFFFFF)
        STATE["watchdog"] = "shell process ended"
        on_gone()
    threading.Thread(target=wait, daemon=True, name="parent-watchdog").start()


def bind_loopback(port):
    """Bind 127.0.0.1:<port> (0 = the OS picks a free port) and return the listening socket."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", int(port)))
    s.listen(128)
    return s


def write_ready(path, port):
    """Atomically tell the desktop shell where the service listens (written only after the socket is bound)."""
    if not path:
        return
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"port": port, "pid": os.getpid(), "ts": time.time()}, f)
    os.replace(tmp, path)
