"""Process-local health signals for the application's background workers."""

from pathlib import Path
from threading import Lock, current_thread, enumerate as live_threads
from time import time

_lock = Lock()
_cycles = {}


def worker_cycle_started():
    with _lock:
        state = _cycles.setdefault(current_thread().name, {})
        state["last_heartbeat"] = time()


def worker_cycle_finished(error=None):
    with _lock:
        state = _cycles.setdefault(current_thread().name, {})
        if error is None:
            state["last_success"] = time()
            state["last_error"] = None
        else:
            state["last_error"] = type(error).__name__


def worker_health():
    active = {thread.name for thread in live_threads()}
    modules = (Path(__file__).resolve().parents[1] / "workers").glob("*_worker.py")
    workers = sorted("pharmagent-" + module.stem.replace("_", "-") for module in modules)
    with _lock:
        return [{
            "name": name, "running": name in active,
            "last_heartbeat": None, "last_success": None, "last_error": None,
            **_cycles.get(name, {}),
        } for name in workers]
