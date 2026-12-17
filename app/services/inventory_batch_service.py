"""Batch-managed inventory with audited receipt, quarantine and FEFO deduction."""

from contextlib import closing
from datetime import date

from app.config import INVENTORY_MODE
from app.database.db import get_connection


def initialize_batches(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS inventory_batches (
            batch_id INTEGER PRIMARY KEY,
            product_id INTEGER NOT NULL REFERENCES inventory(product_id),
            batch_number TEXT NOT NULL,
            expiry_date TEXT NOT NULL,
            manufactured_on TEXT,
            received_on TEXT NOT NULL,
            supplier_reference TEXT,
            quantity INTEGER NOT NULL CHECK (quantity >= 0),
            status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'QUARANTINED')),
            source TEXT NOT NULL CHECK (source IN ('VERIFIED', 'SYNTHETIC')),
            UNIQUE (product_id, batch_number)
        )
    """)
    conn.execute("""
        CREATE INDEX IF NOT EXISTS batch_fefo_idx ON inventory_batches(product_id, status, expiry_date, batch_id)
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS inventory_batch_movements (
            movement_id INTEGER PRIMARY KEY,
            batch_id INTEGER NOT NULL REFERENCES inventory_batches(batch_id),
            kind TEXT NOT NULL CHECK (kind IN ('RECEIVE', 'ENROLL', 'FULFILL', 'QUARANTINE')),
            quantity INTEGER NOT NULL,
            operator_id TEXT REFERENCES customers(customer_id),
            order_item_id INTEGER REFERENCES order_items(order_item_id),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(order_item_id, batch_id)
        )
    """)
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS batch_inventory_guard
        BEFORE UPDATE OF stock_quantity, inventory_source ON inventory
        WHEN EXISTS (SELECT 1 FROM inventory_batches b WHERE b.product_id = OLD.product_id)
          AND (NEW.inventory_source IS NOT OLD.inventory_source OR NEW.stock_quantity IS NOT
              (SELECT SUM(quantity) FROM inventory_batches WHERE product_id = OLD.product_id))
        BEGIN
            SELECT RAISE(ABORT, 'Batch-managed stock requires a batch operation.');
        END
    """)


def batches_available(conn):
    return conn.execute("SELECT 1 FROM sqlite_schema WHERE name = 'inventory_batches'").fetchone() is not None


def available_stock_expression(conn):
    """Expression for inventory queries using the fixed alias i."""
    if not batches_available(conn):
        return "i.stock_quantity"
    return """CASE WHEN EXISTS (SELECT 1 FROM inventory_batches b WHERE b.product_id = i.product_id)
        THEN COALESCE((SELECT SUM(b.quantity) FROM inventory_batches b WHERE b.product_id = i.product_id
             AND b.status = 'ACTIVE' AND b.expiry_date > date('now')), 0)
        ELSE i.stock_quantity END"""


def _sync_stock(conn, product_id):
    conn.execute("""
        UPDATE inventory SET stock_quantity = (SELECT SUM(quantity) FROM inventory_batches WHERE product_id = ?),
                             updated_at = CURRENT_TIMESTAMP
        WHERE product_id = ?
    """, (product_id, product_id))


def is_batch_managed(conn, product_id):
    return batches_available(conn) and conn.execute(
        "SELECT 1 FROM inventory_batches WHERE product_id = ? LIMIT 1", (product_id,)
    ).fetchone() is not None


def receive_batches(product_id, batches, operator):
    with closing(get_connection()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        inventory = conn.execute("""
            SELECT i.stock_quantity, i.inventory_source, m.product_name FROM inventory i
            JOIN medicines m USING (product_id) WHERE i.product_id = ? AND m.is_active = 1
        """, (product_id,)).fetchone()
        if not inventory or inventory["stock_quantity"] is None or inventory["inventory_source"] not in {"REAL", "SIMULATED"}:
            raise ValueError("Active inventory with a known source and quantity is required.")
        synthetic = inventory["inventory_source"] == "SIMULATED"
        if synthetic and (INVENTORY_MODE != "DEMO" or not inventory["product_name"].startswith("DEMO ")):
            raise ValueError("Synthetic batches require demo mode and a marked demo product.")
        enrolled = is_batch_managed(conn, product_id)
        import_existing = not enrolled and inventory["stock_quantity"] > 0
        if import_existing and sum(batch.quantity for batch in batches) != inventory["stock_quantity"]:
            raise ValueError("First batch entries must account for all existing stock.")
        for batch in batches:
            if not batch.batch_number.strip():
                raise ValueError("Enter the verified batch number.")
            if batch.received_on > date.today() or (
                batch.manufactured_on is not None and (
                    batch.manufactured_on > batch.received_on or batch.manufactured_on >= batch.expiry_date
                )
            ):
                raise ValueError("Batch dates are inconsistent.")
            if not import_existing and batch.expiry_date <= batch.received_on:
                raise ValueError("New stock must be received before its expiry date.")
            status = "QUARANTINED" if batch.expiry_date <= date.today() else "ACTIVE"
            batch_id = conn.execute("""
                INSERT INTO inventory_batches (
                    product_id, batch_number, expiry_date, manufactured_on, received_on,
                    supplier_reference, quantity, status, source
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (product_id, batch.batch_number.strip(), batch.expiry_date.isoformat(),
                  batch.manufactured_on.isoformat() if batch.manufactured_on else None,
                  batch.received_on.isoformat(), batch.supplier_reference, batch.quantity, status,
                  "SYNTHETIC" if synthetic else "VERIFIED")).lastrowid
            conn.execute("""
                INSERT INTO inventory_batch_movements (batch_id, kind, quantity, operator_id)
                VALUES (?, ?, ?, ?)
            """, (batch_id, "ENROLL" if import_existing else "RECEIVE", batch.quantity, operator))
        _sync_stock(conn, product_id)


def quarantine_batch(batch_id, operator):
    with closing(get_connection()) as conn, conn:
        cursor = conn.execute("""
            UPDATE inventory_batches SET status = 'QUARANTINED' WHERE batch_id = ? AND status = 'ACTIVE'
        """, (batch_id,))
        if not cursor.rowcount:
            return False
        conn.execute("""
            INSERT INTO inventory_batch_movements (batch_id, kind, quantity, operator_id)
            VALUES (?, 'QUARANTINE', 0, ?)
        """, (batch_id, operator))
        return True


def allocate_fefo(conn, product_id, order_item_id, quantity):
    """Allocate within the caller's fulfillment transaction. Return False for legacy inventory."""
    if not is_batch_managed(conn, product_id):
        return False
    if conn.execute("SELECT 1 FROM inventory_batch_movements WHERE order_item_id = ?", (order_item_id,)).fetchone():
        raise ValueError("Stock was already allocated for this order item.")
    rows = conn.execute("""
        SELECT batch_id, quantity FROM inventory_batches
        WHERE product_id = ? AND status = 'ACTIVE' AND expiry_date > date('now') AND quantity > 0
        ORDER BY expiry_date, received_on, batch_id
    """, (product_id,)).fetchall()
    if sum(row["quantity"] for row in rows) < quantity:
        raise ValueError("Insufficient unexpired batch stock.")
    remaining = quantity
    for row in rows:
        allocated = min(row["quantity"], remaining)
        cursor = conn.execute("""
            UPDATE inventory_batches SET quantity = quantity - ?
            WHERE batch_id = ? AND quantity >= ? AND status = 'ACTIVE' AND expiry_date > date('now')
        """, (allocated, row["batch_id"], allocated))
        if cursor.rowcount != 1:
            raise ValueError("Batch stock changed during allocation.")
        conn.execute("""
            INSERT INTO inventory_batch_movements (batch_id, kind, quantity, order_item_id)
            VALUES (?, 'FULFILL', ?, ?)
        """, (row["batch_id"], -allocated, order_item_id))
        remaining -= allocated
        if not remaining:
            break
    _sync_stock(conn, product_id)
    return True


def list_batches(product_id, alert_days):
    with closing(get_connection()) as conn:
        return [dict(row) for row in conn.execute("""
            SELECT b.*, CASE
                WHEN expiry_date <= date('now') THEN 'EXPIRED'
                WHEN status = 'QUARANTINED' THEN 'QUARANTINED'
                WHEN expiry_date <= date('now', '+' || ? || ' days') THEN 'NEAR_EXPIRY'
                ELSE 'CURRENT' END AS expiry_alert
            FROM inventory_batches b WHERE product_id = ? ORDER BY expiry_date, batch_id LIMIT 200
        """, (alert_days, product_id))]


def batch_movements(batch_id):
    with closing(get_connection()) as conn:
        return [dict(row) for row in conn.execute("""
            SELECT kind, quantity, operator_id, order_item_id, created_at
            FROM inventory_batch_movements WHERE batch_id = ? ORDER BY movement_id DESC LIMIT 100
        """, (batch_id,))]
