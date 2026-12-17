from app.services.inventory_batch_service import allocate_fefo, available_stock_expression
import sqlite3
from pathlib import Path
from contextlib import closing
from decimal import Decimal

from app.services.prescription_usage_service import (
    allocate_prescription_usage
)

from app.config import INVENTORY_MODE
from app.services.notification_service import queue_notification

from app.services.reconciliation_guard_service import (
    ensure_no_reconciliation_hold
)

DB_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "pharmagent.db"
)


def fulfill_order(order_id: int, customer_id: str):
    """
    Validate and allocate a paid order.

    Inventory deduction, prescription allocation and
    order confirmation occur in one transaction.

    This is an internal service, not a customer-facing API.
    """

    if order_id <= 0 or not customer_id:
        raise ValueError("Invalid order details.")

    with closing(sqlite3.connect(DB_PATH, timeout=15)) as conn:

        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")

        with conn:

            conn.execute("BEGIN IMMEDIATE")

            # 1. Verify order ownership.

            order = conn.execute("""
                SELECT *
                FROM orders
                WHERE order_id = ?
                  AND customer_id = ?
            """, (order_id, customer_id)).fetchone()

            if order is None:
                raise ValueError("Order not found.")

            ensure_no_reconciliation_hold(
                conn=conn,
                order_id=order_id,
                cart_id=order["cart_id"]
            )

            # Prevent duplicate fulfillment.

            if order["order_status"] in {
                "PROCESSING",
                "PACKED",
                "DISPATCHED",
                "DELIVERED",
                "COMPLETED"
            }:
                return {
                    "order_id": order_id,
                    "decision": "ALREADY_FULFILLED",
                    "order_status": order["order_status"]
                }

            if order["order_status"] != "READY_FOR_FULFILLMENT":
                raise ValueError(
                    "Order has not been cleared for fulfillment."
                )

            # 2. Verify cart status.

            cart = conn.execute("""
                SELECT status
                FROM carts
                WHERE cart_id = ?
                  AND customer_id = ?
            """, (
                order["cart_id"],
                customer_id
            )).fetchone()

            if cart is None or cart["status"] != "CHECKED_OUT":
                raise ValueError("Invalid order cart.")

            # 3. Verify payment.

            payments = conn.execute("""
                SELECT *
                FROM payment_transactions
                WHERE order_id = ?
            """, (order_id,)).fetchall()

            if len(payments) != 1:
                raise ValueError(
                    "Payment requires reconciliation."
                )

            payment = payments[0]

            if payment["payment_status"] != "SUCCESS":
                raise ValueError("Payment is not successful.")

            if not payment["razorpay_payment_id"]:
                raise ValueError("Payment reference is missing.")

            expected_amount = (
                Decimal(str(order["total_amount"])) * 100
            )

            if (
                expected_amount <= 0
                or payment["amount"] != expected_amount
                or payment["currency"] != "INR"
            ):
                raise ValueError("Payment amount mismatch.")

            # 4. Prevent fulfillment of refunded orders.

            refund = conn.execute("""
                SELECT refund_id
                FROM refunds
                WHERE order_id = ?
            """, (order_id,)).fetchone()

            if refund is not None:
                raise ValueError(
                    "Order has an associated refund."
                )

            # 5. Retrieve order items and prescription policies.

            items = conn.execute("""
                SELECT
                    oi.order_item_id,
                    oi.product_id,
                    oi.product_name,
                    oi.quantity,
                    oi.unit_price,
                    pp.prescription_required,
                    op.submission_id
                FROM order_items oi
                LEFT JOIN prescription_policies pp
                    ON pp.product_id = oi.product_id
                LEFT JOIN order_prescriptions op
                    ON op.order_id = oi.order_id
                    AND op.product_id = oi.product_id
                WHERE oi.order_id = ?
            """, (order_id,)).fetchall()

            if not items:
                raise ValueError("Order contains no items.")

            calculated_total = sum(
                Decimal(str(item["unit_price"]))
                * item["quantity"]
                for item in items
            )

            if calculated_total != Decimal(
                str(order["total_amount"])
            ):
                raise ValueError("Order total mismatch.")

            allowed_sources = (
                {"REAL", "SIMULATED"}
                if INVENTORY_MODE == "DEMO"
                else {"REAL"}
            )

            fulfilled_items = []

            # 6. Validate and allocate every item.

            for item in items:

                product_id = item["product_id"]
                quantity = item["quantity"]
                policy = item["prescription_required"]

                if not isinstance(quantity, int) or quantity <= 0:
                    raise ValueError("Invalid order quantity.")

                if policy not in {"TRUE", "FALSE"}:
                    raise ValueError(
                        f"Unknown prescription policy: {product_id}"
                    )

                # 7. Allocate prescription quantity.

                prescription_allocation = None

                if policy == "TRUE" or item["submission_id"] is not None:

                    if item["submission_id"] is None:
                        raise ValueError(
                            f"Missing prescription: {product_id}"
                        )

                    prescription_allocation = (
                        allocate_prescription_usage(
                            conn=conn,
                            submission_id=item["submission_id"],
                            order_item_id=item["order_item_id"],
                            requested_quantity=quantity
                        )
                    )

                # 8. Validate inventory.

                saleable_stock = available_stock_expression(conn)
                inventory = conn.execute(f"""
                    SELECT {saleable_stock} AS stock_quantity, inventory_source
                    FROM inventory i
                    WHERE product_id = ?
                """, (product_id,)).fetchone()

                if inventory is None:
                    raise ValueError(
                        f"Inventory not found: {product_id}"
                    )

                if inventory["inventory_source"] not in allowed_sources:
                    raise ValueError(
                        f"Unverified inventory: {product_id}"
                    )

                if (
                    inventory["stock_quantity"] is None
                    or inventory["stock_quantity"] < quantity
                ):
                    raise ValueError(
                        f"Insufficient stock: {product_id}"
                    )

                # 9. Deduct inventory atomically.

                if not allocate_fefo(conn, product_id, item["order_item_id"], quantity):
                    cursor = conn.execute("""
                        UPDATE inventory
                        SET
                            stock_quantity = stock_quantity - ?,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE product_id = ?
                          AND stock_quantity >= ?
                          AND inventory_source = ?
                    """, (
                        quantity,
                        product_id,
                        quantity,
                        inventory["inventory_source"]
                    ))

                    if cursor.rowcount != 1:
                        raise ValueError(
                            f"Inventory deduction failed: {product_id}"
                        )

                # Capture historical purchase cost.

                purchase_cost = conn.execute("""
                    SELECT unit_cost_paise
                    FROM medicine_purchase_costs
                    WHERE product_id = ?
                """, (product_id,)).fetchone()

                unit_cost_paise = (
                    purchase_cost["unit_cost_paise"]
                    if purchase_cost is not None
                    else None
                )

                conn.execute("""
                    INSERT INTO order_item_costs (
                        order_item_id,
                        quantity,
                        unit_cost_paise,
                        inventory_source
                    )
                    VALUES (?, ?, ?, ?)
                """, (
                    item["order_item_id"],
                    quantity,
                    unit_cost_paise,
                    inventory["inventory_source"]
                ))

                fulfilled_items.append({
                    "product_id": product_id,
                    "product_name": item["product_name"],
                    "quantity": quantity,
                    "inventory_source": inventory["inventory_source"],
                    "remaining_stock": (
                        inventory["stock_quantity"] - quantity
                    ),
                    "prescription_allocation": (
                        prescription_allocation
                    )
                })

            # 10. Confirm order fulfillment.

            cursor = conn.execute("""
                UPDATE orders
                SET order_status = 'PROCESSING'
                WHERE order_id = ?
                  AND customer_id = ?
                  AND order_status = 'READY_FOR_FULFILLMENT'
            """, (order_id, customer_id))

            if cursor.rowcount != 1:
                raise ValueError(
                    "Order status changed during fulfillment."
                )

            queue_notification(
                conn=conn,
                event_key=f"order:{order_id}:confirmed",
                customer_id=customer_id,
                event_type="ORDER_CONFIRMED",
                order_id=order_id
            )

            return {
                "order_id": order_id,
                "customer_id": customer_id,
                "decision": "FULFILLED",
                "order_status": "PROCESSING",
                "total_amount": order["total_amount"],
                "items": fulfilled_items
            }