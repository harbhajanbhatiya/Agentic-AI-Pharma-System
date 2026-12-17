from contextlib import closing

from app.database.db import get_connection
from app.services.financial_service import calculate_financials

LOW_STOCK_THRESHOLD = 5


def get_admin_dashboard():

    with closing(get_connection()) as conn:

        conn.execute("BEGIN")

        def scalar(query, params=()):

            return conn.execute(
                query, params
            ).fetchone()[0]

        total_customers = scalar("""
            SELECT COUNT(*)
            FROM customers
            WHERE role = 'CUSTOMER'
        """)

        total_medicines = scalar("""
            SELECT COUNT(*)
            FROM medicines
            WHERE is_active = 1
        """)

        total_orders = scalar("""
            SELECT COUNT(*) FROM orders
        """)

        pending_orders = scalar("""
            SELECT COUNT(*)
            FROM orders
            WHERE order_status IN (
                'PENDING',
                'PENDING_PRESCRIPTION_REVIEW',
                'READY_FOR_FULFILLMENT',
                'PROCESSING',
                'PACKED',
                'DISPATCHED',
                'DELIVERED'
            )
        """)

        pending_prescriptions = scalar("""
            SELECT COUNT(*)
            FROM prescription_submissions
            WHERE verification_status IN (
                'SUBMITTED',
                'UNDER_REVIEW'
            )
        """)

        low_stock = scalar("""
            SELECT COUNT(*)
            FROM inventory i
            JOIN medicines m
                ON m.product_id = i.product_id
            WHERE m.is_active = 1
              AND i.stock_quantity BETWEEN 1 AND ?
              AND i.inventory_source IN (
                  'REAL', 'SIMULATED'
              )
        """, (LOW_STOCK_THRESHOLD,))

        out_of_stock = scalar("""
            SELECT COUNT(*)
            FROM inventory i
            JOIN medicines m
                ON m.product_id = i.product_id
            WHERE m.is_active = 1
              AND i.stock_quantity = 0
              AND i.inventory_source IN (
                  'REAL', 'SIMULATED'
              )
        """)

        gross_payments = scalar("""
            SELECT COALESCE(SUM(pt.amount), 0)
            FROM payment_transactions pt
            JOIN orders o
                ON o.order_id = pt.order_id
            WHERE pt.payment_status IN (
                'SUCCESS', 'REFUNDED'
            )
              AND pt.currency = 'INR'
        """)

        processed_refunds = scalar("""
            SELECT COALESCE(SUM(amount), 0)
            FROM refunds
            WHERE refund_status = 'PROCESSED'
              AND currency = 'INR'
        """)

        pending_refunds = scalar("""
            SELECT COALESCE(SUM(amount), 0)
            FROM refunds
            WHERE refund_status != 'PROCESSED'
              AND currency = 'INR'
        """)

        order_statuses = conn.execute("""
            SELECT order_status AS status,
                   COUNT(*) AS total
            FROM orders
            GROUP BY order_status
            ORDER BY total DESC
        """).fetchall()

        inventory_sources = conn.execute("""
            SELECT inventory_source AS source,
                   COUNT(*) AS total
            FROM inventory
            GROUP BY inventory_source
        """).fetchall()

        recent_orders = conn.execute("""
            SELECT
                o.order_id,
                o.customer_id,
                COALESCE(
                    c.full_name,
                    'Historical customer'
                ) AS customer_name,
                o.order_status,
                o.total_amount,
                o.created_at

            FROM orders o

            LEFT JOIN customers c
                ON c.customer_id = o.customer_id

            ORDER BY o.order_id DESC
            LIMIT 10
        """).fetchall()

        stock_alerts = conn.execute("""
            SELECT
                m.product_id,
                m.product_name,
                i.stock_quantity,
                i.inventory_source

            FROM inventory i

            JOIN medicines m
                ON m.product_id = i.product_id

            WHERE m.is_active = 1
              AND i.stock_quantity BETWEEN 0 AND ?
              AND i.inventory_source IN (
                  'REAL', 'SIMULATED'
              )

            ORDER BY i.stock_quantity ASC,
                     m.product_name ASC

            LIMIT 20
        """, (LOW_STOCK_THRESHOLD,)).fetchall()

        return {
            "statistics": {
                "total_customers": total_customers,
                "total_medicines": total_medicines,
                "total_orders": total_orders,
                "pending_orders": pending_orders,
                "pending_prescriptions": pending_prescriptions,
                "low_stock": low_stock,
                "out_of_stock": out_of_stock
            },

            "financials": calculate_financials(conn),

            "order_statuses": [
                dict(row) for row in order_statuses
            ],

            "inventory_sources": [
                dict(row) for row in inventory_sources
            ],

            "recent_orders": [
                dict(row) for row in recent_orders
            ],

            "stock_alerts": [
                dict(row) for row in stock_alerts
            ]
        }

def operational_analytics(start, end, order_status, category, inventory_state, agent_status, worker_status):
    from app.services.inventory_batch_service import available_stock_expression
    from app.services.worker_health_service import worker_health

    period = (start, start, end, end)
    with closing(get_connection()) as conn:
        conn.execute("BEGIN")
        def scalar(sql, params=()):
            return conn.execute(sql, params).fetchone()[0]

        def grouped(sql, params=()):
            return dict(conn.execute(sql, params).fetchall())

        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")}
        stock = available_stock_expression(conn)
        inventory = grouped(f"""
            WITH levels AS (
                SELECT CASE
                    WHEN i.inventory_source NOT IN ('REAL', 'SIMULATED') OR i.inventory_source IS NULL
                      OR ({stock}) IS NULL THEN 'UNKNOWN'
                    WHEN ({stock}) = 0 THEN 'OUT_OF_STOCK'
                    WHEN ({stock}) <= ? THEN 'LOW_STOCK'
                    ELSE 'AVAILABLE'
                END AS stock_state, COALESCE(i.inventory_source, 'UNKNOWN') AS source
                FROM medicines m LEFT JOIN inventory i USING(product_id)
                WHERE m.is_active = 1 AND (? IS NULL OR m.category = ? COLLATE NOCASE)
            )
            SELECT source || '_' || stock_state, COUNT(*) FROM levels
            WHERE (? IS NULL OR stock_state = ?) GROUP BY source, stock_state
        """, (LOW_STOCK_THRESHOLD, category, category, inventory_state, inventory_state))
        orders = grouped("""
            SELECT order_status, COUNT(*) FROM orders
            WHERE (? IS NULL OR date(created_at) >= ?) AND (? IS NULL OR date(created_at) <= ?)
              AND (? IS NULL OR order_status = ?)
            GROUP BY order_status
        """, (*period, order_status, order_status))
        prescriptions = grouped("""
            SELECT verification_status, COUNT(*) FROM prescription_submissions
            WHERE (? IS NULL OR date(submitted_at) >= ?) AND (? IS NULL OR date(submitted_at) <= ?)
            GROUP BY verification_status
        """, period)
        payments = scalar("""
            SELECT COALESCE(SUM(p.amount), 0) FROM payment_transactions p JOIN orders o USING(order_id)
            WHERE p.payment_status = 'SUCCESS' AND p.currency = 'INR'
              AND (? IS NULL OR date(p.created_at) >= ?) AND (? IS NULL OR date(p.created_at) <= ?)
              AND (? IS NULL OR o.order_status = ?)
        """, (*period, order_status, order_status))
        agent_executions = grouped("""
            SELECT status, COUNT(*) FROM agent_activity
            WHERE (? IS NULL OR date(created_at) >= ?) AND (? IS NULL OR date(created_at) <= ?)
              AND (? IS NULL OR status = ?) GROUP BY status
        """, (*period, agent_status, agent_status)) if "agent_activity" in tables else {}
        restocking = grouped("""
            SELECT status, COUNT(*) FROM restock_proposals
            WHERE (? IS NULL OR date(created_at) >= ?) AND (? IS NULL OR date(created_at) <= ?)
            GROUP BY status
        """, period) if "restock_proposals" in tables else {}
        forecasts = grouped("""
            SELECT forecast_status, COUNT(*) FROM inventory_forecasts GROUP BY forecast_status
        """) if "inventory_forecasts" in tables else {}
        recovery = grouped("""
            SELECT status, COUNT(*) FROM recovery_jobs
            WHERE (? IS NULL OR date(created_at, 'unixepoch') >= ?)
              AND (? IS NULL OR date(created_at, 'unixepoch') <= ?) GROUP BY status
        """, period)
        workers = [worker for worker in worker_health() if worker_status is None or (
            worker["running"] == (worker_status == "running")
        )]
        return {
            "current_customers": scalar("SELECT COUNT(*) FROM customers WHERE role = 'CUSTOMER'"),
            "current_approved_pharmacists": scalar("""
                SELECT COUNT(*) FROM customers c LEFT JOIN staff_registrations s USING(customer_id)
                WHERE c.role = 'PHARMACIST' AND COALESCE(s.status, 'APPROVED') = 'APPROVED'
            """),
            "current_catalogue_inventory": inventory,
            "current_expiring_batches_30d": scalar("""
                SELECT COUNT(*) FROM inventory_batches WHERE quantity > 0 AND status = 'ACTIVE'
                  AND expiry_date > date('now') AND expiry_date <= date('now', '+30 days')
            """),
            "orders": orders,
            "prescriptions": prescriptions,
            "razorpay_test_success_paise": payments,
            "agent_executions": agent_executions,
            "recovery": recovery,
            "restocking_proposals": restocking,
            "current_forecasts": forecasts,
            "workers": workers,
        }
