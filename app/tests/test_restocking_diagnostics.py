from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

from app.database import db
from app.database.migrate_inventory_intelligence import migrate
from app.services import restocking_service as restocking


class RestockingDiagnosticsTests(TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(db, "DB_PATH", Path(directory) / "inventory.db"))
        db.init_db()
        migrate()
        with closing(db.get_connection()) as conn, conn:
            conn.executemany("INSERT INTO medicines(product_id, product_name) VALUES (?, ?)", [
                (1, "DEMO Product One"), (2, "DEMO Product Two"), (3, "Real Product"),
            ])
            conn.executemany("INSERT INTO inventory(product_id, stock_quantity, inventory_source) VALUES (?, ?, ?)", [
                (1, 3, "SIMULATED"), (2, 3, "SIMULATED"), (3, 3, "REAL"),
            ])
            conn.execute("""
                INSERT INTO inventory_forecasts (
                    product_id, current_stock, inventory_source, forecast_status,
                    confidence, demand_days, average_daily_demand, reorder_point, suggested_restock_quantity, requires_review, data_source, updated_at
                ) VALUES (2, 3, 'SIMULATED', 'RESTOCK_REQUIRED', 'HIGH', 15, 2, 14, 50, 0,
                          'VERIFIED_COMPLETED_ORDERS', datetime('now', '-30 minutes'))
            """)
            conn.execute("INSERT INTO customers(customer_id, full_name, email, phone, role) VALUES ('A', 'Admin', 'a@example.org', '', 'ADMIN')")

    def test_diagnostics_show_ineligibility_by_product_and_page(self):
        first = restocking.restocking_diagnostics(limit=2)
        self.assertEqual([row["reason"] for row in first["items"]], ["NO_FORECAST", "STALE_FORECAST"])
        second = restocking.restocking_diagnostics(after=first["next_after"], limit=2)
        self.assertEqual([row["reason"] for row in second["items"]], ["NON_SIMULATED_PRODUCT"])
        self.assertIsNone(second["next_after"])

    def test_operator_pause_is_persistent_and_cannot_override_demo_configuration(self):
        with patch.multiple(restocking, INVENTORY_MODE="DEMO", INVENTORY_WORKER_ENABLED=True, AUTO_RESTOCK_ENABLED=True):
            self.assertEqual(restocking.set_automatic_restocking("A", False), {"enabled": False})
            self.assertFalse(restocking.restocking_diagnostics()["automatic_enabled"])
            with self.assertRaises(PermissionError):
                restocking.set_automatic_restocking("CUSTOMER", True)
            self.assertEqual(restocking.set_automatic_restocking("A", True), {"enabled": True})
        with patch.multiple(restocking, INVENTORY_MODE="PRODUCTION", AUTO_RESTOCK_ENABLED=False):
            with self.assertRaises(ValueError):
                restocking.set_automatic_restocking("A", True)


if __name__ == "__main__":
    main()
