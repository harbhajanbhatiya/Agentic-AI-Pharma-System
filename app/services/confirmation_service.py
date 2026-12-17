import math
from time import time


from app.config import CONFIRMATION_TTL_SECONDS


EXPIRING_STAGES = frozenset({
    "SELECT_QUANTITY",
    "SELECT_STRENGTH",
    "SELECT_PRODUCT",
    "CONFIRM_PRODUCT",
    "CONFIRM_VOICE_ORDER",
    "CONFIRM_VOICE_CART_EDIT",
    "CONFIRM_CLEAR_CART",
    "ASK_CHECKOUT",
    "DELIVERY_SELECT", "DELIVERY_NEW", "DELIVERY_CONFIRM",
    "CHECKOUT_VALIDATED"
})


def confirmation_expired(
    pending,
    now=None
):

    if not pending:
        return False

    if pending.get("stage") not in EXPIRING_STAGES:
        return False

    if now is None:
        now = time()

    created_at = pending.get(
        "confirmation_created_at"
    )

    if (
        isinstance(created_at, bool)
        or not isinstance(created_at, (int, float))
        or not math.isfinite(created_at)
    ):
        return True

    age = now - created_at

    return (
        age < 0
        or age >= CONFIRMATION_TTL_SECONDS
    )


def stamp_confirmation(
    pending,
    previous_pending=None,
    now=None
):

    if not pending:
        return None

    result = dict(pending)

    if result.get("stage") not in EXPIRING_STAGES:

        result.pop(
            "confirmation_created_at",
            None
        )

        return result

    if previous_pending:

        previous = dict(previous_pending)
        current = dict(result)

        previous.pop(
            "confirmation_created_at",
            None
        )

        current.pop(
            "confirmation_created_at",
            None
        )

        if previous == current:

            result["confirmation_created_at"] = (
                previous_pending.get(
                    "confirmation_created_at"
                )
            )

            return result

    result["confirmation_created_at"] = (
        time() if now is None else now
    )

    return result