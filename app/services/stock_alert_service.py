"""One-shot customer stock alerts using the same saleable inventory as checkout."""

from contextlib import closing

from app.config import INVENTORY_MODE
from app.database.db import get_connection
from app.services.inventory_batch_service import available_stock_expression


def initialize_stock_alerts(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS customer_stock_alerts (
            alert_id INTEGER PRIMARY KEY,
            product_id INTEGER NOT NULL REFERENCES medicines(product_id),
            customer_id TEXT NOT NULL REFERENCES customers(customer_id),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            available_at TEXT,
            read_at TEXT,
            cancelled_at TEXT
        )
    """)
    conn.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS stock_alert_waiting_idx
        ON customer_stock_alerts(customer_id, product_id)
        WHERE available_at IS NULL AND cancelled_at IS NULL
    """)


def subscribe(customer_id, product_id):
    with closing(get_connection()) as conn, conn:
        stock = available_stock_expression(conn)
        item = conn.execute(f"""
            SELECT i.inventory_source, {stock} AS quantity
            FROM medicines m JOIN inventory i USING(product_id)
            WHERE m.product_id = ? AND m.is_active = 1
        """, (product_id,)).fetchone()
        if not item or item["inventory_source"] not in ("REAL", "SIMULATED") or (
            INVENTORY_MODE != "DEMO" and item["inventory_source"] != "REAL"
        ):
            raise ValueError("Stock alerts are unavailable for this product.")
        if item["quantity"] is not None and item["quantity"] > 0:
            raise ValueError("This product is already in stock.")
        conn.execute("""
            INSERT INTO customer_stock_alerts(customer_id, product_id)
            VALUES (?, ?) ON CONFLICT DO NOTHING
        """, (customer_id, product_id))


def refresh_stock_alerts():
    with closing(get_connection()) as conn, conn:
        stock = available_stock_expression(conn)
        conn.execute(f"""
            UPDATE customer_stock_alerts SET available_at = CURRENT_TIMESTAMP
            WHERE alert_id IN (
                SELECT a.alert_id FROM customer_stock_alerts a
                JOIN inventory i ON i.product_id = a.product_id
                JOIN medicines m ON m.product_id = a.product_id
                WHERE a.available_at IS NULL AND a.cancelled_at IS NULL AND m.is_active = 1
                  AND (i.inventory_source = 'REAL' OR (? = 'DEMO' AND i.inventory_source = 'SIMULATED'))
                  AND {stock} > 0 ORDER BY a.alert_id LIMIT 100
            )
        """, (INVENTORY_MODE,))


def list_alerts(customer_id):
    with closing(get_connection()) as conn:
        return [dict(row) for row in conn.execute("""
            SELECT a.alert_id, a.product_id, m.product_name, a.available_at, a.read_at
            FROM customer_stock_alerts a JOIN medicines m USING(product_id)
            WHERE a.customer_id = ? AND a.cancelled_at IS NULL
            ORDER BY a.alert_id DESC LIMIT 100
        """, (customer_id,))]


def update_alert(customer_id, alert_id, action):
    with closing(get_connection()) as conn, conn:
        if action == "read":
            changed = conn.execute("""
                UPDATE customer_stock_alerts SET read_at = COALESCE(read_at, CURRENT_TIMESTAMP)
                WHERE customer_id = ? AND alert_id = ? AND available_at IS NOT NULL
            """, (customer_id, alert_id))
        else:
            changed = conn.execute("""
                UPDATE customer_stock_alerts SET cancelled_at = CURRENT_TIMESTAMP
                WHERE customer_id = ? AND alert_id = ? AND available_at IS NULL AND cancelled_at IS NULL
            """, (customer_id, alert_id))
        return changed.rowcount > 0
