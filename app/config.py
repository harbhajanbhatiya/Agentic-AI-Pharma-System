import os
from pathlib import Path
from urllib.parse import urlsplit
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[1]

# Load environment variables from project root
load_dotenv(BASE_DIR / ".env")

# Inventory operating mode
INVENTORY_MODE = os.getenv(
    "INVENTORY_MODE",
    "PRODUCTION"
).strip().upper()

# Validate configuration
if INVENTORY_MODE not in ("DEMO", "PRODUCTION"):
    raise ValueError(
        "INVENTORY_MODE must be DEMO or PRODUCTION."
    )


# Order management configuration

ORDER_MANAGEMENT_MODE = os.getenv(
    "ORDER_MANAGEMENT_MODE",
    "MANUAL"
).strip().upper()

ORDER_STAGE_INTERVAL = int(
    os.getenv("ORDER_STAGE_INTERVAL", "30")
)

if ORDER_MANAGEMENT_MODE not in (
    "MANUAL",
    "AUTOMATIC_DEMO"
):
    raise ValueError("Invalid ORDER_MANAGEMENT_MODE.")

if ORDER_STAGE_INTERVAL < 10:
    raise ValueError(
        "ORDER_STAGE_INTERVAL must be at least 10 seconds."
    )

if (
    ORDER_MANAGEMENT_MODE == "AUTOMATIC_DEMO"
    and INVENTORY_MODE != "DEMO"
):
    raise ValueError(
        "Automatic simulated delivery requires DEMO mode."
    )


# Inventory intelligence automation

INVENTORY_WORKER_ENABLED = (
    os.getenv(
        "INVENTORY_WORKER_ENABLED",
        "false"
    ).strip().lower() == "true"
)

AUTO_RESTOCK_ENABLED = (
    os.getenv(
        "AUTO_RESTOCK_ENABLED",
        "false"
    ).strip().lower() == "true"
)

INVENTORY_WORKER_INTERVAL = int(
    os.getenv("INVENTORY_WORKER_INTERVAL", "300")
)

if INVENTORY_WORKER_INTERVAL < 60:
    raise ValueError(
        "Inventory worker interval must be at least 60 seconds."
    )

if (
    INVENTORY_WORKER_ENABLED or AUTO_RESTOCK_ENABLED
) and INVENTORY_MODE != "DEMO":

    raise ValueError(
        "Inventory automation requires DEMO mode."
    )

if AUTO_RESTOCK_ENABLED and not INVENTORY_WORKER_ENABLED:

    raise ValueError(
        "Automatic restocking requires the inventory worker."
    )
# Bounded connectivity and recovery
OLLAMA_ENDPOINT = os.getenv("OLLAMA_ENDPOINT", "http://127.0.0.1:11434").rstrip("/")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2").strip()
OLLAMA_TIMEOUT = float(os.getenv("OLLAMA_TIMEOUT", "25"))
RECOVERY_INTERVAL = int(os.getenv("RECOVERY_INTERVAL", "15"))
RECOVERY_MAX_ATTEMPTS = int(os.getenv("RECOVERY_MAX_ATTEMPTS", "3"))

_ollama_url = urlsplit(OLLAMA_ENDPOINT)
if (_ollama_url.scheme not in {"http", "https"} or not _ollama_url.hostname
        or _ollama_url.username or _ollama_url.password or _ollama_url.query or _ollama_url.fragment):
    raise ValueError("OLLAMA_ENDPOINT must be an HTTP(S) service URL without credentials.")
if not OLLAMA_MODEL or not 1 <= OLLAMA_TIMEOUT <= 120:
    raise ValueError("Configure an Ollama model and a timeout between 1 and 120 seconds.")
if not 2 <= RECOVERY_INTERVAL <= 300 or not 1 <= RECOVERY_MAX_ATTEMPTS <= 10:
    raise ValueError("Recovery interval or maximum attempts is out of range.")

BACKUP_DIRECTORY = Path(os.getenv("BACKUP_DIRECTORY", str(BASE_DIR / "data" / "backups")))
BACKUP_RETENTION_DAYS = int(os.getenv("BACKUP_RETENTION_DAYS", "30"))
if not 1 <= BACKUP_RETENTION_DAYS <= 3650:
    raise ValueError("Backup retention must be between 1 and 3650 days.")

BACKUP_INTERVAL_HOURS = int(os.getenv("BACKUP_INTERVAL_HOURS", "0"))
if not 0 <= BACKUP_INTERVAL_HOURS <= 8760:
    raise ValueError("Backup interval must be between 0 and 8760 hours.")

FORECAST_METHOD = os.getenv("FORECAST_METHOD", "moving_average").strip().lower()
if FORECAST_METHOD not in {"moving_average", "weighted_moving_average"}:
    raise ValueError("Unsupported FORECAST_METHOD.")

PRESCRIPTION_OCR_BINARY = os.getenv("PRESCRIPTION_OCR_BINARY", "").strip()
PRESCRIPTION_OCR_TIMEOUT = int(os.getenv("PRESCRIPTION_OCR_TIMEOUT", "12"))
if not 1 <= PRESCRIPTION_OCR_TIMEOUT <= 60:
    raise ValueError("Prescription OCR timeout must be between 1 and 60 seconds.")

CONFIRMATION_TTL_SECONDS = int(os.getenv("CONFIRMATION_TTL_SECONDS", "300"))
SESSION_MAX_AGE_SECONDS = int(os.getenv("SESSION_MAX_AGE_SECONDS", "1209600"))
if not 30 <= CONFIRMATION_TTL_SECONDS <= 3600 or not 300 <= SESSION_MAX_AGE_SECONDS <= 2592000:
    raise ValueError("Conversation confirmation or session lifetime is outside its supported range.")
