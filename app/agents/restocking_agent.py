from app.services.inventory_batch_service import batches_available
from contextlib import closing

from app.config import INVENTORY_MODE
from app.database.db import get_connection
from app.services.agent_monitor import monitor_agent

MAX_RESTOCK_QUANTITY = 100


class RestockingAgent:

    @monitor_agent(
        "RestockingAgent",
        "GENERATE_PROPOSALS"
    )
    def run_cycle(self):

        if INVENTORY_MODE != "DEMO":

            return {
                "decision": "DISABLED",
                "reason": "Automatic restocking requires DEMO mode."
            }

        created = 0
        skipped = 0

        with closing(get_connection()) as conn:

            with conn:

                conn.execute("BEGIN IMMEDIATE")
                exclude_batches = (
                    "AND NOT EXISTS (SELECT 1 FROM inventory_batches b WHERE b.product_id = f.product_id)"
                    if batches_available(conn) else ""
                )

                conn.execute(f"""
                    UPDATE restock_proposals

                    SET
                        status = 'CANCELLED',
                        resolved_at = CURRENT_TIMESTAMP,
                        resolved_by = 'RESTOCKING_AGENT'

                    WHERE status = 'PENDING'

                      AND NOT EXISTS (

                          SELECT 1

                          FROM inventory_forecasts f

                          JOIN inventory i
                            ON i.product_id = f.product_id

                          JOIN medicines m
                            ON m.product_id = f.product_id

                          WHERE f.product_id =
                              restock_proposals.product_id

                            AND m.is_active = 1

                            AND i.inventory_source = 'SIMULATED'

                            AND f.inventory_source = 'SIMULATED'

                            AND i.stock_quantity =
                                restock_proposals.stock_at_creation

                            AND f.current_stock = i.stock_quantity

                            AND f.confidence IN ('MEDIUM', 'HIGH')

                            AND f.demand_days >= 5
                            AND f.average_daily_demand > 0
                            AND f.data_source = 'VERIFIED_COMPLETED_ORDERS'

                            AND f.requires_review = 0

                            AND f.forecast_status IN (
                                'OUT_OF_STOCK',
                                'RESTOCK_REQUIRED'
                            )

                            AND f.suggested_restock_quantity > 0

                            AND restock_proposals.proposed_quantity =
                                MIN(f.suggested_restock_quantity, 100)

                            AND f.updated_at >=
                                datetime('now', '-15 minutes')
                      )
                """)

                candidates = conn.execute(f"""
                    SELECT f.*

                    FROM inventory_forecasts f

                    JOIN inventory i
                        ON i.product_id = f.product_id

                    JOIN medicines m
                        ON m.product_id = f.product_id

                    WHERE m.is_active = 1
                      {exclude_batches}

                      AND f.inventory_source = 'SIMULATED'

                      AND i.inventory_source = 'SIMULATED'

                      AND i.stock_quantity = f.current_stock

                      AND f.confidence IN ('MEDIUM', 'HIGH')
                      AND f.demand_days >= 5
                      AND f.average_daily_demand > 0
                      AND f.data_source = 'VERIFIED_COMPLETED_ORDERS'

                      AND f.requires_review = 0

                      AND f.forecast_status IN (
                          'OUT_OF_STOCK',
                          'RESTOCK_REQUIRED'
                      )

                      AND f.suggested_restock_quantity > 0

                      AND f.updated_at >=
                          datetime('now', '-15 minutes')

                      AND NOT EXISTS (
                          SELECT 1
                          FROM restock_proposals p
                          WHERE p.product_id = f.product_id
                            AND p.status = 'REJECTED'
                            AND p.resolved_at >=
                                datetime('now', '-1 day')
                      )

                """).fetchall()

                for item in candidates:

                    quantity = min(
                        item["suggested_restock_quantity"],
                        MAX_RESTOCK_QUANTITY
                    )

                    reason = (
                        f"Stock {item['current_stock']} is at or "
                        f"below reorder point "
                        f"{item['reorder_point']}. "
                        f"Forecast confidence: {item['confidence']}. "
                        f"Simulated replenishment only."
                    )

                    cursor = conn.execute("""
                        INSERT INTO restock_proposals (

                            product_id,
                            stock_at_creation,
                            proposed_quantity,
                            inventory_source,
                            confidence,
                            reason

                        )

                        VALUES (?, ?, ?, ?, ?, ?)

                        ON CONFLICT(product_id)
                        WHERE status = 'PENDING'
                        DO NOTHING

                    """, (

                        item["product_id"],
                        item["current_stock"],
                        quantity,
                        item["inventory_source"],
                        item["confidence"],
                        reason
                    ))

                    if cursor.rowcount == 1:
                        created += 1
                    else:
                        skipped += 1

        return {

            "agent": "RestockingAgent",

            "decision": "COMPLETED",

            "proposals_created": created,

            "duplicates_prevented": skipped,

            "inventory_modified": False
        }


restocking_agent = RestockingAgent()