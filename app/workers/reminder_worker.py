from app.services.worker_health_service import worker_cycle_finished, worker_cycle_started
import os
import logging
import threading

from app.config import INVENTORY_MODE

from app.agents.reminder_agent import reminder_agent


logger = logging.getLogger("uvicorn.error")

REMINDER_INTERVAL = max(
    60,
    int(os.getenv("REMINDER_INTERVAL", "300"))
)

_stop_event = threading.Event()

_worker_thread = None

_worker_lock = threading.Lock()


def reminder_worker_loop():

    logger.info("Proactive Reminder Agent started.")

    while not _stop_event.is_set():

        worker_cycle_started()
        try:

            result = reminder_agent.run_cycle()

            logger.info(
                "Reminder Agent cycle: %s",
                result
            )

        except Exception as error:
            worker_cycle_finished(error)

            logger.error(
                "Reminder Agent cycle failed: %s",
                type(error).__name__
            )

        else:
            worker_cycle_finished()

        _stop_event.wait(REMINDER_INTERVAL)

    logger.info("Proactive Reminder Agent stopped.")


def start_reminder_worker():

    global _worker_thread

    if INVENTORY_MODE != "DEMO":
        return

    if os.getenv(
        "REMINDER_WORKER_ENABLED",
        "false"
    ).lower() != "true":
        return

    with _worker_lock:

        if (
            _worker_thread is not None
            and _worker_thread.is_alive()
        ):
            return

        _stop_event.clear()

        _worker_thread = threading.Thread(
            target=reminder_worker_loop,
            name="pharmagent-reminder-worker",
            daemon=True
        )

        _worker_thread.start()


def stop_reminder_worker():

    global _worker_thread

    with _worker_lock:

        _stop_event.set()

        if _worker_thread is not None:

            _worker_thread.join(timeout=15)

            if not _worker_thread.is_alive():
                _worker_thread = None