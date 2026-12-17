from functools import wraps
from app.services.agent_trace_service import enter_span, exit_span
from time import perf_counter
import logging

from app.services.agent_activity_service import (
    record_activity
)

from app.services.explainability_service import (
    DECISION_EXPLANATIONS
)
from inspect import signature


logger = logging.getLogger(__name__)


CONFIRMATION_STAGES = {
    "SELECT_QUANTITY",
    "SELECT_STRENGTH",
    "SELECT_PRODUCT",
    "CONFIRM_PRODUCT",
    "CONFIRM_VOICE_ORDER",
    "CONFIRM_VOICE_CART_EDIT",
    "CONFIRM_CLEAR_CART",
    "ASK_CHECKOUT"
}


def resolve_outcome(agent_name, result):

    if agent_name == "OrderManagementAgent":

        if result is None:
            return "SKIPPED", "NO_ACTION", {}

        if not isinstance(result, dict):
            return "REVIEW_REQUIRED", "UNKNOWN", {}

        decision = result.get("decision")

        if decision == "DISABLED":
            return "SKIPPED", "DISABLED", {}

        if decision == "REVIEW_REQUIRED":
            return "REVIEW_REQUIRED", "REVIEW_REQUIRED", {}

        if decision == "ALREADY_UPDATED":
            return "SKIPPED", "ALREADY_UPDATED", {}

        if (
            decision == "SUCCESS"
            and result.get("previous_status")
            and result.get("order_status")
            and result["previous_status"] != result["order_status"]
        ):
            return "SUCCESS", "ORDER_PROGRESSED", {}

        return "REVIEW_REQUIRED", "UNKNOWN", {}


    if agent_name == "InventoryAgent" and hasattr(result, "status"):
        result = {"decision": result.status}
    if not isinstance(result, dict):

        return "REVIEW_REQUIRED", "UNKNOWN", {}

    metadata = dict(result)

    decision = result.get("decision", "UNKNOWN")

    if agent_name == "ReorderAgent":

        recommendations = result.get(
            "recommendations", []
        )

        decision = (
            "RECOMMENDATIONS_AVAILABLE"
            if recommendations
            else "INSUFFICIENT_DATA"
        )

        metadata = {
            "recommendation_count": len(recommendations)
        }

    elif agent_name == "RefillAgent":

        metadata = {
            key: result[key]
            for key in (
                "products_analyzed",
                "prediction_count",
                "predictions_generated",
                "predictions_inserted_or_reactivated",
                "predictions_superseded"
            )
            if key in result
        }

    if agent_name == "SupervisorAgent":

        stage = result.get("stage")

        action = result.get("action")

        action_type = (
            action.get("type")
            if isinstance(action, dict)
            else None
        )

        if decision == "SERVICE_UNAVAILABLE":

            pass

        elif action_type == "UPLOAD_PRESCRIPTION":

            decision = "PRESCRIPTION_REQUIRED"

        elif stage == "CHECKOUT_ON_HOLD":

            decision = "HOLD"

        elif stage in CONFIRMATION_STAGES:

            decision = "CONFIRMATION_REQUIRED"

        elif stage == "CHECKOUT_VALIDATED":

            decision = "CHECKOUT_VALIDATED"

        elif stage == "PAYMENT_READY":

            decision = "PAYMENT_READY"

        elif stage == "ADDED_TO_CART":

            decision = "ADDED_TO_CART"

        else:

            decision = "RESPONSE_GENERATED"

        metadata = {}

    if (
        not isinstance(decision, str)
        or decision not in DECISION_EXPLANATIONS
    ):

        decision = "UNKNOWN"

    if decision in {
        "FAILED",
        "COMPLETED_WITH_ERRORS",
        "SERVICE_UNAVAILABLE"
    }:

        status = "FAILED"

    elif decision in {
        "DISABLED",
        "SKIPPED",
        "ALREADY_APPLIED",
        "NO_ACTION"
    }:

        status = "SKIPPED"

    elif decision in {
        "UNKNOWN",
        "HOLD",
        "REVIEW_REQUIRED",
        "LOW_CONFIDENCE",
        "PRESCRIPTION_REQUIRED",
        "AMBIGUOUS",
        "INSUFFICIENT_DATA",
        "INSUFFICIENT_STOCK",
        "NOT_FOUND",
        "CONFIRMATION_REQUIRED"
    }:

        status = "REVIEW_REQUIRED"

    else:

        status = "SUCCESS"

    return status, decision, metadata


def safe_record(**kwargs):

    try:

        record_activity(**kwargs)

    except Exception as error:

        logger.warning(
            "Monitoring unavailable: %s",
            type(error).__name__
        )


def monitor_agent(agent_name, action="RUN_CYCLE"):

    def decorator(function):

        @wraps(function)
        def wrapper(*args, **kwargs):

            started = perf_counter()

            if agent_name == "RefillAgent":

                bound = signature(function).bind(
                    *args, **kwargs
                )

                if bound.arguments.get("connection") is not None:

                    return function(*args, **kwargs)

            span, token = enter_span()
            execution_id = span[0]
            try:
                try:
                    result = function(*args, **kwargs)
                except Exception:
                    safe_record(
                        execution_id=execution_id, agent_name=agent_name, action=action,
                        status="FAILED", decision="FAILED",
                        duration_ms=int((perf_counter() - started) * 1000),
                    )
                    raise

                try:
                    status, decision, metadata = resolve_outcome(agent_name, result)
                    safe_record(
                        execution_id=execution_id, agent_name=agent_name, action=action,
                        status=status, decision=decision,
                        duration_ms=int((perf_counter() - started) * 1000),
                        metadata=metadata,
                    )
                except Exception as error:
                    logger.warning("Monitoring failed: %s", type(error).__name__)

                return result
            finally:
                exit_span(token)

        return wrapper

    return decorator