from app.services.inventory_batch_service import available_stock_expression
from difflib import SequenceMatcher
import os
import re
import sqlite3
import unicodedata

try:
    from rapidfuzz.fuzz import ratio as rapid_ratio
except ImportError:
    rapid_ratio = None
from pathlib import Path

from app.services.prescription_service import SIMULATED_POLICY_SOURCES, effective_prescription_status

BASE_DIR = Path(__file__).resolve().parents[2]
DB_PATH = BASE_DIR / "data" / "pharmagent.db"

MAX_CANDIDATES = 20
FUZZY_MIN_SCORE = int(os.getenv("MEDICINE_FUZZY_MIN_SCORE", "75"))
FUZZY_HIGH_SCORE = int(os.getenv("MEDICINE_FUZZY_HIGH_SCORE", "90"))
if not 75 <= FUZZY_MIN_SCORE <= FUZZY_HIGH_SCORE <= 100:
    raise ValueError("Medicine fuzzy scores must satisfy 75 <= minimum <= high <= 100.")

FORM_ALIASES = {
    "tablets": "tablet", "tablette": "tablet", "tabletten": "tablet",
    "capsules": "capsule", "kapsel": "capsule", "kapseln": "capsule",
    "sirup": "syrup", "injections": "injection",
}
FORMS = {"tablet", "capsule", "syrup", "suspension", "injection", "cream", "ointment", "drops"}
STRENGTH = re.compile(r"\b(\d+(?:\.\d+)?)\s*(mcg|mg|ml|iu|g|%)(?![a-z0-9])")


def normalize_name(name: str) -> str:
    name = unicodedata.normalize("NFKC", name).casefold()
    name = re.sub(r"(?<=[a-z])(?=\d)", " ", name)
    name = re.sub(r"(?<=\d)(?=(?:mcg|mg|ml|iu|g)\b)", " ", name)
    name = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", name)
    cleaned = "".join(c if c.isalnum() or unicodedata.category(c).startswith("M") or c in ".%" else " " for c in name)
    return " ".join(cleaned.split())


def _canonical(name):
    return " ".join(FORM_ALIASES.get(token, token) for token in normalize_name(name).split())


def _identity(name):
    return " ".join(
        token for token in STRENGTH.sub(" ", _canonical(name)).split()
        if token not in FORMS and token not in {"demo", "simulated"} and not token.isdigit()
    )


def _candidate(product, method, score=None):
    source = product.get("prescription_source")
    return {
        "product_id": product["product_id"],
        "product_name": product["product_name"],
        "match_method": method,
        "match_score": score,
        "prescription_source": source,
        "prescription_status": effective_prescription_status(product.get("prescription_status"), source),
        "is_simulated_policy": source in SIMULATED_POLICY_SOURCES,
        "stock_quantity": product.get("stock_quantity") if product.get("inventory_source") in {"REAL", "SIMULATED"} else None,
        "match_confidence": ("HIGH" if score >= FUZZY_HIGH_SCORE else "MODERATE") if score is not None else None,
        **{key: product.get(key) for key in (
            "brand_name", "generic_name", "strength", "dosage_form", "package_size",
            "price_inr", "active_ingredient",
        )},
    }


def _resolve_product(products, aliases, medicine_name):
    query = _canonical(medicine_name)
    requested_strengths = set(STRENGTH.findall(query))
    unqualified_numbers = set(re.findall(r"\b\d+(?:\.\d+)?\b", STRENGTH.sub(" ", query)))
    requested_forms = FORMS.intersection(query.split())
    identity = _identity(query)
    aliases_by_id = {}
    for row in aliases:
        alias = dict(row)
        if alias.get("alias_type") in (None, "VERIFIED", "BRAND", "GENERIC", "DEMO_BRAND"):
            aliases_by_id.setdefault(alias["product_id"], []).append(alias["alias"])

    ranked = {}
    fuzzy = []
    for row in products:
        product = dict(row)
        name = product["product_name"]
        canonical = _canonical(name)
        strengths = set(STRENGTH.findall(_canonical(product.get("strength") or name)))
        forms = FORMS.intersection(_canonical(product.get("dosage_form") or name).split())
        if requested_strengths and not requested_strengths.issubset(strengths):
            continue
        if unqualified_numbers and unqualified_numbers != {value for value, _ in strengths}:
            continue
        if requested_forms and not requested_forms.issubset(forms):
            continue

        verified = aliases_by_id.get(product["product_id"], [])
        fields = [product.get("brand_name"), product.get("generic_name")]
        ingredient = product.get("active_ingredient")
        identities = {_identity(value) for value in [name, *verified, *fields, ingredient] if value}
        if name.casefold() == medicine_name.strip().casefold():
            method = "EXACT"
        elif canonical == query:
            method = "NORMALIZED"
        elif identity and any(_identity(alias) == identity for alias in verified):
            method = "ALIAS"
        elif identity and any(_identity(field) == identity for field in fields if field):
            method = "CATALOGUE_NAME"
        elif identity and any(
            set(identity.split()).issubset(candidate.split())
            or (len(identity) >= 4 and candidate.startswith(identity))
            for candidate in identities
        ):
            method = "PARTIAL"
        else:
            comparison = [candidate for candidate in identities if len(candidate) >= 5]
            if len(identity) >= 5 and comparison:
                score = round(max(rapid_ratio(identity, candidate) if rapid_ratio else
                                  100 * SequenceMatcher(None, identity, candidate, autojunk=False).ratio()
                                  for candidate in comparison))
                if score >= FUZZY_MIN_SCORE:
                    fuzzy.append(_candidate(product, "FUZZY", score))
            continue
        ranked.setdefault(method, []).append(product)

    for method in ("EXACT", "NORMALIZED", "ALIAS", "CATALOGUE_NAME", "PARTIAL"):
        matches = ranked.get(method, [])
        if len(matches) == 1 and not unqualified_numbers:
            return matches[0], method, []
        if matches:
            return None, None, [_candidate(product, method) for product in matches[:MAX_CANDIDATES]]

    fuzzy.sort(key=lambda candidate: (-candidate["match_score"], candidate["product_id"]))
    return None, None, fuzzy[:MAX_CANDIDATES]


def _query_catalogue(medicine_name: str, quantity: int | None):

    if not medicine_name or not medicine_name.strip():
        raise ValueError("Medicine name cannot be empty.")

    if quantity is not None and quantity <= 0:
        raise ValueError("Quantity must be greater than zero.")

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    try:
        cursor = conn.cursor()

        saleable_stock = available_stock_expression(conn)
        cursor.execute(f"""
            SELECT
                m.product_id,
                m.product_name, m.brand_name, m.generic_name, m.active_ingredient, m.strength, m.dosage_form,
                m.package_size, m.price_inr, p.verification_source AS prescription_source,
                COALESCE(p.prescription_required, 'UNKNOWN') AS prescription_status,
                {saleable_stock} AS stock_quantity,
                COALESCE(i.inventory_source, 'UNKNOWN') AS inventory_source
            FROM medicines m
            LEFT JOIN inventory i
                ON m.product_id = i.product_id
            LEFT JOIN prescription_policies p ON p.product_id = m.product_id
            WHERE m.is_active = 1
            ORDER BY m.product_id
        """)

        products = cursor.fetchall()

        cursor.execute("""
            SELECT
                a.product_id,
                a.alias, a.alias_type
            FROM medicine_aliases a
            JOIN medicines m ON m.product_id = a.product_id
            WHERE m.is_active = 1
        """)

        aliases = cursor.fetchall()

        medicine, match_method, candidates = _resolve_product(
            products, aliases, medicine_name
        )

        if quantity is None:
            choices = [_candidate(medicine, match_method)] if medicine else candidates
            return {"status": "MATCHED" if medicine else ("CANDIDATES" if choices else "NOT_FOUND"),
                    "candidates": choices}

        if medicine is None:

            status = "AMBIGUOUS" if candidates else "NOT_FOUND"

            return {
                "product_id": None,
                "product_name": None,
                "requested_quantity": quantity,
                "available_quantity": None,
                "inventory_source": "UNKNOWN",
                "status": status,
                "message": (
                    "Please confirm the exact catalogue product."
                    if candidates
                    else "Medicine not found in catalog."
                ),
                "match_method": None,
                "candidates": candidates
            }

        stock = medicine["stock_quantity"]
        source = medicine["inventory_source"]

        base_result = {
            "product_id": medicine["product_id"],
            "product_name": medicine["product_name"],
            "requested_quantity": quantity,
            "available_quantity": None,
            "inventory_source": "UNKNOWN",
            "match_method": match_method,
            "candidates": []
        }

        if stock is None or stock < 0:
            return {
                **base_result,
                "status": "UNKNOWN",
                "message": "Stock information is unavailable or invalid."
            }

        if source not in ("REAL", "SIMULATED"):
            return {
                **base_result,
                "available_quantity": stock,
                "status": "UNKNOWN",
                "message": "Inventory source is not verified."
            }

        if stock >= quantity:
            status = "AVAILABLE"
            message = "Requested quantity is available."
        else:
            status = "INSUFFICIENT_STOCK"
            message = "Requested quantity exceeds available stock."

        return {
            **base_result,
            "available_quantity": stock,
            "inventory_source": source,
            "status": status,
            "message": message
        }

    except sqlite3.Error:
        return {
            "product_id": None,
            "product_name": None,
            "requested_quantity": quantity,
            "available_quantity": None,
            "inventory_source": "UNKNOWN",
            "status": "UNKNOWN",
            "message": "Inventory database is temporarily unavailable.",
            "match_method": None,
            "candidates": []
        }

    finally:
        conn.close()


def check_inventory(medicine_name: str, quantity: int):
    return _query_catalogue(medicine_name, quantity)


def lookup_medicine(medicine_name: str):
    return _query_catalogue(medicine_name, None)


def check_inventory_by_product_id(product_id: int, quantity: int):

    if product_id <= 0:
        raise ValueError("Product ID must be valid.")

    if quantity <= 0:
        raise ValueError("Quantity must be greater than zero.")

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    try:
        cursor = conn.cursor()

        saleable_stock = available_stock_expression(conn)
        cursor.execute(f"""
            SELECT
                m.product_id,
                m.product_name,
                {saleable_stock} AS stock_quantity,
                COALESCE(i.inventory_source, 'UNKNOWN') AS inventory_source
            FROM medicines m
            LEFT JOIN inventory i
                ON m.product_id = i.product_id
            WHERE m.product_id = ?
            AND m.is_active = 1
        """, (product_id,))

        medicine = cursor.fetchone()

        if medicine is None:
            return {
                "product_id": product_id,
                "product_name": None,
                "requested_quantity": quantity,
                "available_quantity": None,
                "inventory_source": "UNKNOWN",
                "status": "NOT_FOUND",
                "message": "Product not found or inactive."
            }

        stock = medicine["stock_quantity"]
        source = medicine["inventory_source"]

        base_result = {
            "product_id": medicine["product_id"],
            "product_name": medicine["product_name"],
            "requested_quantity": quantity,
            "available_quantity": stock,
            "inventory_source": source
        }

        if stock is None or stock < 0:
            return {
                **base_result,
                "status": "UNKNOWN",
                "message": "Stock information is unavailable or invalid."
            }

        if source not in ("REAL", "SIMULATED"):
            return {
                **base_result,
                "status": "UNKNOWN",
                "message": "Inventory source is not verified."
            }

        if stock >= quantity:
            return {
                **base_result,
                "status": "AVAILABLE",
                "message": "Requested quantity is available."
            }

        return {
            **base_result,
            "status": "INSUFFICIENT_STOCK",
            "message": "Requested quantity exceeds available stock."
        }

    except sqlite3.Error:
        return {
            "product_id": product_id,
            "product_name": None,
            "requested_quantity": quantity,
            "available_quantity": None,
            "inventory_source": "UNKNOWN",
            "status": "UNKNOWN",
            "message": "Inventory database is temporarily unavailable."
        }

    finally:
        conn.close()

def catalogue_prompt_terms():
    """Return a small, bounded glossary from active catalogue records."""
    from contextlib import closing

    try:
        with closing(sqlite3.connect(DB_PATH.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            return [row[0] for row in conn.execute("""
                SELECT DISTINCT TRIM(generic_name) FROM medicines
                WHERE is_active = 1 AND LENGTH(TRIM(generic_name)) BETWEEN 3 AND 30
                ORDER BY TRIM(generic_name) COLLATE NOCASE LIMIT 8
            """) if row[0].replace(" ", "").replace("-", "").isalpha()]
    except sqlite3.Error:
        return []
