from app.services.medicine_recognition_service import normalize_spoken_strength
import re

from app.schemas.order import MedicineItem, OrderExtraction


NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "twenty": 20
}


NUMBER_PATTERN = (
    r"(?:[1-9][0-9]{0,5}|"
    + "|".join(NUMBER_WORDS)
    + r")"
)


ORDER_PREFIX = re.compile(
    r"^(?:please\s+)?"
    r"(?:also\s+)?"
    r"(?:i\s+(?:also\s+)?"
    r"(?:want|need|would\s+like)"
    r"(?:\s+to\s+(?:buy|order|add))?"
    r"|add|order|buy|get\s+me)"
    r"\s+(?:also\s+)?",
    re.IGNORECASE
)


UNSAFE_PATTERN = re.compile(
    r"\b(?:"
    r"not|no|never|don't|dont|cannot|can't|"
    r"if|whether|unless|without|"
    r"maybe|might|could|should|"
    r"recommend|suggest|instead|"
    r"cancel|remove|replace|change|"
    r"allergic|allergy|safe|"
    r"fever|pain|headache|cough|cold|"
    r"for|but|or|except|only|"
    r"take|daily|every|dose"
    r")\b",
    re.IGNORECASE
)


ITEM_PATTERN = re.compile(
    rf"(?P<quantity>{NUMBER_PATTERN})\s+"
    r"(?P<medicine>DEMO\s+[A-Za-z]+"
    r"(?:\s+[A-Za-z]+)*?)"
    r"\s*,?\s+"
    r"(?P<dosage>[0-9]+(?:\.[0-9]+)?\s*"
    r"(?:mg|mcg|g|ml))"
    r"\s*,?\s*"
    r"(?P<unit>tablets?|capsules?)",
    re.IGNORECASE
)


def parse_quantity(value: str) -> int:

    value = value.casefold()

    if value.isdigit():
        return int(value)

    return NUMBER_WORDS[value]


def clarification_result(message: str):

    return OrderExtraction(
        items=[],
        needs_clarification=True,
        clarification_question=message
    )


def is_multi_item_request(text: str) -> bool:

    # Remove commas separating medicine names
    # from their numeric strengths.

    text = re.sub(
        r",\s*(?=\d+(?:\.\d+)?\s*"
        r"(?:mcg|mg|ml|g)\b)",
        " ",
        text,
        flags=re.IGNORECASE
    )

    return bool(
        re.search(
            r"\b(?:and|also|plus|और|आणि|aur|ani)\b"
            r"|[;&+]",
            text,
            flags=re.IGNORECASE
        )
        or re.search(
            rf",\s*{NUMBER_PATTERN}\s+",
            text,
            flags=re.IGNORECASE
        )
    )

def extract_explicit_order(
    text: str
) -> OrderExtraction | None:
    """
    Parse supported explicit DEMO medicine orders.

    None means the request requires the existing
    extraction workflow.

    This function never changes the cart.
    """

    text = re.sub(r"\s+", " ", text).strip()

    # Normalize punctuation introduced by speech transcription.
    text = re.sub(
        r"\b(mcg|mg|ml|g)\.\s*(?=tablets?\b|capsules?\b)",
        r"\1 ",
        text,
        flags=re.IGNORECASE
    )

    text = re.sub(
        r",\s*(?=and\b)",
        " ",
        text,
        flags=re.IGNORECASE
    )

    if "?" in text:
        return None

    text = text.rstrip(".!।॥").strip()

    prefix = ORDER_PREFIX.match(text)

    if prefix is None:
        return None

    if UNSAFE_PATTERN.search(text):
        return None

    body = text[prefix.end():].strip()


    # Restrict the deterministic fast path to
    # explicitly named synthetic DEMO products.

    if not re.search(r"\bdemo\b", body, re.IGNORECASE):
        return None

        # Handle a single explicit DEMO product
    # when the customer has not specified quantity.

    missing_quantity_match = re.fullmatch(
        r"(?P<medicine>DEMO\s+[A-Za-z]+"
        r"(?:\s+[A-Za-z]+)*?)"
        r"\s+"
        r"(?P<dosage>\d+(?:\.\d+)?\s*"
        r"(?:mcg|mg|ml|g))"
        r"\s+"
        r"(?P<unit>tablets?|capsules?)",
        body,
        flags=re.IGNORECASE
    )

    if missing_quantity_match:

        dosage = re.sub(
            r"(?<=\d)\s*(?=[A-Za-z])",
            " ",
            missing_quantity_match.group("dosage")
        ).lower()

        return OrderExtraction(
            items=[
                MedicineItem(
                    medicine=missing_quantity_match.group(
                        "medicine"
                    ),
                    dosage=dosage,
                    quantity=None,
                    unit=missing_quantity_match.group(
                        "unit"
                    ).lower()
                )
            ],
            needs_clarification=False,
            clarification_question=None
        )


        # Preserve incomplete single-medicine requests
    # when only the strength is missing.

    missing_strength_match = re.fullmatch(
        rf"(?P<quantity>{NUMBER_PATTERN})\s+"
        r"(?P<medicine>DEMO\s+[A-Za-z]+"
        r"(?:\s+[A-Za-z]+)*?)"
        r"\s+"
        r"(?P<unit>tablets?|capsules?)",
        body,
        flags=re.IGNORECASE
    )

    if (
        missing_strength_match
        and not is_multi_item_request(body)
    ):

        return OrderExtraction(
            items=[
                MedicineItem(
                    medicine=missing_strength_match.group(
                        "medicine"
                    ).strip(),
                    dosage=None,
                    quantity=parse_quantity(
                        missing_strength_match.group(
                            "quantity"
                        )
                    ),
                    unit=missing_strength_match.group(
                        "unit"
                    ).lower()
                )
            ],
            needs_clarification=False,
            clarification_question=None
        )



    parts = re.split(
        r"\s*,?\s+\band\b\s+"
        rf"|,\s*(?={NUMBER_PATTERN}\s+DEMO\b)",
        body,
        flags=re.IGNORECASE
    )

    items = []

    for part in parts:

        part = part.strip()

        match = ITEM_PATTERN.fullmatch(part)

        if match is None:

            return clarification_result(
                "Please specify each DEMO medicine "
                "with its quantity, strength and form. "
                "For example: two DEMO Paracetamol "
                "500 mg tablets."
            )

        medicine = match.group("medicine").strip()

        dosage = match.group("dosage").strip()

        dosage = re.sub(
            r"(?<=\d)\s*(?=[A-Za-z])",
            " ",
            dosage
        ).lower()

        quantity = parse_quantity(
            match.group("quantity")
        )

        unit = match.group("unit").lower()

        items.append(
            MedicineItem(
                medicine=medicine,
                dosage=dosage,
                quantity=quantity,
                unit=unit
            )
        )

    if not items:

        return clarification_result(
            "Please specify the medicines you want."
        )

    return OrderExtraction(
        items=items,
        needs_clarification=False,
        clarification_question=None
    )


def extract_simple_medicine_order(
    text: str
) -> OrderExtraction | None:

    text = re.sub(r"\s+", " ", text).strip()

    if "?" in text or UNSAFE_PATTERN.search(text):
        return None

    text = text.rstrip(".!।॥").strip()

    prefix = ORDER_PREFIX.match(text)

    if prefix is None:
        return None

    body = text[prefix.end():].strip()
    body = normalize_spoken_strength(re.sub(r"^some\s+", "", body, flags=re.IGNORECASE))

        # Normalize spoken strength units.
    body = re.sub(
        r"\bmilligrams?\b",
        "mg",
        body,
        flags=re.IGNORECASE
    )

    body = re.sub(
        r"\bmicrograms?\b",
        "mcg",
        body,
        flags=re.IGNORECASE
    )

    body = re.sub(
        r"\bmillilit(?:er|re)s?\b",
        "ml",
        body,
        flags=re.IGNORECASE
    )

    if is_multi_item_request(body):
        return None

    if re.search(r"\bdemo\b", body, re.IGNORECASE):
        return None

        # Preserve recognized brand variants as medicine names.
    brand_match = re.fullmatch(
        rf"(?:(?P<quantity>{NUMBER_PATTERN})\s+)?"
        r"(?P<medicine>dolo[\s-]*650)"
        r"(?:\s*mg)?"
        r"(?:\s+(?P<unit>tablets?))?",
        body,
        flags=re.IGNORECASE
    )

    if brand_match:

        quantity = brand_match.group("quantity")
        unit = brand_match.group("unit")

        return OrderExtraction(
            items=[
                MedicineItem(
                    medicine="Dolo 650",
                    quantity=(
                        parse_quantity(quantity)
                        if quantity else None
                    ),
                    dosage=None,
                    unit=unit.lower() if unit else None
                )
            ],
            needs_clarification=False,
            clarification_question=None
        )

    pattern = re.compile(
        rf"(?:(?P<quantity>{NUMBER_PATTERN})\s+)?"
        r"(?P<medicine>[A-Za-z][A-Za-z0-9-]*)"
        r"(?:\s+(?P<dosage>\d+(?:\.\d+)?\s*"
        r"(?:mcg|mg|ml|g)))?"
        r"(?:\s+(?P<unit>tablets?|capsules?|syrup|suspension|injections?|cream|ointment|drops))?",
        re.IGNORECASE
    )

    match = pattern.fullmatch(body)

    if match is None:
        return None

    medicine = match.group("medicine")
    quantity = match.group("quantity")
    dosage = match.group("dosage")
    unit = match.group("unit")

    if dosage:
        dosage = re.sub(
            r"(?<=\d)\s*(?=[A-Za-z])",
            " ",
            dosage
        ).lower()

    return OrderExtraction(
        items=[
            MedicineItem(
                medicine=medicine,
                quantity=(
                    parse_quantity(quantity)
                    if quantity else None
                ),
                dosage=dosage,
                unit=unit.lower() if unit else None
            )
        ],
        needs_clarification=False,
        clarification_question=None
    )



def extract_catalogue_batch(text: str) -> OrderExtraction | None:
    normalized = re.sub(r"\s+", " ", text).strip()
    prefix = ORDER_PREFIX.match(normalized)
    if not prefix or "?" in normalized or UNSAFE_PATTERN.search(normalized):
        return None
    parts = re.split(
        rf"\s*,?\s+(?:and|plus)\s+|,\s*(?={NUMBER_PATTERN}\s+)",
        normalized[prefix.end():], flags=re.IGNORECASE,
    )
    if not 2 <= len(parts) <= 10:
        return None
    items = []
    for part in parts:
        parsed = extract_simple_medicine_order("add " + part.strip())
        if not parsed or parsed.items[0].quantity is None:
            return None
        items.append(parsed.items[0])
    return OrderExtraction(items=items, needs_clarification=False, clarification_question=None)
