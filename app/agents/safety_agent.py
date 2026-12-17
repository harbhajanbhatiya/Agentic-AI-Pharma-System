from app.services.agent_monitor import monitor_agent
from app.services.prescription_service import get_prescription_policy


@monitor_agent("PrescriptionAgent", "VALIDATE_PRESCRIPTION")
def run_safety_agent(
    product_id: int,
    product_name: str | None = None,
    active_ingredient: str | None = None,
    jurisdiction: str = "IN"
):
    """
    Deterministic prescription safety gate.

    AI research is supplementary.
    Only the verified database policy determines
    the prescription decision.
    """

    # 1. Retrieve existing verified database policy
    policy = get_prescription_policy(product_id)

    status = policy["prescription_required"]

    # 2. Determine decision using deterministic rules
    if status == "TRUE":
        decision = "PRESCRIPTION_REQUIRED"

    elif status == "FALSE":
        decision = "CLEARED_FOR_NEXT_CHECK"

    else:
        decision = "REVIEW_REQUIRED"

    result = {
        "product_id": product_id,
        "prescription_status": status,
        "decision": decision,
        "message": policy["message"],
        "intelligence_assessment": None
    }

    # 3. Run prescription intelligence when product details
    # are explicitly provided.
    if product_name:

        try:
            from app.agents.prescription_agent import (
                assess_prescription
            )

            from app.schemas.prescription import (
                PrescriptionRequest
            )

            request = PrescriptionRequest(
                product_id=product_id,
                product_name=product_name,
                active_ingredient=active_ingredient,
                jurisdiction=jurisdiction
            )

            assessment = assess_prescription(request)

            result["intelligence_assessment"] = (
                assessment.model_dump(mode="json")
            )

        except Exception as exc:

            result["intelligence_assessment"] = {
                "status": "RESEARCH_FAILED",
                "message": str(exc),
                "prescription_required": "UNKNOWN",
                "verification_status": "UNVERIFIED",
                "requires_human_review": True
            }

    return result