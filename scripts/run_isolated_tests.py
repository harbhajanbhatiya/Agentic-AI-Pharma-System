"""Run one file per temporary application tree, without network access or repository credentials."""
import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
BOOTSTRAP = """
import runpy
import socket
import sys
import json
from contextlib import closing
from threading import local

context = local()
original_connect = socket.socket.connect
original_socketpair = socket.socketpair

def block_connection(*args, **kwargs):
    raise ConnectionRefusedError("Network is disabled in isolated PharmAgent tests.")


def connect(sock, address):
    # Windows implements the asyncio wakeup pipe as a local TCP socketpair.
    if getattr(context, "creating_socketpair", False):
        return original_connect(sock, address)
    return block_connection()

def socketpair(*args, **kwargs):
    context.creating_socketpair = True
    try:
        return original_socketpair(*args, **kwargs)
    finally:
        context.creating_socketpair = False

socket.socket.connect = connect
socket.socket.connect_ex = socket.create_connection = block_connection
socket.socketpair = socketpair
from app.database.db import get_connection, init_db
init_db()
with closing(get_connection()) as connection, connection:
    for statement, parameters in json.loads(sys.argv[2]):
        connection.execute(statement, parameters)
module = sys.argv[1]
sys.argv = [module]
runpy.run_module(module, run_name="__main__", alter_sys=True)
"""


LEGACY_PARACETAMOL_CASES = {
    "test_additional_medicine", "test_agent_cart_idempotency", "test_agent_cart_integration",
    "test_agent_cart_service", "test_cart_clear", "test_chat_memory",
    "test_payment_audit_failure_integration", "test_payment_audit_reconciliation",
    "test_payment_resume_api", "test_quantity_continuation",
}
LEGACY_CHOICE_CASES = {
    "test_additional_medicine", "test_agent_cart_integration", "test_chat_memory", "test_quantity_continuation",
}
OFFLINE_SMOKES = (
    "test_checkout_validation.py", "test_order.py", "test_prescription.py", "test_safety.py",
    "scripts/test_inventory_matching.py", "scripts/test_prescription_agent.py",
)
SKIPPED_SMOKES = {
    "test_cart": "Interactive-era script expects multiple active carts for one customer.",
    "test_chat": "Interactive command requires Ollama and a customer session.",
    "test_data": "Workbook files are outside this checkout.",
    "test_inventory": "Interactive prompt. The automated inventory cases cover the service.",
    "test_payment": "Creates an external Razorpay order.",
    "test_razorpay_auth": "Creates an external Razorpay order.",
    "scripts.test_prescription_evidence": "Uses an external model or regulatory evidence index.",
    "scripts.test_regulatory_indexing": "Fetches external regulatory sources and builds an index.",
}


def legacy_statements(case):
    # A few standalone V4 scripts depend on rows from the original developer database.
    # Supply synthetic counterparts only inside the disposable test database.
    statements = []

    def medicine(product_id, name, strength, form, generic=None):
        statements.extend([
            ("""INSERT OR IGNORE INTO medicines
                (product_id, product_name, strength, dosage_form, generic_name, price_inr, price)
                VALUES (?, ?, ?, ?, ?, 50, 50)""", (product_id, name, strength, form, generic)),
            ("""INSERT OR IGNORE INTO inventory (product_id, stock_quantity, inventory_source)
                VALUES (?, 50, 'SIMULATED')""", (product_id,)),
            ("""INSERT OR IGNORE INTO prescription_policies (product_id, prescription_required, verification_source)
                VALUES (?, 'FALSE', 'LEGACY TEST FIXTURE')""", (product_id,)),
        ])
        if generic:
            statements.append((
                "INSERT OR IGNORE INTO medicine_aliases (product_id, alias, alias_type) VALUES (?, ?, 'GENERIC')",
                (product_id, generic),
            ))

    def customer(customer_id, role="CUSTOMER"):
        statements.append((
            "INSERT OR IGNORE INTO customers (customer_id, full_name, email, phone, role) VALUES (?, ?, ?, '', ?)",
            (customer_id, "Legacy test fixture", f"{customer_id.lower()}@example.org", role),
        ))

    if case in LEGACY_PARACETAMOL_CASES:
        medicine(1435155, "DEMO Paracetamol 500 mg Tablet", "500 mg", "tablet", "Paracetamol")
    if case in LEGACY_CHOICE_CASES:
        medicine(1435154, "DEMO Paracetamol 500 mg Tablet Pack", "500 mg", "tablet", "Paracetamol")
        medicine(1435156, "DEMO Paracetamol 650 mg Tablet", "650 mg", "tablet", "Paracetamol")
        statements.append((
            "UPDATE medicines SET is_active = 0 WHERE product_name = ? AND product_id <> ?",
            ("DEMO Paracetamol 500 mg Tablet", 1435155),
        ))
    if case == "test_prescription_approval_checkout":
        medicine(1435255, "DEMO Prescription Fixture 250 mg Tablet", "250 mg", "tablet")
    if case == "test_prescription_authorization_validation":
        customer("FIXTURE_PHARMACIST", "PHARMACIST")
    if case == "test_prescription_eligibility":
        customer("PATb07d51f032614ac6")
        medicine(202796, "DEMO Eligibility Fixture 250 mg Tablet", "250 mg", "tablet")
        statements.append((
            """INSERT INTO prescription_submissions (customer_id, product_id, file_path,
                verification_status, reviewed_by, reviewed_at)
                VALUES (?, 202796, 'fixture-only', 'APPROVED', 'FIXTURE_PHARMACIST', CURRENT_TIMESTAMP)""",
            ("PATb07d51f032614ac6",),
        ))
    if case in {"test_payment_init_audit", "test_order"}:
        customer("PAT001")
        statements.extend([
            ("INSERT OR IGNORE INTO carts (cart_id, customer_id, status) VALUES (1, 'PAT001', 'ACTIVE')", ()),
            ("""INSERT INTO orders (cart_id, customer_id, order_status, total_amount)
                SELECT cart_id, customer_id, 'PENDING', 0 FROM carts
                WHERE cart_id = 1 AND NOT EXISTS (SELECT 1 FROM orders)""", ()),
        ])
    if case in {"test_checkout_validation", "test_prescription", "test_safety"}:
        customer("PAT001")
        medicine(1204782, "DEMO Legacy Smoke Fixture 250 mg Tablet", "250 mg", "tablet")
    return statements


def run_test(path, snapshot, use_fixtures):
    module = ".".join(path.relative_to(ROOT).with_suffix("").parts)
    with TemporaryDirectory(prefix="pharmagent-test-") as directory:
        isolated = Path(directory)
        for name in ("app", "scripts"):
            shutil.copytree(ROOT / name, isolated / name, ignore=shutil.ignore_patterns("__pycache__"))
        (isolated / "data").mkdir()
        if snapshot:
            with closing(sqlite3.connect(f"{snapshot.as_uri()}?mode=ro", uri=True)) as source:
                with closing(sqlite3.connect(isolated / "data" / "pharmagent.db")) as target:
                    source.backup(target)
        if path.parent == ROOT:
            shutil.copy2(path, isolated / path.name)
        env = {
            key: value for key, value in os.environ.items()
            if not key.startswith(("RAZORPAY_", "SMTP_", "SESSION_", "PYTHONPATH"))
        }
        env.update(
            SESSION_SECRET="isolated-pharmagent-tests",
            INVENTORY_MODE="DEMO",
            RAZORPAY_KEY_ID="rzp_test_offline",
            RAZORPAY_KEY_SECRET="offline-test-fixture",
            PYTHONUTF8="1",
            PHARMAGENT_ISOLATED_TEST="1",
        )
        try:
            fixtures = legacy_statements(path.stem) if use_fixtures else []
            result = subprocess.run(
                [sys.executable, "-c", BOOTSTRAP, module, json.dumps(fixtures)], cwd=isolated, env=env,
                stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace", timeout=110,
            )
        except subprocess.TimeoutExpired:
            return "FAIL", module, "Timed out."
        if result.returncode:
            log = "\n".join((result.stdout + result.stderr).splitlines()[-16:])
            return "FAIL", module, log
        return "PASS", module, ""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, help="Read-only SQLite fixture or backup for legacy tests.")
    parser.add_argument("--legacy-fixtures", action="store_true", help="Seed synthetic prerequisites for legacy scripts.")
    parser.add_argument("--smokes", action="store_true", help="Include offline standalone smoke scripts.")
    parser.add_argument("--match", default="", help="Run modules whose filename contains this text.")
    parser.add_argument("--v5", action="store_true", help="Run only self-contained V5 tests.")
    args = parser.parse_args()
    snapshot = args.snapshot.resolve(strict=True) if args.snapshot else None
    cases = sorted((ROOT / "app" / "tests").glob("test_v5*.py" if args.v5 else "test_*.py"))
    cases = [path for path in cases if path.stem != "test_utils" and args.match in path.stem]
    if args.smokes:
        cases.extend(ROOT / path for path in OFFLINE_SMOKES if args.match in path)
        for module, reason in SKIPPED_SMOKES.items():
            if args.match in module:
                print(f"SKIP {module} ({reason})")
    if not cases:
        parser.error("No matching test modules.")
    counts = {"PASS": 0, "FAIL": 0}
    with ThreadPoolExecutor(max_workers=5) as pool:
        for status, module, output in pool.map(lambda path: run_test(path, snapshot, args.legacy_fixtures), cases):
            counts[status] += 1
            print(status, module, flush=True)
            if output:
                print(output, flush=True)
    print(f"{counts['PASS']} passed, {counts['FAIL']} failed.")
    return int(bool(counts["FAIL"]))


if __name__ == "__main__":
    raise SystemExit(main())
