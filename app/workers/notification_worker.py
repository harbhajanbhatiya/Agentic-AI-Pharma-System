from app.services.worker_health_service import worker_cycle_finished, worker_cycle_started
import os
import logging
import threading

from app.agents.notification_agent import NotificationAgent


logger = logging.getLogger("uvicorn.error")

agent = NotificationAgent()

NOTIFICATION_INTERVAL = max(
    10,
    int(os.getenv("NOTIFICATION_INTERVAL", "15"))
)

_stop_event = threading.Event()

_worker_thread = None

_worker_lock = threading.Lock()


def notification_worker_loop():

    logger.info("Notification Agent started.")

    if not agent.is_enabled():

        logger.info(
            "Notification email delivery is disabled."
        )

    while not _stop_event.is_set():

        worker_cycle_started()
        try:

            if agent.is_enabled():

                results = agent.process_pending_notifications()

                for result in results:

                    logger.info(
                        "Notification Agent: ID %s -> %s",
                        result.get("notification_id"),
                        result.get("decision")
                    )

        except Exception as error:
            worker_cycle_finished(error)

            logger.error(
                "Notification Agent cycle failed: %s",
                type(error).__name__
            )

        else:
            worker_cycle_finished()

        _stop_event.wait(NOTIFICATION_INTERVAL)

    logger.info("Notification Agent stopped.")


def start_notification_worker():

    global _worker_thread

    with _worker_lock:

        if (
            _worker_thread is not None
            and _worker_thread.is_alive()
        ):

            return

        _stop_event.clear()

        _worker_thread = threading.Thread(
            target=notification_worker_loop,
            name="pharmagent-notification-worker",
            daemon=True
        )

        _worker_thread.start()


def stop_notification_worker():

    global _worker_thread

    with _worker_lock:

        _stop_event.set()

        if _worker_thread is not None:

            _worker_thread.join(timeout=15)

            if not _worker_thread.is_alive():

                _worker_thread = None