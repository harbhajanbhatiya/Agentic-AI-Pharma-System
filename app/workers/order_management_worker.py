from app.services.worker_health_service import worker_cycle_finished, worker_cycle_started
import logging
import threading

from app.agents.order_management_agent import (
    OrderManagementAgent
)


logger = logging.getLogger("uvicorn.error")

agent = OrderManagementAgent()

_stop_event = threading.Event()

_worker_thread = None

_worker_lock = threading.Lock()

WORKER_INTERVAL = 5


def process_order_management_cycle():

    for order in agent.get_pending_orders():

        if _stop_event.is_set():
            return

        try:

            result = agent.process_order(order)

            if result:

                logger.info(
                    "Order Management Agent: order %s -> %s (%s)",
                    order["order_id"],
                    result.get("order_status", "UNCHANGED"),
                    result.get("decision", "UNKNOWN")
                )

        except (ValueError, PermissionError) as error:

            logger.warning(
                "Order %s requires review: %s",
                order["order_id"],
                error
            )

            agent.mark_review_required(
                order["order_id"],
                error
            )

        except Exception:

            logger.exception(
                "Order automation failed for order %s",
                order["order_id"]
            )


def order_management_worker_loop():

    logger.info("Order Management Agent started.")

    while not _stop_event.is_set():

        worker_cycle_started()
        try:

            process_order_management_cycle()

        except Exception as error:
            worker_cycle_finished(error)

            logger.exception(
                "Order Management Agent cycle failed."
            )

        else:
            worker_cycle_finished()

        _stop_event.wait(WORKER_INTERVAL)

    logger.info("Order Management Agent stopped.")


def start_order_management_worker():

    global _worker_thread

    if not agent.is_enabled():

        logger.info(
            "Automatic order management is disabled."
        )

        return

    with _worker_lock:

        if (
            _worker_thread is not None
            and _worker_thread.is_alive()
        ):
            return

        _stop_event.clear()

        _worker_thread = threading.Thread(
            target=order_management_worker_loop,
            name="pharmagent-order-management-worker",
            daemon=True
        )

        _worker_thread.start()


def stop_order_management_worker():

    global _worker_thread

    with _worker_lock:

        _stop_event.set()

        if _worker_thread is not None:

            _worker_thread.join(timeout=15)

            if not _worker_thread.is_alive():

                _worker_thread = None