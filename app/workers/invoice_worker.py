from app.services.worker_health_service import worker_cycle_finished, worker_cycle_started
import logging
import threading

from app.agents.invoice_agent import InvoiceAgent


logger = logging.getLogger("uvicorn.error")

agent = InvoiceAgent()

INVOICE_INTERVAL = 15

_stop_event = threading.Event()

_worker_thread = None

_worker_lock = threading.Lock()


def process_invoice_cycle():

    agent.discover_orders()

    for order_id in agent.get_pending_jobs():

        if _stop_event.is_set():
            return

        try:

            result = agent.process_order(order_id)

            logger.info(
                "Invoice Agent: order %s -> %s (%s)",
                order_id,
                result["invoice_number"],
                result["decision"]
            )

        except ValueError as error:

            agent.record_failure(
                order_id,
                error,
                permanent=True
            )

            logger.warning(
                "Invoice for order %s requires review.",
                order_id
            )

        except Exception as error:

            agent.record_failure(
                order_id,
                error
            )

            logger.error(
                "Invoice generation failed for order %s: %s",
                order_id,
                type(error).__name__
            )


def invoice_worker_loop():

    logger.info("Invoice Agent started.")

    while not _stop_event.is_set():

        worker_cycle_started()
        try:

            process_invoice_cycle()

        except Exception as error:
            worker_cycle_finished(error)

            logger.error(
                "Invoice Agent cycle failed: %s",
                type(error).__name__
            )

        else:
            worker_cycle_finished()

        _stop_event.wait(INVOICE_INTERVAL)

    logger.info("Invoice Agent stopped.")


def start_invoice_worker():

    global _worker_thread

    with _worker_lock:

        if (
            _worker_thread is not None
            and _worker_thread.is_alive()
        ):
            return

        _stop_event.clear()

        _worker_thread = threading.Thread(
            target=invoice_worker_loop,
            name="pharmagent-invoice-worker",
            daemon=True
        )

        _worker_thread.start()


def stop_invoice_worker():

    global _worker_thread

    with _worker_lock:

        _stop_event.set()

        if _worker_thread is not None:

            _worker_thread.join(timeout=15)

            if not _worker_thread.is_alive():

                _worker_thread = None