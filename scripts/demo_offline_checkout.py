"""Offline academic checkout demonstration with a disposable database and ledger."""

import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from uuid import uuid4

from reportlab.pdfgen import canvas


def demonstrate_checkout(directory, *, confirmed):
    database = Path(directory) / "offline-demo.db"
    with closing(sqlite3.connect(database)) as conn, conn:
        conn.executescript("""
            CREATE TABLE demo_stock (product TEXT PRIMARY KEY, units INTEGER NOT NULL CHECK (units >= 0));
            INSERT INTO demo_stock VALUES ('DEMO Sample Product', 12);
            CREATE TABLE demo_orders (cart_reference TEXT PRIMARY KEY, units INTEGER NOT NULL, amount_paise INTEGER NOT NULL);
            CREATE TABLE demo_payments (
                payment_reference TEXT PRIMARY KEY CHECK (payment_reference LIKE 'simulated_demo_%'),
                cart_reference TEXT NOT NULL UNIQUE REFERENCES demo_orders(cart_reference),
                amount_paise INTEGER NOT NULL,
                status TEXT NOT NULL CHECK (status = 'OFFLINE_DEMO_PAID')
            );
        """)
        cart_reference = "offline-cart-" + uuid4().hex
        product = "DEMO Sample Product"
        quantity, unit_price = 2, 2500
        amount = quantity * unit_price

        if not confirmed:
            return {"mode": "OFFLINE ACADEMIC DEMO", "total_paise": amount, "status": "AWAITING_CONFIRMATION"}

        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        deduction = conn.execute("""
            UPDATE demo_stock SET units = units - ? WHERE product = ? AND units >= ?
        """, (quantity, product, quantity))
        if deduction.rowcount != 1:
            raise RuntimeError("Insufficient simulated stock.")
        conn.execute("INSERT INTO demo_orders VALUES (?, ?, ?)", (cart_reference, quantity, amount))
        payment_id = "simulated_demo_" + uuid4().hex
        conn.execute("INSERT INTO demo_payments VALUES (?, ?, ?, 'OFFLINE_DEMO_PAID')",
                     (payment_id, cart_reference, amount))

        remaining = conn.execute("SELECT units FROM demo_stock WHERE product = ?", (product,)).fetchone()[0]
        pdf = Path(directory) / "offline-demo-invoice.pdf"
        invoice = canvas.Canvas(str(pdf))
        invoice.setTitle("PharmAgent offline academic demonstration")
        invoice.drawString(65, 775, "OFFLINE ACADEMIC DEMO - NO REAL PAYMENT")
        invoice.drawString(65, 745, f"{quantity} x {product}")
        invoice.drawString(65, 716, f"Simulated total INR {amount / 100:.2f}")
        invoice.drawString(65, 687, payment_id)
        invoice.save()

    return {"mode": "OFFLINE ACADEMIC DEMO", "total_paise": amount, "payment_id": payment_id,
            "remaining_demo_stock": remaining, "invoice_generated": pdf.is_file(),
            "status": "OFFLINE_DEMO_PAID"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-simulated-payment", action="store_true")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="pharmagent-offline-") as directory:
        print(demonstrate_checkout(directory, confirmed=args.confirm_simulated_payment))
        print("The demonstration uses disposable local files and makes no provider requests.")


if __name__ == "__main__":
    main()
