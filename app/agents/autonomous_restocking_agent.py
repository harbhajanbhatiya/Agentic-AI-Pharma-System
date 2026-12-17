from contextlib import closing

from app.config import (
    INVENTORY_MODE,
    INVENTORY_WORKER_ENABLED,
    AUTO_RESTOCK_ENABLED
)

from app.services.agent_monitor import monitor_agent

from app.database.db import get_connection

from app.database.migrate_inventory_automation import (
    SYSTEM_INVENTORY_AGENT_ID
)

from app.services.restocking_service import (
    apply_restock_proposal, automatic_restocking_enabled
)


class AutonomousRestockingAgent:

    def is_enabled(self):

        return (
            INVENTORY_MODE == "DEMO"
            and INVENTORY_WORKER_ENABLED
            and AUTO_RESTOCK_ENABLED
        )

    @monitor_agent(
        "AutonomousRestockingAgent",
        "APPLY_RESTOCK"
    )
    def run_cycle(self):

        if not self.is_enabled():

            return {
                "agent": "AutonomousRestockingAgent",
                "decision": "DISABLED",
                "proposals_applied": 0,
                "units_replenished": 0
            }

        with closing(get_connection()) as conn:
            if not automatic_restocking_enabled(conn):
                return {
                    "agent": "AutonomousRestockingAgent", "decision": "DISABLED",
                    "proposals_applied": 0, "units_replenished": 0,
                }

            proposals = conn.execute("""
                SELECT p.proposal_id

                FROM restock_proposals p

                JOIN medicines m
                    ON m.product_id = p.product_id

                JOIN inventory_forecasts f
                    ON f.product_id = p.product_id

                WHERE p.status = 'PENDING'

                  AND p.inventory_source = 'SIMULATED'

                  AND p.confidence = 'HIGH'

                  AND f.confidence = 'HIGH'

                  AND f.requires_review = 0

                  AND m.is_active = 1

                  AND m.product_name LIKE 'DEMO %'

                  AND NOT EXISTS (
                      SELECT 1
                      FROM restock_proposals previous
                      WHERE previous.product_id = p.product_id
                        AND previous.status = 'APPLIED'
                        AND previous.resolved_at >=
                            datetime('now', '-1 day')
                  )

                ORDER BY
                    f.current_stock ASC,
                    p.proposal_id ASC

                LIMIT 10

            """).fetchall()

        applied = 0
        units = 0
        skipped = 0
        errors = []

        for proposal in proposals:

            proposal_id = proposal["proposal_id"]

            try:

                result = apply_restock_proposal(
                    proposal_id,
                    SYSTEM_INVENTORY_AGENT_ID,
                    automated=True
                )

                if result["decision"] == "APPLIED":

                    applied += 1
                    units += result["quantity_added"]

                else:

                    skipped += 1

            except ValueError:

                skipped += 1

            except Exception as error:

                errors.append({
                    "proposal_id": proposal_id,
                    "error_type": type(error).__name__
                })

        return {
            "agent": "AutonomousRestockingAgent",
            "decision": (
                "COMPLETED_WITH_ERRORS"
                if errors else "COMPLETED"
            ),
            "proposals_applied": applied,
            "units_replenished": units,
            "proposals_skipped": skipped,
            "inventory_modified": applied > 0,
            "errors": errors
        }


autonomous_restocking_agent = (
    AutonomousRestockingAgent()
)