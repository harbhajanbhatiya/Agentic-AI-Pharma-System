from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, InvalidHashError

from app.database.db import get_connection

password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return password_hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def authenticate_customer(email: str, password: str):
    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT customer_id, full_name, email, password_hash,role
            FROM customers
            WHERE email = ?
        """, (email.lower().strip(),))

        customer = cursor.fetchone()

        if not customer or not customer["password_hash"]:
            return None


        if customer["role"] not in (
            "CUSTOMER",
            "PHARMACIST",
            "ADMIN"
        ):
            return None

        if not verify_password(password, customer["password_hash"]):
            return None

        return {
            "customer_id": customer["customer_id"],
            "full_name": customer["full_name"],
            "email": customer["email"],
            "role": customer["role"]
        }

    finally:
        conn.close()

def get_customer_role(customer_id: str):
    if not customer_id:
        return None

    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT role
            FROM customers
            WHERE customer_id = ?
        """, (customer_id,))

        customer = cursor.fetchone()

        if not customer:
            return None

        role = customer["role"]
        if role in ("PHARMACIST", "ADMIN"):
            registration = conn.execute("""
                SELECT status FROM staff_registrations WHERE customer_id = ?
            """, (customer_id,)).fetchone()
            if registration and registration["status"] != "APPROVED":
                return None

        if role not in ("CUSTOMER", "PHARMACIST", "ADMIN"):
            return None

        return role

    finally:
        conn.close()