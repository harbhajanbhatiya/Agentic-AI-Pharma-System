import math

from app.config import FORECAST_METHOD


def forecast_inventory(
    current_stock,
    daily_demand,
    lead_time_days=7,
    forecast_days=30,
    minimum_stock=5,
    method=None,
):

    method = FORECAST_METHOD if method is None else method
    if method not in {"moving_average", "weighted_moving_average"}:
        raise ValueError("Unsupported forecasting method.")
    if type(current_stock) is not int or current_stock < 0:
        raise ValueError("Invalid current stock.")

    for value in (
        lead_time_days,
        forecast_days,
        minimum_stock
    ):

        if type(value) is not int or value <= 0:
            raise ValueError("Invalid forecasting configuration.")

    if not daily_demand:

        return {
            "status": "INSUFFICIENT_DATA",
            "current_stock": current_stock,
            "average_daily_demand": None,
            "forecast_demand": None,
            "estimated_days_remaining": None,
            "reorder_point": minimum_stock,
            "suggested_restock_quantity": 0,
            "requires_review": current_stock <= minimum_stock,
            "confidence": "UNKNOWN"
        }

    if any(
        type(value) is not int or value < 0
        for value in daily_demand
    ):
        raise ValueError("Invalid demand observations.")

    observation_days = len(daily_demand)

    total_demand = sum(daily_demand)

    demand_days = sum(
        1 for value in daily_demand if value > 0
    )

    if method == "weighted_moving_average":
        weights = range(1, observation_days + 1)
        average_demand = sum(weight * demand for weight, demand in zip(weights, daily_demand)) / sum(weights)
    else:
        average_demand = total_demand / observation_days

    forecast_demand = math.ceil(
        average_demand * forecast_days
    )

    safety_stock = max(
        minimum_stock,
        math.ceil(
            average_demand * lead_time_days * 0.5
        )
    )

    reorder_point = (
        math.ceil(average_demand * lead_time_days)
        + safety_stock
    )

    target_stock = (
        forecast_demand
        + math.ceil(average_demand * lead_time_days)
        + safety_stock
    )

    days_remaining = (
        round(current_stock / average_demand, 2)
        if average_demand > 0
        else None
    )

    if observation_days >= 60 and demand_days >= 15:
        confidence = "HIGH"

    elif observation_days >= 30 and demand_days >= 5:
        confidence = "MEDIUM"

    else:
        confidence = "LOW"

    if current_stock == 0:
        status = "OUT_OF_STOCK"

    elif current_stock <= reorder_point:
        status = "RESTOCK_REQUIRED"

    elif current_stock < forecast_demand:
        status = "MONITOR"

    else:
        status = "HEALTHY"

    suggested_quantity = (
        max(0, target_stock - current_stock)
        if status in {
            "OUT_OF_STOCK",
            "RESTOCK_REQUIRED"
        }
        else 0
    )

    return {
        "status": status,
        "current_stock": current_stock,
        "observation_days": observation_days,
        "demand_days": demand_days,
        "total_observed_demand": total_demand,
        "average_daily_demand": round(average_demand, 4),
        "forecast_days": forecast_days,
        "forecast_demand": forecast_demand,
        "estimated_days_remaining": days_remaining,
        "lead_time_days": lead_time_days,
        "safety_stock": safety_stock,
        "reorder_point": reorder_point,
        "target_stock": target_stock,
        "suggested_restock_quantity": suggested_quantity,
        "confidence": confidence,
        "requires_review": confidence == "LOW",
        "forecast_method": (
            "WEIGHTED_DAILY_AVERAGE" if method == "weighted_moving_average" else "HISTORICAL_DAILY_AVERAGE"
        )
    }

def holdout_scores(observations, holdout_days=14):
    """Evaluate only across supplied observed days. Return MAE without fitting on the holdout."""
    if type(holdout_days) is not int or holdout_days < 1:
        raise ValueError("Holdout period must be a positive number of days.")
    if len(observations) <= holdout_days or any(type(day) is not int or day < 0 for day in observations):
        return None
    training = observations[:-holdout_days]
    holdout = observations[-holdout_days:]
    scores = {}
    for method in ("moving_average", "weighted_moving_average"):
        predicted = forecast_inventory(0, training, method=method)["average_daily_demand"]
        scores[method] = round(sum(abs(predicted - actual) for actual in holdout) / holdout_days, 4)
    return scores
