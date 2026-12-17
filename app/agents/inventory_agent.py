from app.services.agent_monitor import monitor_agent
from app.services.inventory_service import check_inventory
from app.schemas.inventory import (
    InventoryResult,
    InventoryBatchResult
)


@monitor_agent("InventoryAgent", "CHECK_INVENTORY")
def run_inventory_agent(medicine_name: str, quantity: int):
    """
    Check inventory for a single medicine.
    """

    if not medicine_name or not medicine_name.strip():
        raise ValueError("Medicine name cannot be empty.")

    if quantity <= 0:
        raise ValueError("Quantity must be greater than zero.")

    result = check_inventory(
        medicine_name=medicine_name,
        quantity=quantity
    )

    return InventoryResult(**result)


def run_inventory_agent_batch(items: list[dict]):
    """
    Check inventory for multiple medicines.
    Each item must contain:
    {
        "medicine": "Paracetamol",
        "quantity": 2
    }
    """

    if not items:
        raise ValueError("At least one medicine is required.")

    results = []

    for item in items:
        medicine_name = item.get("medicine")
        quantity = item.get("quantity")

        try:
            result = run_inventory_agent(
                medicine_name=medicine_name,
                quantity=quantity
            )

            results.append(result)

        except (ValueError, TypeError) as exc:
            raise ValueError(
                f"Invalid medicine request: {item}. Reason: {exc}"
            ) from exc

    successful_matches = sum(
        1 for result in results
        if result.status in ("AVAILABLE", "INSUFFICIENT_STOCK")
    )

    unresolved_items = len(results) - successful_matches

    return InventoryBatchResult(
        results=results,
        total_items=len(results),
        successful_matches=successful_matches,
        unresolved_items=unresolved_items
    )