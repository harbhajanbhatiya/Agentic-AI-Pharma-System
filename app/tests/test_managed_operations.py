from contextlib import closing
from datetime import date, timedelta
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch

from app.database import db
from app.database.migrate_agent_activity import migrate as activity_schema
from app.database.migrate_notifications import migrate as notification_schema
from app.services import inventory_service, managed_backup_service
from app.services.agent_monitor import monitor_agent
from app.services.agent_trace_service import agent_traces
from app.services.inventory_batch_service import (
    allocate_fefo, batch_movements, list_batches, quarantine_batch, receive_batches,
)
from app.services.notification_service import mark_inbox_read, notification_inbox, queue_notification


class OperationsTests(TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(db, "DB_PATH", folder / "isolated.db"))
        self.enterContext(patch.object(inventory_service, "DB_PATH", db.DB_PATH))
        self.enterContext(patch.object(managed_backup_service, "BACKUP_DIRECTORY", folder / "backups"))
        db.init_db()
        with closing(db.get_connection()) as conn, conn:
            conn.executemany("INSERT INTO customers(customer_id, full_name, email, phone, role) VALUES (?, ?, ?, '', ?)", [
                ("ADMIN", "Admin", "admin@example.org", "ADMIN"),
                ("BUYER", "Buyer", "buyer@example.org", "CUSTOMER"),
                ("OTHER", "Other", "other@example.org", "CUSTOMER"),
            ])
            conn.execute("INSERT INTO medicines(product_id, product_name, price_inr) VALUES (1, 'Batch sample', 30)")
            conn.execute("INSERT INTO inventory(product_id, stock_quantity, inventory_source) VALUES (1, 10, 'REAL')")
            conn.execute("INSERT INTO carts(cart_id, customer_id) VALUES (1, 'BUYER')")
            conn.execute("INSERT INTO orders(order_id, cart_id, customer_id) VALUES (1, 1, 'BUYER')")
            conn.execute("""
                INSERT INTO order_items(order_item_id, order_id, product_id, product_name, quantity, unit_price)
                VALUES (1, 1, 1, 'Batch sample', 4, 30)
            """)

    def test_backup_is_readable_audited_and_retains_unmanaged_files(self):
        first = managed_backup_service.create_backup("ADMIN")
        folder = managed_backup_service.BACKUP_DIRECTORY
        retained = folder / "manual_snapshot.db"
        retained.write_bytes(b"operator data")
        with closing(sqlite3.connect(folder / first["filename"])) as backup:
            self.assertEqual(backup.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            self.assertEqual(backup.execute("SELECT COUNT(*) FROM medicines").fetchone(), (1,))
        with closing(db.get_connection()) as conn, conn:
            conn.execute("UPDATE database_backup_history SET created_at = '2000-01-01'")
        managed_backup_service.create_backup("ADMIN")
        self.assertFalse((folder / first["filename"]).exists())
        self.assertTrue(retained.exists())
        self.assertEqual(len(managed_backup_service.list_backups()), 2)

    def test_only_saleable_stock_allocates_in_expiry_order(self):
        today = date.today()
        def batch(number, days, quantity):
            return SimpleNamespace(batch_number=number, manufactured_on=None, received_on=today - timedelta(days=10),
                                   expiry_date=today + timedelta(days=days), supplier_reference=None, quantity=quantity)
        manifest = [batch("expired", -1, 4), batch("earlier", 5, 3), batch("later", 60, 3)]
        with self.assertRaises(ValueError):
            receive_batches(1, manifest[:1], "ADMIN")
        receive_batches(1, manifest, "ADMIN")
        self.assertEqual(inventory_service.check_inventory_by_product_id(1, 7)["status"], "INSUFFICIENT_STOCK")
        self.assertEqual(inventory_service.check_inventory("Batch sample", 6)["available_quantity"], 6)
        with closing(db.get_connection()) as conn:
            with conn, self.assertRaises(ValueError):
                allocate_fefo(conn, 1, 1, 7)
            with conn:
                self.assertTrue(allocate_fefo(conn, 1, 1, 4))
            with self.assertRaises(ValueError), conn:
                allocate_fefo(conn, 1, 1, 1)
            self.assertEqual(conn.execute("SELECT stock_quantity FROM inventory").fetchone()[0], 6)
            with self.assertRaises(sqlite3.IntegrityError), conn:
                conn.execute("UPDATE inventory SET stock_quantity = 7")
        expired, earlier, later = list_batches(1, 30)
        self.assertEqual((expired["expiry_alert"], expired["quantity"]), ("EXPIRED", 4))
        self.assertEqual((earlier["quantity"], later["quantity"]), (0, 2))
        self.assertEqual(batch_movements(earlier["batch_id"])[0]["quantity"], -3)
        self.assertTrue(quarantine_batch(later["batch_id"], "ADMIN"))
        self.assertEqual(inventory_service.check_inventory_by_product_id(1, 1)["available_quantity"], 0)

    def test_inbox_is_owned_and_read_actions_are_idempotent(self):
        notification_schema()
        with closing(db.get_connection()) as conn, conn:
            for _ in range(2):
                queue_notification(conn=conn, event_key="order:1:confirmed", customer_id="BUYER",
                                   event_type="ORDER_CONFIRMED", order_id=1)
        inbox = notification_inbox("BUYER")
        self.assertEqual(inbox["unread"], 1)
        notification_id = inbox["items"][0]["notification_id"]
        self.assertFalse(mark_inbox_read("OTHER", notification_id))
        self.assertEqual(notification_inbox("OTHER")["items"], [])
        self.assertTrue(mark_inbox_read("BUYER", notification_id))
        self.assertTrue(mark_inbox_read("BUYER", notification_id))
        self.assertEqual(notification_inbox("BUYER")["unread"], 0)

    def test_stock_alert_only_fires_once_for_its_owner(self):
        from app.services.stock_alert_service import list_alerts, refresh_stock_alerts, subscribe, update_alert

        with closing(db.get_connection()) as conn, conn:
            conn.execute("UPDATE inventory SET stock_quantity = 0")
        subscribe("BUYER", 1)
        subscribe("BUYER", 1)
        self.assertIsNone(list_alerts("BUYER")[0]["available_at"])
        refresh_stock_alerts()
        self.assertIsNone(list_alerts("BUYER")[0]["available_at"])
        with closing(db.get_connection()) as conn, conn:
            conn.execute("UPDATE inventory SET stock_quantity = 3")
        refresh_stock_alerts()
        refresh_stock_alerts()
        alert, = list_alerts("BUYER")
        self.assertIsNotNone(alert["available_at"])
        self.assertFalse(update_alert("OTHER", alert["alert_id"], "read"))
        self.assertTrue(update_alert("BUYER", alert["alert_id"], "read"))

    def test_scheduled_backup_claim_is_persistent(self):
        with patch.object(managed_backup_service, "BACKUP_INTERVAL_HOURS", 1):
            self.assertIsNotNone(managed_backup_service.run_scheduled_backup())
            self.assertIsNone(managed_backup_service.run_scheduled_backup())
        self.assertEqual(len(managed_backup_service.list_backups()), 1)

    def test_reset_clears_only_the_requested_conversation(self):
        from app.agents.chat_agent import chat_graph, reset_chat_thread

        def config(customer, channel):
            return {"configurable": {"thread_id": f"{customer}:{channel}"}}

        pending = {"stage": "SELECT_PRODUCT", "medicine": "Sample"}
        for profile in [("BUYER", "chat"), ("BUYER", "voice"), ("OTHER", "chat")]:
            chat_graph.update_state(config(*profile), {"pending_order": pending})
        reset_chat_thread("BUYER", "chat")
        self.assertFalse(chat_graph.get_state(config("BUYER", "chat")).values.get("pending_order"))
        self.assertEqual(chat_graph.get_state(config("BUYER", "voice")).values["pending_order"], pending)
        self.assertEqual(chat_graph.get_state(config("OTHER", "chat")).values["pending_order"], pending)

    def test_agent_trace_links_nested_execution(self):
        activity_schema()
        @monitor_agent("InventoryAgent", "CHECK_INVENTORY")
        def inventory_step():
            return {"decision": "AVAILABLE"}

        @monitor_agent("SupervisorAgent", "PROCESS_MESSAGE")
        def parent():
            return inventory_step()

        parent()
        root, = agent_traces()
        spans = agent_traces(root["correlation_id"])
        self.assertEqual([row["agent_name"] for row in spans], ["SupervisorAgent", "InventoryAgent"])
        self.assertEqual(spans[1]["parent_execution_id"], root["execution_id"])


if __name__ == "__main__":
    main()
