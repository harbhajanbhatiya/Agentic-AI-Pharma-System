from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main

from app.database import db
from app.services.admin_service import operational_analytics
from app.services.inventory_forecasting_service import forecast_inventory, holdout_scores
from app.services.language_service import normalize_multilingual_command
from app.services.prescription_ocr_service import parse_recognition


class AdvancedInteractionTests(TestCase):
    def test_mixed_language_preserves_name_and_quantity(self):
        cases = [
            ("Mujhe 2 paracetamol chahiye.", None, "I need 2 paracetamol"),
            ("Mala Dolo pahije.", None, "I need some Dolo"),
            ("Add karo 2 tablets.", "SELECT_QUANTITY", "2 tablets"),
            ("Add karo 2 tablets.", None, "please specify a catalogue medicine"),
            ("Mera order kaha hai?", None, "track my order"),
            ("मुझे २ Paracetamol चाहिए।", None, "I need 2 Paracetamol"),
            ("Mujhe 2 paracetamol nahi chahiye.", None, "cancel"),
            ("नको", "CONFIRM_PRODUCT", "no"),
        ]
        for text, stage, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(normalize_multilingual_command(text, stage), expected)

    def test_ocr_flags_low_confidence_and_preserves_unknown_fields(self):
        header = "level\tpage_num\tblock_num\tpar_num\tline_num\tconf\ttext"
        result = parse_recognition("\n".join([
            header, "5\t1\t1\t1\t1\t96\tPatient:", "5\t1\t1\t1\t1\t54\tExample",
            "5\t1\t1\t1\t2\t93\tUnlabelled", "5\t1\t1\t1\t2\t92\twords",
        ]))
        self.assertEqual(result["status"], "UNVERIFIED")
        first, second = result["lines"]
        self.assertEqual(first["label"], "patient")
        self.assertEqual(first["value"], "Example")
        self.assertTrue(first["uncertain"])
        self.assertIsNone(second["label"])
        self.assertFalse(second["uncertain"])

    def test_weighted_forecast_and_holdout(self):
        history = [1, 2, 3, 4, 6, 6]
        self.assertEqual(forecast_inventory(0, history[:4], method="moving_average")["average_daily_demand"], 2.5)
        self.assertEqual(forecast_inventory(0, history[:4], method="weighted_moving_average")["average_daily_demand"], 3.0)
        self.assertEqual(holdout_scores(history, 2), {"moving_average": 3.5, "weighted_moving_average": 3.0})
        self.assertIsNone(holdout_scores([], 2))

    def test_offline_checkout_requires_confirmation_and_has_separate_ledger(self):
        import sqlite3
        from scripts.demo_offline_checkout import demonstrate_checkout

        with TemporaryDirectory() as checkout:
            result = demonstrate_checkout(checkout, confirmed=False)
            self.assertEqual(result["status"], "AWAITING_CONFIRMATION")
            with closing(sqlite3.connect(Path(checkout) / "offline-demo.db")) as conn:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM demo_payments").fetchone()[0], 0)
        with TemporaryDirectory() as checkout:
            result = demonstrate_checkout(checkout, confirmed=True)
            self.assertTrue(result["payment_id"].startswith("simulated_demo_"))
            self.assertTrue(result["invoice_generated"])
            self.assertEqual(result["remaining_demo_stock"], 10)
            with closing(sqlite3.connect(Path(checkout) / "offline-demo.db")) as conn:
                self.assertIsNone(conn.execute("""
                    SELECT name FROM sqlite_schema WHERE name = 'payment_transactions'
                """).fetchone())

    def test_analytics_date_filters_apply_only_to_historical_metrics(self):
        from unittest.mock import patch
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(db, "DB_PATH", directory / "analytics.db"))
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            conn.execute("INSERT INTO medicines(product_id, product_name, category) VALUES (1, 'Test medicine', 'Sample')")
            conn.execute("INSERT INTO inventory(product_id, stock_quantity, inventory_source) VALUES (1, 4, 'SIMULATED')")
            conn.execute("INSERT INTO carts(cart_id, customer_id) VALUES (1, 'C')")
            conn.execute("""
                INSERT INTO orders(order_id, cart_id, customer_id, order_status, created_at)
                VALUES (1, 1, 'C', 'COMPLETED', '2020-01-01')
            """)
        values = operational_analytics("2020-01-01", "2020-01-01", "COMPLETED", "Sample", "LOW_STOCK", None, None)
        self.assertEqual(values["orders"], {"COMPLETED": 1})
        self.assertEqual(values["current_catalogue_inventory"], {"SIMULATED_LOW_STOCK": 1})
        later = operational_analytics("2020-02-01", None, None, "Sample", "LOW_STOCK", None, None)
        self.assertEqual(later["orders"], {})
        self.assertEqual(later["current_catalogue_inventory"], values["current_catalogue_inventory"])


if __name__ == "__main__":
    main()
