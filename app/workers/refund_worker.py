from app.services.worker_health_service import worker_cycle_finished, worker_cycle_started
import logging
import threading

from app.services.refund_service import (
    get_pending_refunds,
    execute_refund,
    reconcile_refund,
    recover_interrupted_refunds,
    get_refunds_requiring_reconciliation
)


logger = logging.getLogger("uvicorn.error")

REFUND_INTERVAL = 30

_stop_event = threading.Event()
_worker_thread = None
_worker_lock = threading.Lock()


def process_refund_cycle():

    recovery = recover_interrupted_refunds()

    if recovery["recovered_count"] > 0:
        logger.warning(
            "Recovered interrupted refunds: %s",
            recovery["recovered_count"]
        )

    # Execute newly queued refunds.
    for refund in get_pending_refunds():

        if _stop_event.is_set():
            return

        refund_id = refund["refund_id"]

        try:
            result = execute_refund(refund_id)

            logger.info(
                "Refund %s execution status: %s",
                refund_id,
                result["refund_status"]
            )

        except Exception:
            logger.exception(
                "Refund %s execution failed. "
                "Automatic retry is prohibited.",
                refund_id
            )

    # Reconcile existing provider refunds.
    for refund in get_refunds_requiring_reconciliation():

        if _stop_event.is_set():
            return

        refund_id = refund["refund_id"]

        if refund["refund_status"] != "INITIATED":
            continue

        if not refund["razorpay_refund_id"]:
            logger.warning(
                "Refund %s requires manual reconciliation.",
                refund_id
            )
            continue

        try:
            result = reconcile_refund(refund_id)

            logger.info(
                "Refund %s reconciliation status: %s",
                refund_id,
                result["refund_status"]
            )

        except Exception:
            logger.exception(
                "Refund %s reconciliation failed.",
                refund_id
            )


def refund_worker_loop():

    logger.info("Automatic refund worker started.")

    while not _stop_event.is_set():

        worker_cycle_started()
        try:
            process_refund_cycle()

        except Exception as error:
            worker_cycle_finished(error)
            logger.exception("Refund worker cycle failed.")

        else:
            worker_cycle_finished()

        _stop_event.wait(REFUND_INTERVAL)

    logger.info("Automatic refund worker stopped.")


def start_refund_worker():

    global _worker_thread

    with _worker_lock:

        if (
            _worker_thread is not None
            and _worker_thread.is_alive()
        ):
            return

        _stop_event.clear()

        _worker_thread = threading.Thread(
            target=refund_worker_loop,
            name="pharmagent-refund-worker",
            daemon=True
        )

        _worker_thread.start()


def stop_refund_worker():

    global _worker_thread

    with _worker_lock:

        _stop_event.set()

        if _worker_thread is not None:

            _worker_thread.join(timeout=15)

            if _worker_thread.is_alive():
                logger.warning(
                    "Refund worker is still finishing "
                    "an active operation."
                )
            else:
                _worker_thread = None