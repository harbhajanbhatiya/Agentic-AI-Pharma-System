from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.assign_demo_prescriptions import assign_demo_prescription_status, SIMULATED_SOURCE


class DemoPolicyTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "demo.db"
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.executescript("""
                CREATE TABLE medicines (product_id INTEGER PRIMARY KEY, product_name TEXT, price_source TEXT);
                CREATE TABLE inventory (product_id INTEGER PRIMARY KEY, inventory_source TEXT);
                CREATE TABLE prescription_policies (
                    product_id INTEGER PRIMARY KEY, prescription_required TEXT,
                    verification_source TEXT, last_verified TEXT
                );
            """)
            conn.executemany("INSERT INTO medicines VALUES (?, ?, ?)", [
                (index, "DEMO product" if index <= 12 else "Unverified medicine",
                 "DEMO" if index <= 12 else "UNVERIFIED") for index in range(1, 15)
            ])
            conn.executemany("INSERT INTO inventory VALUES (?, 'SIMULATED')", [(i,) for i in range(1, 15)])
            conn.executemany("INSERT INTO prescription_policies VALUES (?, ?, 'UNVERIFIED DEMO DATA', NULL)", [
                (i, {11: "TRUE", 12: "FALSE", 10: None}.get(i, "UNKNOWN")) for i in range(1, 14)
            ])

    def read_policies(self, path):
        with closing(sqlite3.connect(path)) as conn:
            return conn.execute("SELECT * FROM prescription_policies ORDER BY product_id").fetchall()

    def test_dry_run_apply_backup_and_idempotency(self):
        original = self.read_policies(self.path)
        preview = assign_demo_prescription_status(self.path, seed=101, ratio=0.4)
        self.assertEqual((preview["planned_true"], preview["planned_false"]), (4, 6))
        self.assertEqual(preview["updated_true"], 0)
        self.assertEqual(self.read_policies(self.path), original)
        applied = assign_demo_prescription_status(self.path, seed=101, ratio=0.4, apply=True)
        backup = Path(applied["backup_location"])
        self.assertEqual(self.read_policies(backup), original)
        revised = self.read_policies(self.path)
        self.assertTrue(all(row[2] == SIMULATED_SOURCE and row[3] is None for row in revised[:10]))
        self.assertEqual(revised[10:], original[10:])
        self.assertEqual(applied["remaining_unknown"], 2)
        self.assertEqual(assign_demo_prescription_status(self.path, apply=True)["eligible_simulated"], 0)
        replay = backup.parent / "replay.db"
        with closing(sqlite3.connect(backup)) as source, closing(sqlite3.connect(replay)) as target:
            source.backup(target)
        assign_demo_prescription_status(replay, seed=101, ratio=0.4, apply=True)
        self.assertEqual(self.read_policies(replay), revised)
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM demo_prescription_assignment_audit").fetchone(), (10,))

    def test_simulated_classification_requires_demo_mode(self):
        from app.services.prescription_service import effective_prescription_status
        with patch("app.services.prescription_service.INVENTORY_MODE", "PRODUCTION"):
            self.assertEqual(effective_prescription_status("FALSE", SIMULATED_SOURCE), "UNKNOWN")
            self.assertEqual(effective_prescription_status("TRUE", "VERIFIED FIXTURE"), "TRUE")
        with patch("app.services.prescription_service.INVENTORY_MODE", "DEMO"):
            self.assertEqual(effective_prescription_status("FALSE", SIMULATED_SOURCE), "FALSE")

    def test_trigger_failure_rolls_back_all_updates_and_audit(self):
        original = self.read_policies(self.path)
        with closing(sqlite3.connect(self.path)) as conn, conn:
            conn.executescript("""
                CREATE TRIGGER reject_assignment BEFORE UPDATE ON prescription_policies
                WHEN OLD.product_id = 5 BEGIN SELECT RAISE(ABORT, 'test rollback'); END;
            """)
        with self.assertRaises(sqlite3.IntegrityError):
            assign_demo_prescription_status(self.path, apply=True)
        self.assertEqual(self.read_policies(self.path), original)
        with closing(sqlite3.connect(self.path)) as conn:
            self.assertFalse(conn.execute(
                "SELECT name FROM sqlite_schema WHERE name = 'demo_prescription_assignment_audit'"
            ).fetchone())


if __name__ == "__main__":
    unittest.main()
