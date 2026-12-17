from app.services.worker_health_service import worker_cycle_finished, worker_cycle_started, worker_health
import logging
from threading import Event, Lock, Thread

from app.config import RECOVERY_INTERVAL
from app.services.managed_backup_service import run_scheduled_backup
from app.services.stock_alert_service import refresh_stock_alerts
from app.agents.autonomous_recovery_agent import autonomous_recovery_agent


_stop = Event()
_lock = Lock()
_thread = None
logger = logging.getLogger(__name__)


def _loop():
    while not _stop.is_set():
        worker_cycle_started()
        try:
            autonomous_recovery_agent.run_cycle()
            refresh_stock_alerts()
            run_scheduled_backup()
        except Exception as error:
            worker_cycle_finished(error)
            logger.warning("Recovery cycle failed (%s)", type(error).__name__)
        else:
            worker_cycle_finished()

        _stop.wait(RECOVERY_INTERVAL)


def start_recovery_worker():
    global _thread
    with _lock:
        if _thread and _thread.is_alive():
            return
        _stop.clear()
        _thread = Thread(target=_loop, name="pharmagent-recovery-worker", daemon=True)
        _thread.start()


def stop_recovery_worker():
    with _lock:
        _stop.set()
        if _thread:
            _thread.join(timeout=20)


def recovery_worker_health():
    return next(row for row in worker_health() if row["name"] == "pharmagent-recovery-worker")
