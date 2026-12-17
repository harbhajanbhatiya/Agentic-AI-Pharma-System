from app.services.worker_health_service import worker_cycle_finished, worker_cycle_started
import logging
import threading

from app.config import (
    INVENTORY_MODE,
    INVENTORY_WORKER_ENABLED,
    INVENTORY_WORKER_INTERVAL
)

from app.agents.inventory_intelligence_agent import (
    inventory_intelligence_agent
)

from app.agents.autonomous_restocking_agent import (
    autonomous_restocking_agent
)


logger = logging.getLogger("uvicorn.error")

_stop_event = threading.Event()

_worker_lock = threading.Lock()

_worker_thread = None


def run_inventory_cycle():

    result = inventory_intelligence_agent.run_cycle()

    automatic_result = (
        autonomous_restocking_agent.run_cycle()
    )

    result["automatic_restocking"] = automatic_result

    if automatic_result.get("proposals_applied", 0) > 0:

        refreshed = (
            inventory_intelligence_agent.run_cycle()
        )

        result["post_restock_refresh"] = refreshed

    return result


def inventory_worker_loop():

    logger.info("Inventory Intelligence Worker started.")

    while not _stop_event.is_set():

        worker_cycle_started()
        try:

            result = run_inventory_cycle()

            logger.info(
                "Inventory Intelligence cycle: %s",
                result
            )

        except Exception as error:
            worker_cycle_finished(error)

            logger.error(
                "Inventory Intelligence cycle failed: %s",
                type(error).__name__
            )

        else:
            worker_cycle_finished()

        _stop_event.wait(INVENTORY_WORKER_INTERVAL)

    logger.info("Inventory Intelligence Worker stopped.")


def start_inventory_worker():

    global _worker_thread

    if (
        INVENTORY_MODE != "DEMO"
        or not INVENTORY_WORKER_ENABLED
    ):
        return

    with _worker_lock:

        if (
            _worker_thread is not None
            and _worker_thread.is_alive()
        ):
            return

        _stop_event.clear()

        _worker_thread = threading.Thread(
            target=inventory_worker_loop,
            name="pharmagent-inventory-worker",
            daemon=True
        )

        _worker_thread.start()


def stop_inventory_worker():

    global _worker_thread

    with _worker_lock:

        _stop_event.set()

        if _worker_thread is not None:

            _worker_thread.join(timeout=15)

            if not _worker_thread.is_alive():

                _worker_thread = None