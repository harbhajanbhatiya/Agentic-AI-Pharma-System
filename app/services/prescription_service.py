import sqlite3
from pathlib import Path

from app.config import INVENTORY_MODE

BASE_DIR = Path(__file__).resolve().parents[2]
DB_PATH = BASE_DIR / "data" / "pharmagent.db"


SIMULATED_POLICY_SOURCES = frozenset({
    "SIMULATED V5 ASSIGNMENT (ACADEMIC ONLY)",
    "SYNTHETIC DEMONSTRATION ONLY",
    "UNVERIFIED DEMO DATA",
})


def effective_prescription_status(status, source):
    if status not in {"TRUE", "FALSE", "UNKNOWN"}:
        return "UNKNOWN"
    if source in SIMULATED_POLICY_SOURCES and INVENTORY_MODE != "DEMO":
        return "UNKNOWN"
    return status


def get_prescription_policy(product_id: int):

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    try:
        cursor = conn.cursor()

        cursor.execute("""
            SELECT
                product_id,
                prescription_required,
                verification_source,
                last_verified
            FROM prescription_policies
            WHERE product_id = ?
        """, (product_id,))

        result = cursor.fetchone()

        if result is None:
            return {
                "product_id": product_id,
                "prescription_required": "UNKNOWN",
                "message": "Prescription policy has not been verified."
            }

        policy = dict(result)

        messages = {
            "TRUE": "Prescription verification is required.",
            "FALSE": "Prescription is not required according to the recorded policy.",
            "UNKNOWN": "Prescription policy has not been verified."
        }

        original_status = policy["prescription_required"]
        source = policy["verification_source"]
        status = effective_prescription_status(original_status, source)
        policy["prescription_required"] = status
        policy["is_simulated"] = source in SIMULATED_POLICY_SOURCES
        if original_status not in messages:
            policy["message"] = "Prescription policy contains an invalid value and requires verification."
        elif policy["is_simulated"] and INVENTORY_MODE != "DEMO":
            policy["message"] = "This simulated classification requires pharmacist review."
        elif policy["is_simulated"]:
            policy["message"] = f"Academic demonstration only. {messages[status]}"
        else:
            policy["message"] = messages[status]

        return policy

    finally:
        conn.close()