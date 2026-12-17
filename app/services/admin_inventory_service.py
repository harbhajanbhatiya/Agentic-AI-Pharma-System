from app.services.inventory_batch_service import is_batch_managed
from contextlib import closing

from app.database.db import get_connection
from app.config import INVENTORY_MODE


LOW_STOCK_THRESHOLD = 5


def get_admin_inventory(
    search="",
    stock_filter="ALL",
    limit=50,
    offset=0
):

    allowed_filters = {
        "ALL",
        "AVAILABLE",
        "LOW_STOCK",
        "OUT_OF_STOCK",
        "UNKNOWN"
    }

    if stock_filter not in allowed_filters:
        raise ValueError("Invalid stock filter.")

    limit = max(1, min(limit, 100))
    offset = max(0, offset)

    allowed_sources = (
        ("REAL", "SIMULATED")
        if INVENTORY_MODE == "DEMO"
        else ("REAL",)
    )

    source_sql = ", ".join(
        f"'{source}'" for source in allowed_sources
    )

    stock_status = f"""
        CASE
            WHEN i.stock_quantity IS NULL
                OR i.stock_quantity < 0
                OR i.inventory_source IS NULL
                OR i.inventory_source NOT IN ({source_sql})
                THEN 'UNKNOWN'

            WHEN i.stock_quantity = 0
                THEN 'OUT_OF_STOCK'

            WHEN i.stock_quantity <= {LOW_STOCK_THRESHOLD}
                THEN 'LOW_STOCK'

            ELSE 'AVAILABLE'
        END
    """

    query = f"""
        SELECT
            m.product_id,
            m.product_name,
            m.price_inr,
            m.price_source,
            m.is_active,

            i.stock_quantity,

            COALESCE(
                i.inventory_source,
                'UNKNOWN'
            ) AS inventory_source,

            i.updated_at,

            COALESCE(
                pp.prescription_required,
                'UNKNOWN'
            ) AS prescription_required,

            pc.unit_cost_paise,

            {stock_status} AS stock_status

        FROM medicines m

        LEFT JOIN inventory i
            ON i.product_id = m.product_id

        LEFT JOIN prescription_policies pp
            ON pp.product_id = m.product_id

        LEFT JOIN medicine_purchase_costs pc
            ON pc.product_id = m.product_id

        WHERE m.is_active = 1
    """

    params = []

    if search.strip():

        search_term = f"%{search.strip()}%"

        query += """
            AND (
                m.product_name LIKE ?
                OR CAST(m.product_id AS TEXT) LIKE ?
            )
        """

        params.extend([search_term, search_term])

    query = f"SELECT * FROM ({query}) WHERE 1 = 1"

    if stock_filter != "ALL":

        query += " AND stock_status = ?"
        params.append(stock_filter)

    with closing(get_connection()) as conn:

        conn.execute("BEGIN")

        total = conn.execute(
            f"SELECT COUNT(*) FROM ({query})",
            params
        ).fetchone()[0]

        rows = conn.execute(
            query + """
                ORDER BY product_name, product_id
                LIMIT ? OFFSET ?
            """,
            params + [limit, offset]
        ).fetchall()

        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "inventory_mode": INVENTORY_MODE,
            "items": [dict(row) for row in rows]
        }


def adjust_inventory(
    product_id,
    admin_id,
    adjustment_type,
    quantity,
    reason
):

    if adjustment_type not in (
        "RESTOCK",
        "CORRECTION"
    ):
        raise ValueError("Invalid adjustment type.")

    if type(quantity) is not int or quantity < 0:
        raise ValueError("Invalid quantity.")

    if adjustment_type == "RESTOCK" and quantity == 0:
        raise ValueError("Restock quantity must be positive.")

    reason = reason.strip()

    if not 5 <= len(reason) <= 500:
        raise ValueError("Reason must contain 5–500 characters.")

    with closing(get_connection()) as conn:

        conn.execute("PRAGMA foreign_keys = ON")

        with conn:

            conn.execute("BEGIN IMMEDIATE")

            admin = conn.execute("""
                SELECT customer_id
                FROM customers
                WHERE customer_id = ?
                  AND role = 'ADMIN'
            """, (admin_id,)).fetchone()

            if not admin:
                raise PermissionError("Admin authorization required.")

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

            if not item:
                raise ValueError("Active inventory item not found.")

            source = item["inventory_source"]

            allowed_sources = (
                ("REAL", "SIMULATED")
                if INVENTORY_MODE == "DEMO"
                else ("REAL",)
            )

            if source not in allowed_sources:
                raise ValueError(
                    "Inventory source has not been verified."
                )

            if is_batch_managed(conn, product_id):
                raise ValueError("Use batch receipt or quarantine for this product.")

            previous_quantity = item["stock_quantity"]

            if (
                type(previous_quantity) is not int
                or previous_quantity < 0
            ):
                raise ValueError("Existing stock is invalid.")

            if adjustment_type == "RESTOCK":

                new_quantity = previous_quantity + quantity

            else:

                new_quantity = quantity

            if new_quantity > 2147483647:
                raise ValueError("Stock quantity exceeds allowed limit.")

            if new_quantity == previous_quantity:
                raise ValueError("Stock quantity has not changed.")

            quantity_change = (
                new_quantity - previous_quantity
            )

            conn.execute("""
                UPDATE inventory

                SET stock_quantity = ?,
                    updated_at = CURRENT_TIMESTAMP

                WHERE product_id = ?
            """, (new_quantity, product_id))

            cursor = conn.execute("""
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

                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                product_id,
                admin_id,
                adjustment_type,
                previous_quantity,
                new_quantity,
                quantity_change,
                source,
                reason
            ))

            return {
                "adjustment_id": cursor.lastrowid,
                "product_id": product_id,
                "product_name": item["product_name"],
                "previous_quantity": previous_quantity,
                "new_quantity": new_quantity,
                "quantity_change": quantity_change,
                "inventory_source": source,
                "decision": "SUCCESS"
            }


def get_inventory_adjustments(product_id, limit=50):

    limit = max(1, min(limit, 100))

    with closing(get_connection()) as conn:

        rows = conn.execute("""
            SELECT
                ia.*,
                c.full_name AS admin_name

            FROM inventory_adjustments ia

            JOIN customers c
                ON c.customer_id = ia.admin_id

            WHERE ia.product_id = ?

            ORDER BY ia.adjustment_id DESC

            LIMIT ?
        """, (product_id, limit)).fetchall()

        return [dict(row) for row in rows]


def update_purchase_cost(
    product_id,
    admin_id,
    unit_cost_paise
):

    if (
        type(unit_cost_paise) is not int
        or not 0 <= unit_cost_paise <= 100000000
    ):
        raise ValueError("Invalid purchase cost.")

    with closing(get_connection()) as conn:

        conn.execute("PRAGMA foreign_keys = ON")

        with conn:

            conn.execute("BEGIN IMMEDIATE")

            admin = conn.execute("""
                SELECT customer_id
                FROM customers
                WHERE customer_id = ?
                  AND role = 'ADMIN'
            """, (admin_id,)).fetchone()

            if not admin:
                raise PermissionError("Admin authorization required.")

            medicine = conn.execute("""
                SELECT product_id
                FROM medicines
                WHERE product_id = ?
                  AND is_active = 1
            """, (product_id,)).fetchone()

            if not medicine:
                raise ValueError("Active medicine not found.")

            conn.execute("""
                INSERT INTO medicine_purchase_costs (
                    product_id,
                    unit_cost_paise,
                    updated_by
                )

                VALUES (?, ?, ?)

                ON CONFLICT(product_id)
                DO UPDATE SET
                    unit_cost_paise = excluded.unit_cost_paise,
                    updated_by = excluded.updated_by,
                    updated_at = CURRENT_TIMESTAMP
            """, (
                product_id,
                unit_cost_paise,
                admin_id
            ))

            return {
                "product_id": product_id,
                "unit_cost_paise": unit_cost_paise,
                "unit_cost_inr": unit_cost_paise / 100,
                "decision": "SUCCESS"
            }