from app.services.inventory_batch_service import is_batch_managed
from contextlib import closing


from app.config import (
    INVENTORY_MODE,
    INVENTORY_WORKER_ENABLED,
    AUTO_RESTOCK_ENABLED
)

from app.database.migrate_inventory_automation import (
    SYSTEM_INVENTORY_AGENT_ID
)


from app.database.db import get_connection

from app.agents.inventory_forecasting_agent import (
    inventory_forecasting_agent
)


MAX_RESTOCK_QUANTITY = 100
MAX_AUTOMATIC_RESTOCKS_PER_DAY = 10
MAX_AUTOMATIC_UNITS_PER_DAY = 500


def automatic_restocking_enabled(conn):
    if not (INVENTORY_MODE == "DEMO" and INVENTORY_WORKER_ENABLED and AUTO_RESTOCK_ENABLED):
        return False
    if not conn.execute("SELECT 1 FROM sqlite_schema WHERE name = 'restocking_control'").fetchone():
        return True  # Compatibility with legacy stores before startup applies the additive schema.
    control = conn.execute("SELECT enabled FROM restocking_control WHERE singleton = 1").fetchone()
    return control is None or bool(control[0])


def set_automatic_restocking(admin_id, enabled):
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        require_admin_account(conn, admin_id)
        if enabled and not (INVENTORY_MODE == "DEMO" and INVENTORY_WORKER_ENABLED and AUTO_RESTOCK_ENABLED):
            raise ValueError("Enable DEMO inventory automation in configuration first.")
        conn.execute("""
            INSERT INTO restocking_control(singleton, enabled, changed_by)
            VALUES (1, ?, ?)
            ON CONFLICT(singleton) DO UPDATE SET enabled = excluded.enabled,
                changed_by = excluded.changed_by, changed_at = CURRENT_TIMESTAMP
        """, (int(enabled), admin_id))
        return {"enabled": automatic_restocking_enabled(conn)}


def restocking_diagnostics(after=0, limit=100):
    with closing(get_connection()) as conn:
        enabled = automatic_restocking_enabled(conn)
        items = conn.execute("""
            WITH daily AS (
                SELECT COUNT(*) AS executions, COALESCE(SUM(proposed_quantity), 0) AS units
                FROM restock_proposals WHERE status = 'APPLIED' AND resolved_by = ?
                  AND resolved_at >= datetime('now', '-1 day')
            )
            SELECT m.product_id, m.product_name, i.stock_quantity, i.inventory_source,
                   f.confidence, f.reorder_point, f.updated_at AS forecast_at,
                   CASE
                     WHEN i.inventory_source IS NULL OR i.stock_quantity IS NULL THEN 'INVENTORY_UNKNOWN'
                     WHEN i.inventory_source <> 'SIMULATED' OR m.product_name NOT LIKE 'DEMO %'
                       THEN 'NON_SIMULATED_PRODUCT'
                     WHEN EXISTS (SELECT 1 FROM inventory_batches b WHERE b.product_id = m.product_id)
                       THEN 'BATCH_RECEIPT_REQUIRED'
                     WHEN f.product_id IS NULL THEN 'NO_FORECAST'
                     WHEN f.updated_at < datetime('now', '-15 minutes') THEN 'STALE_FORECAST'
                     WHEN f.current_stock <> i.stock_quantity THEN 'STOCK_CHANGED'
                     WHEN f.forecast_status = 'INSUFFICIENT_DATA' THEN 'NO_DEMAND_HISTORY'
                     WHEN COALESCE(f.average_daily_demand, 0) <= 0 THEN 'ZERO_DEMAND'
                     WHEN f.demand_days < 5 THEN 'INSUFFICIENT_HISTORY'
                     WHEN f.requires_review = 1 OR f.confidence NOT IN ('HIGH', 'MEDIUM')
                       THEN 'LOW_FORECAST_CONFIDENCE'
                     WHEN f.forecast_status NOT IN ('RESTOCK_REQUIRED', 'OUT_OF_STOCK')
                       THEN 'STOCK_ABOVE_REORDER_POINT'
                     WHEN f.data_source <> 'VERIFIED_COMPLETED_ORDERS' THEN 'UNVERIFIED_HISTORY'
                     WHEN f.confidence <> 'HIGH' THEN 'APPROVAL_REQUIRED'
                     WHEN NOT ? THEN 'AUTO_RESTOCK_DISABLED'
                     WHEN EXISTS (SELECT 1 FROM restock_proposals p WHERE p.product_id = m.product_id
                         AND p.status = 'APPLIED' AND p.resolved_at >= datetime('now', '-1 day'))
                       THEN 'COOLDOWN_ACTIVE'
                     WHEN daily.executions >= ? OR daily.units + MIN(f.suggested_restock_quantity, ?) > ?
                       THEN 'DAILY_LIMIT_REACHED'
                     ELSE 'ELIGIBLE'
                   END AS reason
            FROM medicines m
            LEFT JOIN inventory i USING(product_id)
            LEFT JOIN inventory_forecasts f USING(product_id)
            CROSS JOIN daily
            WHERE m.is_active = 1 AND m.product_id > ?
            ORDER BY m.product_id LIMIT ?
        """, (SYSTEM_INVENTORY_AGENT_ID, enabled, MAX_AUTOMATIC_RESTOCKS_PER_DAY,
              MAX_RESTOCK_QUANTITY, MAX_AUTOMATIC_UNITS_PER_DAY, after, limit + 1)).fetchall()
        return {
            "automatic_enabled": enabled,
            "items": [dict(row) for row in items[:limit]],
            "next_after": items[limit - 1]["product_id"] if len(items) > limit else None,
        }


def require_admin_account(conn, admin_id):

    admin = conn.execute("""
        SELECT customer_id
        FROM customers
        WHERE customer_id = ?
          AND role = 'ADMIN'
    """, (admin_id,)).fetchone()

    if admin is None:
        raise PermissionError(
            "Administrator authorization required."
        )


def get_restock_proposals(status="PENDING"):

    if status not in {
        "ALL",
        "PENDING",
        "APPLIED",
        "REJECTED",
        "CANCELLED"
    }:
        raise ValueError("Invalid proposal status.")

    query = """
        SELECT
            p.*,
            m.product_name,
            i.stock_quantity AS current_stock

        FROM restock_proposals p

        JOIN medicines m
            ON m.product_id = p.product_id

        LEFT JOIN inventory i
            ON i.product_id = p.product_id

        WHERE 1 = 1
    """

    params = []

    if status != "ALL":

        query += " AND p.status = ?"
        params.append(status)

    query += """
        ORDER BY p.proposal_id DESC
        LIMIT 200
    """

    with closing(get_connection()) as conn:

        rows = conn.execute(
            query, params
        ).fetchall()

        return [dict(row) for row in rows]


def apply_restock_proposal(
    proposal_id,
    admin_id,
    *,
    automated=False
):

    if INVENTORY_MODE != "DEMO":
        raise ValueError(
            "Simulated restocking requires DEMO mode."
        )

    if (
    type(proposal_id) is not int
    or not 1 <= proposal_id <= 9223372036854775807
):
        raise ValueError("Invalid proposal ID.")

    with closing(get_connection()) as conn:

        with conn:

            conn.execute("BEGIN IMMEDIATE")

            if automated:

                if (
                    not automatic_restocking_enabled(conn)
                    or admin_id != SYSTEM_INVENTORY_AGENT_ID
                ):
                    raise PermissionError(
                        "Automatic restocking is disabled."
                    )

                account = conn.execute("""
                    SELECT role, password_hash
                    FROM customers
                    WHERE customer_id = ?
                """, (admin_id,)).fetchone()

                if (
                    account is None
                    or account["role"] != "SYSTEM"
                    or account["password_hash"] is not None
                ):
                    raise PermissionError(
                        "Invalid inventory system-agent identity."
                    )

            else:

                require_admin_account(conn, admin_id)

            proposal = conn.execute("""
                SELECT *
                FROM restock_proposals
                WHERE proposal_id = ?
            """, (proposal_id,)).fetchone()

            if proposal is None:
                raise ValueError("Proposal not found.")

            if proposal["status"] == "APPLIED":

                return {
                    "proposal_id": proposal_id,
                    "decision": "ALREADY_APPLIED",
                    "inventory_modified": False
                }

            if proposal["status"] != "PENDING":
                raise ValueError(
                    "Proposal is no longer pending."
                )

            if proposal["inventory_source"] != "SIMULATED":
                raise ValueError(
                    "Only simulated inventory is supported."
                )

            product_id = proposal["product_id"]
            if is_batch_managed(conn, product_id):
                raise ValueError("Receive batch-managed stock through the batch register.")

            item = conn.execute("""
                SELECT
                    m.product_name,
                    i.stock_quantity,
                    i.inventory_source

                FROM medicines m

                JOIN inventory i
                    ON i.product_id = m.product_id

                WHERE m.product_id = ?
                  AND m.is_active = 1

            """, (product_id,)).fetchone()

            if item is None:
                raise ValueError(
                    "Active inventory item not found."
                )

            if item["inventory_source"] != "SIMULATED":
                raise ValueError(
                    "Real inventory cannot be modified."
                )

            previous_quantity = item["stock_quantity"]

            if (
                type(previous_quantity) is not int
                or previous_quantity < 0
            ):
                raise ValueError("Invalid current stock.")

            if previous_quantity != proposal["stock_at_creation"]:
                raise ValueError(
                    "Stock has changed. Run forecasting again."
                )

            if automated:
                current = conn.execute("""
                    SELECT 1 FROM inventory_forecasts
                    WHERE product_id = ? AND current_stock = ?
                      AND updated_at >= datetime('now', '-15 minutes')
                """, (product_id, previous_quantity)).fetchone()
                if not current:
                    raise ValueError("Forecast is stale or inventory has changed.")

            # Recalculate using current database information.

            forecasts = (
                inventory_forecasting_agent.analyze_inventory(
                    conn
                )
            )

            forecast = next(
                (
                    row for row in forecasts
                    if row["product_id"] == product_id
                ),
                None
            )

            if forecast is None:
                raise ValueError("Forecast unavailable.")

            if (
                forecast["confidence"] not in {
                    "MEDIUM", "HIGH"
                }
                or forecast["requires_review"]
                or forecast.get("demand_days", 0) < 5
                or (forecast.get("average_daily_demand") or 0) <= 0
                or forecast.get("data_source") != "VERIFIED_COMPLETED_ORDERS"
                or forecast["status"] not in {
                    "OUT_OF_STOCK",
                    "RESTOCK_REQUIRED"
                }
            ):
                raise ValueError(
                    "Current forecast does not permit restocking."
                )

            quantity = proposal["proposed_quantity"]

            expected_quantity = min(
                forecast["suggested_restock_quantity"],
                MAX_RESTOCK_QUANTITY
            )

            if (
                quantity != expected_quantity
                or not 1 <= quantity <= MAX_RESTOCK_QUANTITY
            ):
                raise ValueError(
                    "Restock quantity changed. Refresh forecasts."
                )

            new_quantity = previous_quantity + quantity

            if automated:

                if not item["product_name"].startswith("DEMO "):

                    raise ValueError(
                        "Automatic replenishment is restricted "
                        "to demonstration products."
                    )

                if forecast["confidence"] != "HIGH":

                    raise ValueError(
                        "Automatic replenishment requires HIGH confidence."
                    )

                recent = conn.execute("""
                    SELECT COUNT(*)
                    FROM restock_proposals
                    WHERE product_id = ?
                    AND status = 'APPLIED'
                    AND resolved_at >= datetime('now', '-1 day')
                """, (product_id,)).fetchone()[0]

                if recent:

                    raise ValueError(
                        "Product replenishment cooldown is active."
                    )

                usage = conn.execute("""
                    SELECT
                        COUNT(*) AS total_restocks,
                        COALESCE(SUM(proposed_quantity), 0) AS total_units

                    FROM restock_proposals

                    WHERE status = 'APPLIED'
                    AND resolved_by = ?
                    AND resolved_at >= datetime('now', '-1 day')

                """, (SYSTEM_INVENTORY_AGENT_ID,)).fetchone()

                if (
                    usage["total_restocks"]
                    >= MAX_AUTOMATIC_RESTOCKS_PER_DAY
                ):

                    raise ValueError(
                        "Daily automatic restocking limit reached."
                    )

                if (
                    usage["total_units"] + quantity
                    > MAX_AUTOMATIC_UNITS_PER_DAY
                ):

                    raise ValueError(
                        "Daily automatic replenishment unit limit reached."
                    )

            if new_quantity > 2147483647:
                raise ValueError("Stock limit exceeded.")

            cursor = conn.execute("""
                UPDATE inventory

                SET
                    stock_quantity = ?,
                    updated_at = CURRENT_TIMESTAMP

                WHERE product_id = ?
                  AND stock_quantity = ?
                  AND inventory_source = 'SIMULATED'

            """, (
                new_quantity,
                product_id,
                previous_quantity
            ))

            if cursor.rowcount != 1:
                raise ValueError(
                    "Inventory changed during restocking."
                )

            execution_type = (
                "AUTOMATIC" if automated else "ADMIN_APPROVED"
            )

            reason = (
                f"Restocking Agent proposal #{proposal_id}. "
                f"Execution: {execution_type}. "
                f"Simulated replenishment of {quantity} units. "
                f"Confidence: {forecast['confidence']}."
            )

            adjustment = conn.execute("""
                INSERT INTO inventory_adjustments (
                    product_id,
                    admin_id,
                    adjustment_type,
                    previous_quantity,
                    new_quantity,
                    quantity_change,
                    inventory_source,
                    reason
                )

                VALUES (
                    ?, ?, 'RESTOCK', ?, ?, ?,
                    'SIMULATED', ?
                )

            """, (
                product_id,
                admin_id,
                previous_quantity,
                new_quantity,
                quantity,
                reason
            ))

            cursor = conn.execute("""
                UPDATE restock_proposals

                SET
                    status = 'APPLIED',
                    resolved_at = CURRENT_TIMESTAMP,
                    resolved_by = ?

                WHERE proposal_id = ?
                  AND status = 'PENDING'

            """, (admin_id, proposal_id))

            if cursor.rowcount != 1:
                raise ValueError("Proposal status changed.")

            # Remove outdated forecast after stock changes.

            conn.execute("""
                DELETE FROM inventory_forecasts
                WHERE product_id = ?
            """, (product_id,))

            return {
                "proposal_id": proposal_id,
                "product_id": product_id,
                "product_name": item["product_name"],
                "adjustment_id": adjustment.lastrowid,
                "previous_quantity": previous_quantity,
                "quantity_added": quantity,
                "new_quantity": new_quantity,
                "inventory_source": "SIMULATED",
                "inventory_modified": True,
                "decision": "APPLIED"
            }


def reject_restock_proposal(proposal_id, admin_id):

    if (
    type(proposal_id) is not int
    or not 1 <= proposal_id <= 9223372036854775807
):
        raise ValueError("Invalid proposal ID.")

    with closing(get_connection()) as conn:

        with conn:

            conn.execute("BEGIN IMMEDIATE")

            require_admin_account(conn, admin_id)

            cursor = conn.execute("""
                UPDATE restock_proposals

                SET
                    status = 'REJECTED',
                    resolved_at = CURRENT_TIMESTAMP,
                    resolved_by = ?

                WHERE proposal_id = ?
                  AND status = 'PENDING'

            """, (admin_id, proposal_id))

            if cursor.rowcount != 1:
                raise ValueError(
                    "Pending proposal not found."
                )

            return {
                "proposal_id": proposal_id,
                "decision": "REJECTED",
                "inventory_modified": False
            }