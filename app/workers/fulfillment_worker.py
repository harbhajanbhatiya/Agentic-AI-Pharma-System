from app.services.worker_health_service import worker_cycle_finished, worker_cycle_started
import logging
import sqlite3
import threading

from contextlib import closing
from app.database.db import DB_PATH
from app.services.order_fulfillment_service import fulfill_order
from app.agents.order_management_agent import (
    OrderManagementAgent
)

order_management_agent = OrderManagementAgent()

logger = logging.getLogger("uvicorn.error")

FULFILLMENT_INTERVAL = 10

_stop_event = threading.Event()
_worker_thread = None
_worker_lock = threading.Lock()


def get_pending_fulfillment_orders():

    with closing(sqlite3.connect(DB_PATH, timeout=15)) as conn:

        conn.row_factory = sqlite3.Row

        rows = conn.execute("""
            SELECT order_id, customer_id
            FROM orders
            WHERE order_status = 'READY_FOR_FULFILLMENT'
            ORDER BY order_id ASC
            LIMIT 50
        """).fetchall()

        return [dict(row) for row in rows]


def mark_fulfillment_review_required(order_id, customer_id):

    with closing(sqlite3.connect(DB_PATH, timeout=15)) as conn:

        with conn:

            conn.execute("""
                UPDATE orders
                SET order_status = 'FULFILLMENT_REVIEW_REQUIRED'
                WHERE order_id = ?
                  AND customer_id = ?
                  AND order_status = 'READY_FOR_FULFILLMENT'
            """, (order_id, customer_id))


def process_fulfillment_cycle():

    orders = get_pending_fulfillment_orders()

    for order in orders:

        if _stop_event.is_set():
            return

        order_id = order["order_id"]
        customer_id = order["customer_id"]

        try:

            result = fulfill_order(
                order_id=order_id,
                customer_id=customer_id
            )

            if result["decision"] in (
                "FULFILLED",
                "ALREADY_FULFILLED"
            ):

                try:

                    enrolled = order_management_agent.enroll_order(
                        order_id
                    )

                    if enrolled:

                        logger.info(
                            "Order %s enrolled in automatic order management.",
                            order_id
                        )

                except Exception:

                    logger.exception(
                        "Order %s automation enrollment failed.",
                        order_id
                    )

            logger.info(
                "Order %s fulfillment: %s",
                order_id,
                result["decision"]
            )

        except ValueError as error:

            logger.warning(
                "Order %s requires fulfillment review: %s",
                order_id,
                error
            )

            mark_fulfillment_review_required(
                order_id,
                customer_id
            )

        except Exception:

            logger.exception(
                "Unexpected fulfillment error for order %s",
                order_id
            )

            mark_fulfillment_review_required(
                order_id,
                customer_id
            )



def recover_automation_enrollment():

    if not order_management_agent.is_enabled():
        return

    orders = order_management_agent.get_unenrolled_orders()

    for order in orders:

        if _stop_event.is_set():
            return

        order_id = order["order_id"]

        try:

            enrolled = order_management_agent.enroll_order(
                order_id
            )

            if enrolled:

                logger.info(
                    "Recovered automation enrollment for order %s.",
                    order_id
                )

        except Exception:

            logger.exception(
                "Automation enrollment recovery failed for order %s.",
                order_id
            )


def fulfillment_worker_loop():

    logger.info("Automatic fulfillment worker started.")

    while not _stop_event.is_set():

        worker_cycle_started()
        try:
            process_fulfillment_cycle()
            recover_automation_enrollment()

        except Exception as error:
            worker_cycle_finished(error)
            logger.exception("Fulfillment worker cycle failed.")

        else:
            worker_cycle_finished()

        _stop_event.wait(FULFILLMENT_INTERVAL)

    logger.info("Automatic fulfillment worker stopped.")


def start_fulfillment_worker():

    global _worker_thread

    with _worker_lock:

        if (
            _worker_thread is not None
            and _worker_thread.is_alive()
        ):
            return

        _stop_event.clear()

        _worker_thread = threading.Thread(
            target=fulfillment_worker_loop,
            name="pharmagent-fulfillment-worker",
            daemon=True
        )

        _worker_thread.start()


def stop_fulfillment_worker():

    global _worker_thread

    with _worker_lock:

        _stop_event.set()

        if _worker_thread is not None:

            _worker_thread.join(timeout=15)

            if _worker_thread.is_alive():

                logger.warning(
                    "Fulfillment worker is still finishing."
                )

            else:
                _worker_thread = None