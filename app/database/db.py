import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[2]

DB_PATH = BASE_DIR / "data" / "pharmagent.db"


def get_connection():

    conn = sqlite3.connect(DB_PATH, timeout=15)

    conn.row_factory = sqlite3.Row

    conn.execute("PRAGMA foreign_keys = ON")

    return conn


def init_db():

    conn = get_connection()

    cursor = conn.cursor()

    # Medicines table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS medicines (
            product_id INTEGER PRIMARY KEY,
            product_name TEXT NOT NULL,
            pzn TEXT,
            price REAL,
            package_size TEXT,
            description TEXT
        )
    """)

    # Inventory table
        # Inventory table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS inventory (
            product_id INTEGER PRIMARY KEY,
            stock_quantity INTEGER CHECK (
                stock_quantity IS NULL OR stock_quantity >= 0
            ),
            inventory_source TEXT NOT NULL DEFAULT 'UNKNOWN'
                CHECK (
                    inventory_source IN ('UNKNOWN', 'SIMULATED', 'REAL')
                ),
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY(product_id) REFERENCES medicines(product_id)
        )
    """)

    # Migrate existing databases safely
    cursor.execute("PRAGMA table_info(inventory)")

    inventory_columns = [
        column["name"]
        for column in cursor.fetchall()
    ]

    if "inventory_source" not in inventory_columns:
        cursor.execute("""
            ALTER TABLE inventory
            ADD COLUMN inventory_source TEXT NOT NULL DEFAULT 'UNKNOWN'
        """)

    # Customer purchase history
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS purchase_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id TEXT,
            patient_age INTEGER,
            patient_gender TEXT,
            purchase_date TEXT,
            product_name TEXT,
            quantity INTEGER,
            total_price REAL,
            dosage_frequency TEXT,
            prescription_required TEXT
        )
    """)

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS prescription_policies (
        product_id INTEGER PRIMARY KEY,
        prescription_required TEXT NOT NULL DEFAULT 'UNKNOWN'
            CHECK (prescription_required IN ('TRUE', 'FALSE', 'UNKNOWN')),
        verification_source TEXT,
        last_verified TIMESTAMP,
        FOREIGN KEY (product_id) REFERENCES medicines(product_id)
        )
    """)

    # 1. Carts Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS carts (
            cart_id INTEGER PRIMARY KEY AUTOINCREMENT,
            customer_id TEXT NOT NULL,
            cart_name TEXT DEFAULT 'My Cart',
            status TEXT NOT NULL DEFAULT 'ACTIVE'
                CHECK (status IN ('ACTIVE', 'CHECKED_OUT', 'ABANDONED')),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 2. Cart Items Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS cart_items (
            cart_item_id INTEGER PRIMARY KEY AUTOINCREMENT,
            cart_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL CHECK (quantity > 0),
            added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY (cart_id) REFERENCES carts(cart_id),
            FOREIGN KEY (product_id) REFERENCES medicines(product_id),

            UNIQUE(cart_id, product_id)
        )
    """)

    # 3. Orders Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            order_id INTEGER PRIMARY KEY AUTOINCREMENT,
            cart_id INTEGER NOT NULL,
            customer_id TEXT NOT NULL,
            order_status TEXT NOT NULL DEFAULT 'PENDING',
            total_amount REAL DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY (cart_id) REFERENCES carts(cart_id)
        )
    """)

    # 4. Order Items Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS order_items (
            order_item_id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            product_name TEXT NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL,

            FOREIGN KEY (order_id) REFERENCES orders(order_id),
            FOREIGN KEY (product_id) REFERENCES medicines(product_id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS payment_transactions (
            payment_record_id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL,
            razorpay_order_id TEXT NOT NULL UNIQUE,
            razorpay_payment_id TEXT UNIQUE,
            amount INTEGER NOT NULL,
            currency TEXT NOT NULL DEFAULT 'INR',
            payment_status TEXT NOT NULL DEFAULT 'PENDING'
                CHECK (
                    payment_status IN (
                        'PENDING',
                        'SUCCESS',
                        'FAILED',
                        'REFUNDED'
                    )
                ),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY (order_id) REFERENCES orders(order_id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS customers (
            customer_id TEXT PRIMARY KEY,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            phone TEXT NOT NULL,
            address TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Add password_hash column to existing customer databases
    cursor.execute("PRAGMA table_info(customers)")

    customer_columns = [
        column["name"]
        for column in cursor.fetchall()
    ]

    if "password_hash" not in customer_columns:
        cursor.execute("""
            ALTER TABLE customers
            ADD COLUMN password_hash TEXT
        """)

    if "role" not in customer_columns:
        cursor.execute("""
            ALTER TABLE customers
            ADD COLUMN role TEXT NOT NULL DEFAULT 'CUSTOMER'
        """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS staff_registrations (
            customer_id TEXT PRIMARY KEY REFERENCES customers(customer_id),
            username TEXT UNIQUE COLLATE NOCASE,
            licence_number TEXT UNIQUE COLLATE NOCASE,
            qualification TEXT,
            status TEXT NOT NULL CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'DEACTIVATED')),
            reviewed_by TEXT REFERENCES customers(customer_id),
            reviewed_at TEXT
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS admin_invitations (
            token_hash TEXT PRIMARY KEY,
            email TEXT NOT NULL,
            created_by TEXT NOT NULL REFERENCES customers(customer_id),
            expires_at TEXT NOT NULL,
            used_at TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS staff_sessions (
            token_hash TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL REFERENCES customers(customer_id),
            expires_at TEXT NOT NULL
        )
    """)

    # Initialize the non-login order management identity.
    cursor.execute("""
        INSERT INTO customers (
            customer_id,
            full_name,
            email,
            phone,
            address,
            password_hash,
            role
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(customer_id) DO NOTHING
    """, (
        "SYSTEM_ORDER_AGENT",
        "System Order Management Agent",
        "system-order-agent@pharmagent.invalid",
        "0000000000",
        None,
        None,
        "SYSTEM"
    ))

    system_agent = cursor.execute("""
        SELECT role, password_hash
        FROM customers
        WHERE customer_id = ?
    """, ("SYSTEM_ORDER_AGENT",)).fetchone()

    if (
        system_agent["role"] != "SYSTEM"
        or system_agent["password_hash"] is not None
    ):
        conn.rollback()
        conn.close()

        raise RuntimeError(
            "Invalid system order agent identity."
        )

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS invoices (
            invoice_id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL UNIQUE,
            customer_id TEXT NOT NULL,
            invoice_number TEXT NOT NULL UNIQUE,
            pdf_path TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (order_id) REFERENCES orders(order_id),
            FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
        )
    """)

        # Medicine catalogue migration
    cursor.execute("PRAGMA table_info(medicines)")

    medicine_columns = {
        column["name"]
        for column in cursor.fetchall()
    }

    new_columns = {
        "brand_name": "TEXT",
        "generic_name": "TEXT",
        "active_ingredient": "TEXT",
        "strength": "TEXT",
        "dosage_form": "TEXT",
        "manufacturer": "TEXT",
        "category": "TEXT",
        "country": "TEXT DEFAULT 'IN'",
        "is_active": "INTEGER NOT NULL DEFAULT 1",
        "price_source": "TEXT DEFAULT 'UNVERIFIED'",
        "price_inr": "REAL",
        "price_verified_at": "TIMESTAMP"
    }

    for column_name, column_type in new_columns.items():
        if column_name not in medicine_columns:
            cursor.execute(
                f"ALTER TABLE medicines ADD COLUMN "
                f"{column_name} {column_type}"
            )

    # Medicine aliases for brand names and alternative searches
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS medicine_aliases (
            alias_id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL,
            alias TEXT NOT NULL,
            alias_type TEXT NOT NULL DEFAULT 'OTHER',
            FOREIGN KEY (product_id) REFERENCES medicines(product_id),
            UNIQUE(product_id, alias)
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_medicines_active
        ON medicines(is_active)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_medicine_aliases_alias
        ON medicine_aliases(alias COLLATE NOCASE)
    """)

        # Customer prescription submissions and pharmacist verification
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS prescription_submissions (
            submission_id INTEGER PRIMARY KEY AUTOINCREMENT,

            customer_id TEXT NOT NULL,
            product_id INTEGER NOT NULL,
            cart_id INTEGER,

            file_path TEXT NOT NULL,

            verification_status TEXT NOT NULL DEFAULT 'SUBMITTED'
                CHECK (
                    verification_status IN (
                        'SUBMITTED',
                        'UNDER_REVIEW',
                        'APPROVED',
                        'REJECTED'
                    )
                ),

            reviewed_by TEXT,
            review_notes TEXT,

            submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            reviewed_at TIMESTAMP,

            FOREIGN KEY (customer_id)
                REFERENCES customers(customer_id),

            FOREIGN KEY (product_id)
                REFERENCES medicines(product_id),

            FOREIGN KEY (cart_id)
                REFERENCES carts(cart_id)
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_prescription_customer
        ON prescription_submissions(customer_id)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_prescription_product
        ON prescription_submissions(product_id)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_prescription_status
        ON prescription_submissions(verification_status)
    """)


        # Agent cart action tracking and duplicate prevention
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS agent_cart_actions (
            action_id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL,
            cart_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL CHECK(quantity > 0),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,

            FOREIGN KEY (cart_id)
                REFERENCES carts(cart_id),

            FOREIGN KEY (product_id)
                REFERENCES medicines(product_id)
        )
    """)

    cursor.execute("""CREATE TABLE IF NOT EXISTS saved_delivery_addresses (
        address_id INTEGER PRIMARY KEY, customer_id TEXT NOT NULL REFERENCES customers(customer_id),
        label TEXT NOT NULL, address TEXT NOT NULL, UNIQUE(customer_id,address))""")
    if "is_default" not in {row[1] for row in cursor.execute("PRAGMA table_info(saved_delivery_addresses)")}:
        cursor.execute("ALTER TABLE saved_delivery_addresses ADD COLUMN is_default INTEGER NOT NULL DEFAULT 0")
    cursor.execute("""CREATE TABLE IF NOT EXISTS cart_delivery_addresses (
        cart_id INTEGER PRIMARY KEY REFERENCES carts(cart_id), customer_id TEXT NOT NULL REFERENCES customers(customer_id), address TEXT NOT NULL)""")
    if "delivery_address" not in {row[1] for row in cursor.execute("PRAGMA table_info(orders)")}:
        cursor.execute("ALTER TABLE orders ADD COLUMN delivery_address TEXT")
    from app.services.recovery_service import initialize_recovery
    from app.services.managed_backup_service import initialize_managed_backups
    from app.services.agent_trace_service import initialize_agent_traces
    from app.services.inventory_batch_service import initialize_batches
    from app.services.notification_service import initialize_notification_inbox
    from app.services.stock_alert_service import initialize_stock_alerts

    initialize_recovery(conn)
    initialize_managed_backups(conn)
    initialize_agent_traces(conn)
    initialize_batches(conn)
    initialize_notification_inbox(conn)
    initialize_stock_alerts(conn)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS restocking_control (
            singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
            enabled INTEGER NOT NULL CHECK (enabled IN (0, 1)),
            changed_by TEXT NOT NULL REFERENCES customers(customer_id),
            changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()

    conn.close()