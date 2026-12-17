import json
import logging
import uuid

from app.services.agent_trace_service import add_trace_span

from contextlib import closing

from app.database.db import get_connection

from app.services.explainability_service import (
    explain_decision,
    DECISION_EXPLANATIONS
)


logger = logging.getLogger(__name__)


ALLOWED_AGENTS = {

    "SupervisorAgent",
    "IntentAgent",
    "OrderAgent",
    "InventoryAgent",
    "PrescriptionAgent",
    "PaymentAgent",
    "RefillAgent",
    "ReminderAgent",
    "ReorderAgent",
    "InventoryForecastingAgent",
    "RestockingAgent",
    "AutonomousRestockingAgent",
    "InventoryIntelligenceAgent",
    "OrderManagementAgent",
    "FulfillmentAgent",
    "InvoiceAgent",
    "NotificationAgent",
    "CustomerIntelligenceAgent"
}


ALLOWED_ACTIONS = {

    "PROCESS_MESSAGE",
    "CLASSIFY_INTENT",
    "EXTRACT_ORDER",
    "CHECK_INVENTORY",
    "VALIDATE_PRESCRIPTION",
    "VALIDATE_CHECKOUT",
    "UPDATE_CART",
    "INITIATE_PAYMENT",
    "PREDICT_REFILL",
    "GENERATE_RECOMMENDATIONS",
    "RUN_CYCLE",
    "FORECAST_INVENTORY",
    "GENERATE_PROPOSALS",
    "APPLY_RESTOCK",
    "REJECT_RESTOCK",
    "PROCESS_ORDERS"
}


ALLOWED_STATUSES = {

    "SUCCESS",
    "FAILED",
    "SKIPPED",
    "REVIEW_REQUIRED"
}


ALLOWED_METADATA = {

    "products_analyzed",
    "forecasts_created",
    "review_required",
    "recommendation_count",
    "predictions_superseded",
    "insufficient_data",
    "restock_required",
    "proposals_created",
    "proposals_applied",
    "proposals_skipped",
    "units_replenished",
    "customers_processed",
    "predictions_created",
    "reminders_created",
    "reminders_activated",
    "orders_processed",
    "success_count",
    "failure_count",
    "skipped_count",
    "error_count",
    "prediction_count",
    "customers_analyzed",
    "predictions_generated",
    "predictions_inserted_or_reactivated",
    "reminders_scheduled",
    "errors",
    "duplicates_prevented",
    "applied",
    "skipped",
    "units_added",
    "inventory_modified"
}


def sanitize_metadata(metadata):

    if not isinstance(metadata, dict):

        return {}

    safe = {}

    for key in ALLOWED_METADATA:

        value = metadata.get(key)

        if type(value) is bool:

            safe[key] = value

        elif (
            type(value) is int
            and 0 <= value <= 2147483647
        ):

            safe[key] = value

    return safe


def record_activity(
    agent_name,
    action,
    status,
    decision,
    duration_ms=0,
    metadata=None,
    execution_id=None
):

    try:

        if agent_name not in ALLOWED_AGENTS:

            raise ValueError("Unsupported agent.")

        if action not in ALLOWED_ACTIONS:

            raise ValueError("Unsupported action.")

        if status not in ALLOWED_STATUSES:

            raise ValueError("Unsupported status.")

        if (
            not isinstance(decision, str)
            or decision not in DECISION_EXPLANATIONS
        ):

            decision = "UNKNOWN"

        if (
            type(duration_ms) is not int
            or duration_ms < 0
        ):

            raise ValueError("Invalid execution duration.")

        duration_ms = min(
            duration_ms,
            2147483647
        )

        if execution_id is None:

            execution_id = str(uuid.uuid4())

        else:

            execution_id = str(
                uuid.UUID(execution_id)
            )

        explanation = explain_decision(decision)

        safe_metadata = sanitize_metadata(metadata)

        with closing(get_connection()) as conn:

            conn.execute("PRAGMA busy_timeout = 250")

            with conn:

                cursor = conn.execute("""
                    INSERT INTO agent_activity (
                        execution_id,
                        agent_name,
                        action,
                        status,
                        decision,
                        explanation,
                        metadata_json,
                        duration_ms
                    )

                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)

                    ON CONFLICT(execution_id) DO NOTHING

                """, (
                    execution_id,
                    agent_name,
                    action,
                    status,
                    decision,
                    explanation,
                    json.dumps(safe_metadata),
                    duration_ms
                ))

                inserted = cursor.rowcount == 1
                if inserted:
                    add_trace_span(conn, execution_id)

        return inserted

    except Exception as error:

        logger.warning(
            "Agent activity recording failed: %s",
            type(error).__name__
        )

        return False


def get_agent_activity(
    agent_name="ALL",
    status="ALL",
    limit=50,
    offset=0
):

    if (
        agent_name != "ALL"
        and agent_name not in ALLOWED_AGENTS
    ):

        raise ValueError("Invalid agent filter.")

    if (
        status != "ALL"
        and status not in ALLOWED_STATUSES
    ):

        raise ValueError("Invalid status filter.")

    if type(limit) is not int or not 1 <= limit <= 100:

        raise ValueError("Invalid page size.")

    if (
        type(offset) is not int
        or not 0 <= offset <= 1000000
    ):

        raise ValueError("Invalid offset.")

    conditions = []

    params = []

    if agent_name != "ALL":

        conditions.append("agent_name = ?")
        params.append(agent_name)

    if status != "ALL":

        conditions.append("status = ?")
        params.append(status)

    where = (
        "WHERE " + " AND ".join(conditions)
        if conditions else ""
    )

    with closing(get_connection()) as conn:

        conn.execute("BEGIN")

        total = conn.execute(
            f"""
                SELECT COUNT(*)
                FROM agent_activity
                {where}
            """,
            params
        ).fetchone()[0]

        rows = conn.execute(
            f"""
                SELECT *
                FROM agent_activity
                {where}

                ORDER BY activity_id DESC

                LIMIT ? OFFSET ?
            """,
            [*params, limit, offset]
        ).fetchall()

        activities = []

        for row in rows:

            item = dict(row)

            item["metadata"] = sanitize_metadata(
                json.loads(
                    item.pop("metadata_json")
                )
            )

            activities.append(item)

    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "activities": activities
    }


def get_agent_statistics():

    with closing(get_connection()) as conn:

        conn.execute("BEGIN")

        summary = conn.execute("""
            SELECT
                COUNT(*) AS total_executions,

                COALESCE(SUM(
                    CASE WHEN status = 'SUCCESS'
                    THEN 1 ELSE 0 END
                ), 0) AS successful,

                COALESCE(SUM(
                    CASE WHEN status = 'FAILED'
                    THEN 1 ELSE 0 END
                ), 0) AS failed,

                COALESCE(SUM(
                    CASE WHEN status = 'SKIPPED'
                    THEN 1 ELSE 0 END
                ), 0) AS skipped,

                COALESCE(SUM(
                    CASE WHEN status = 'REVIEW_REQUIRED'
                    THEN 1 ELSE 0 END
                ), 0) AS review_required,

                COALESCE(
                    ROUND(AVG(duration_ms), 2),
                    0
                ) AS average_duration_ms,

                COUNT(DISTINCT agent_name)
                    AS active_agents

            FROM agent_activity
        """).fetchone()

        agents = conn.execute("""
            SELECT
                agent_name,

                COUNT(*) AS executions,

                SUM(
                    CASE WHEN status = 'SUCCESS'
                    THEN 1 ELSE 0 END
                ) AS successful,

                SUM(
                    CASE WHEN status = 'FAILED'
                    THEN 1 ELSE 0 END
                ) AS failed,

                ROUND(AVG(duration_ms), 2)
                    AS average_duration_ms,

                MAX(created_at) AS last_execution

            FROM agent_activity

            GROUP BY agent_name

            ORDER BY executions DESC, agent_name
        """).fetchall()

    return {
        "summary": dict(summary),
        "agents": [dict(row) for row in agents]
    }