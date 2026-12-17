DECISION_EXPLANATIONS = {
    "CLEARED_FOR_NEXT_CHECK": "The recorded policy permits the next validation step.",

    "AVAILABLE": (
        "The inventory check confirmed that the "
        "requested quantity is available."
    ),

    "INSUFFICIENT_STOCK": (
        "The requested quantity exceeds available inventory."
    ),

    "NOT_FOUND": (
        "No matching medicine was identified."
    ),

    "AMBIGUOUS": (
        "Multiple matching medicines were identified. "
        "Customer clarification is required."
    ),

    "UNKNOWN": (
        "The available information is insufficient "
        "to verify this decision."
    ),

    "HOLD": (
        "Further verification is required before "
        "the operation can proceed."
    ),

    "REVIEW_REQUIRED": (
        "The operation requires additional human review."
    ),

    "PRESCRIPTION_REQUIRED": (
        "A valid prescription must be verified "
        "before the medicine can be supplied."
    ),

    "ADDED_TO_CART": (
    "The conversation reached the cart interaction stage. "
    "This does not independently confirm a new cart addition."
),

"PAYMENT_READY": (
    "Checkout validation and customer confirmation "
    "allowed the payment initiation stage. "
    "Payment completion has not been established."
),

"INSUFFICIENT_DATA": (
    "There are insufficient verified historical "
    "observations to produce a reliable prediction."
),

"RECOMMENDATIONS_AVAILABLE": (
    "Eligible previous purchases were identified "
    "for personalized reorder suggestions."
),

    "RESTOCK_REQUIRED": (
        "Available inventory has reached "
        "the calculated replenishment threshold."
    ),

    "HEALTHY": (
        "Inventory is above the calculated "
        "replenishment threshold and forecast demand."
    ),

    "MONITOR": (
        "Inventory should be monitored for "
        "potential future shortages."
    ),

    "OUT_OF_STOCK": (
        "No inventory units are currently available."
    ),

    "LOW_CONFIDENCE": (
        "The available historical observations "
        "do not support autonomous execution."
    ),

    "APPLIED": (
        "The replenishment operation was applied."
    ),

    "ALREADY_APPLIED": (
        "The operation was previously completed. "
        "Duplicate execution was prevented."
    ),

    "DISABLED": (
        "The operation is disabled by system configuration."
    ),

    "COMPLETED": (
        "The agent reported that its execution cycle completed."
    ),

    "COMPLETED_WITH_ERRORS": (
        "The agent completed its cycle, "
        "but one or more operations encountered errors."
    ),

    "SUCCESS": (
        "The operation reported a successful outcome."
    ),

    "FAILED": (
        "The operation encountered an error."
    ),

    "SKIPPED": (
        "The operation was not executed."
    )
}

DECISION_EXPLANATIONS.update({

    "PREDICTIONS_AVAILABLE": (
        "Verified purchase history contains sufficient "
        "observations to estimate repurchase patterns."
    ),

    "CONFIRMATION_REQUIRED": (
        "The conversation is awaiting customer clarification "
        "or explicit confirmation before proceeding."
    ),

    "CHECKOUT_VALIDATED": (
        "Checkout validation completed and the workflow "
        "is awaiting payment confirmation."
    ),

    "RESPONSE_GENERATED": (
        "The supervisor returned a response. "
        "This does not independently verify a transaction."
    ),

    "SERVICE_UNAVAILABLE": (
        "The AI processing service was unavailable. "
        "The automated request could not be completed."
    ),

    "ORDER_PROGRESSED": (
    "The order successfully advanced to its next "
    "permitted lifecycle stage."
),

"ALREADY_UPDATED": (
    "The requested order status was already recorded. "
    "No additional transition was performed."
),

"NO_ACTION": (
    "No operation was performed during this execution."
),
})


def explain_decision(decision):

    if not isinstance(decision, str):

        return (
            "No verified decision explanation is available."
        )

    normalized = decision.strip().upper()

    return DECISION_EXPLANATIONS.get(
        normalized,
        "No verified decision explanation is available."
    )