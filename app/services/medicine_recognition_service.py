"""Read-only catalogue suggestions for recognized medicine text."""

import re

from app.services.inventory_service import STRENGTH, lookup_medicine, normalize_name

UNITS = {
    "milligram": "mg", "milligrams": "mg",
    "microgram": "mcg", "micrograms": "mcg",
    "milliliter": "ml", "milliliters": "ml",
}
DIGITS = dict(zip("one two three four five six seven eight nine".split(), range(1, 10)))
SPOKEN_HUNDREDS = re.compile(
    r"\b(" + "|".join(DIGITS) + r") hundred (" + "|".join(UNITS) + r")\b", re.I
)


def normalize_spoken_strength(text):
    return SPOKEN_HUNDREDS.sub(
        lambda match: f"{DIGITS[match[1].lower()] * 100} {UNITS[match[2].lower()]}", text
    )


def recognize_medicine(text):
    normalized = normalize_name(text)
    result = lookup_medicine(text) if normalized else {"status": "NOT_FOUND", "candidates": []}
    candidates = result["candidates"]
    return {
        "original_input": text,
        "normalized_input": normalized,
        "strengths": [f"{value} {unit}" for value, unit in STRENGTH.findall(normalized)],
        "catalogue_status": result["status"],
        "best_candidate": candidates[0] if candidates else None,
        "alternatives": candidates[1:3],
        "requires_confirmation": True,
        "reason": "Review the catalogue suggestion against the original input." if candidates else
                  "No reliable catalogue candidate was found.",
    }
