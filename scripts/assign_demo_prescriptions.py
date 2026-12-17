import argparse
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import random
import sqlite3

SIMULATED_SOURCE = "SIMULATED V5 ASSIGNMENT (ACADEMIC ONLY)"


def assign_demo_prescription_status(database: Path, *, ratio: float = 0.5, seed: int = 5, apply: bool = False):
    if not 0 <= ratio <= 1:
        raise ValueError("Ratio must be between 0 and 1.")
    database = database.resolve(strict=True)
    mode = "rw" if apply else "ro"
    uri = f"{database.as_uri()}?mode={mode}"
    backup_path = None

    with closing(sqlite3.connect(uri, uri=True, timeout=30)) as conn, conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
        rows = conn.execute("""
            SELECT m.product_id, p.prescription_required, p.verification_source,
                   m.product_name LIKE 'DEMO %' AND m.price_source = 'DEMO'
                   AND i.inventory_source = 'SIMULATED'
                   AND p.verification_source IN ('SYNTHETIC DEMONSTRATION ONLY', 'UNVERIFIED DEMO DATA')
            FROM medicines m
            LEFT JOIN prescription_policies p USING (product_id)
            LEFT JOIN inventory i USING (product_id)
            ORDER BY m.product_id
        """).fetchall()
        required = sum(status == "TRUE" for _, status, _, _ in rows)
        optional = sum(status == "FALSE" for _, status, _, _ in rows)
        unknown = len(rows) - required - optional
        eligible = [row for row in rows if row[3] and row[1] in ("UNKNOWN", None)]
        random.Random(seed).shuffle(eligible)
        true_count = int(len(eligible) * ratio + 0.5)
        assignments = [
            (product_id, old, source, "TRUE" if index < true_count else "FALSE")
            for index, (product_id, old, source, _) in enumerate(eligible)
        ]

        if apply and assignments:
            backup_dir = database.parent / "backups"
            backup_dir.mkdir(exist_ok=True)
            stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S_%f")
            backup_path = backup_dir / f"before_demo_prescriptions_{stamp}.db"
            # The write reservation blocks competing writers while a separate reader makes the snapshot.
            with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as original:
                with closing(sqlite3.connect(backup_path)) as backup:
                    original.backup(backup)
                    if backup.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                        raise RuntimeError("The SQLite backup failed its integrity check.")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS demo_prescription_assignment_audit (
                    product_id INTEGER PRIMARY KEY REFERENCES medicines(product_id),
                    previous_status TEXT,
                    previous_source TEXT,
                    simulated_status TEXT NOT NULL,
                    seed INTEGER NOT NULL,
                    ratio REAL NOT NULL,
                    assigned_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.executemany("""
                INSERT INTO demo_prescription_assignment_audit
                    (product_id, previous_status, previous_source, simulated_status, seed, ratio)
                VALUES (?, ?, ?, ?, ?, ?)
            """, [(*assignment, seed, ratio) for assignment in assignments])
            conn.executemany("""
                UPDATE prescription_policies
                SET prescription_required = ?, verification_source = ?, last_verified = NULL
                WHERE product_id = ?
            """, [(status, SIMULATED_SOURCE, product_id) for product_id, _, _, status in assignments])

    return {
        "dry_run": not apply,
        "total_medicines": len(rows),
        "existing_required": required,
        "existing_non_prescription": optional,
        "unknown_before": unknown,
        "eligible_simulated": len(eligible),
        "planned_true": true_count,
        "planned_false": len(eligible) - true_count,
        "updated_true": true_count if apply else 0,
        "updated_false": len(eligible) - true_count if apply else 0,
        "remaining_unknown": unknown - len(eligible) if apply else unknown,
        "backup_location": str(backup_path) if backup_path else None,
    }


def main():
    parser = argparse.ArgumentParser(description="Assign synthetic prescription policies to explicitly marked demo medicines.")
    parser.add_argument("database", type=Path)
    parser.add_argument("--ratio", type=float, default=0.5)
    parser.add_argument("--seed", type=int, default=5)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    print(json.dumps(assign_demo_prescription_status(
        args.database, ratio=args.ratio, seed=args.seed, apply=args.apply
    ), indent=2))


if __name__ == "__main__":
    main()
