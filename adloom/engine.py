"""Deterministic media-response model, budget optimizer and unit economics.

The single source of truth for the numbers in AdLoom lives here.  The browser
never re-implements a second formula: it sends inputs to the local API and
renders the returned plan.

Response model (per active channel)::

    orders_i(S) = K_i * (1 - exp(-S / lambda_i))

``K_i`` (potential orders) and ``lambda_i`` (saturation scale) are calibrated so
that the curve passes through the user's baseline point:

    Q_i = clicks_i(base_budget) * cvr_i
    K_i = Q_i * (1 + headroom_i)
    lambda_i = base_budget_i / ln(1 + 1 / headroom_i)

At an unlimited budget the channel can reach ``K_i`` orders; ``Q_i`` is exactly
the modelled number of orders at the baseline budget.  Marginal gross profit per
yuan is ``margin * aov * K / lambda * exp(-S / lambda)`` and is strictly
decreasing.  The allocator maximises post-ad contribution profit
(``revenue * margin - spend``) subject to spending at most the total budget.
Because the curves are concave, the optimum is the water-filling solution where
active channels share the same marginal gross profit per yuan, unless the budget
is better left partly unspent.
"""

from __future__ import annotations

import math
import re
from typing import Any

from .errors import ValidationError, read_number, validation_summary

MODEL_VERSION = "saturation-v1"
MAX_CHANNELS = 30
CHANNEL_PALETTE = [
    "#FFB454",
    "#FF7E99",
    "#6EDCFF",
    "#B7A0FF",
    "#9FE7A8",
    "#F4E07A",
    "#FF9D6C",
    "#7BE0D2",
]

_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def _fail(errors: dict[str, str]) -> None:
    if errors:
        raise ValidationError(validation_summary(errors), errors)


def _normalise_channel(raw: Any, index: int, errors: dict[str, str]) -> dict[str, Any]:
    prefix = f"channels[{index}]"
    if not isinstance(raw, dict):
        errors[prefix] = "必须是对象"
        return {}

    active_raw = raw.get("active", True)
    if not isinstance(active_raw, bool):
        errors[f"{prefix}.active"] = "必须是 true 或 false"
        active_raw = True
    active = bool(active_raw)

    raw_id = raw.get("id")
    channel_id = str(raw_id).strip() if raw_id is not None else ""
    if not channel_id:
        channel_id = f"channel-{index + 1}"
    if len(channel_id) > 80:
        errors[f"{prefix}.id"] = "长度不能超过 80 个字符"
        channel_id = channel_id[:80]

    raw_name = raw.get("name")
    name = str(raw_name).strip() if raw_name is not None else ""
    if not name:
        name = channel_id
    name = name[:80]

    raw_color = raw.get("color")
    color = raw_color.strip() if isinstance(raw_color, str) else ""
    if not _HEX_COLOR.match(color):
        color = CHANNEL_PALETTE[index % len(CHANNEL_PALETTE)]

    cost_model_raw = raw.get("cost_model", "cpc")
    if cost_model_raw not in ("cpc", "cpm"):
        errors[f"{prefix}.cost_model"] = "必须是 cpc 或 cpm"
        cost_model_raw = "cpc"
    cost_model = str(cost_model_raw)

    normalized: dict[str, Any] = {
        "id": channel_id,
        "name": name,
        "color": color,
        "active": active,
        "cost_model": cost_model,
        "cost": 0.0,
        "ctr": None,
        "cvr": 0.0,
        "aov": 0.0,
        "margin": 0.0,
        "headroom": 0.0,
        "base_budget": 0.0,
    }

    if not active:
        # Disabled rows are kept in the response for display/export, but they do
        # not influence the model and are allowed to hold incomplete inputs.
        for field in ("cost", "ctr", "cvr", "aov", "margin", "headroom", "base_budget"):
            value = raw.get(field)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value)):
                normalized[field] = float(value)
        return normalized

    cost = read_number(raw.get("cost"), f"{prefix}.cost", errors, ge=1e-4, le=1e9)
    ctr: float | None = None
    if cost_model == "cpm":
        ctr = read_number(raw.get("ctr"), f"{prefix}.ctr", errors, ge=1e-6, le=1)
    cvr = read_number(raw.get("cvr"), f"{prefix}.cvr", errors, ge=1e-6, le=1)
    aov = read_number(raw.get("aov"), f"{prefix}.aov", errors, ge=0.01, le=1e9)
    margin = read_number(raw.get("margin"), f"{prefix}.margin", errors, gt=0, le=1)
    headroom = read_number(raw.get("headroom"), f"{prefix}.headroom", errors, ge=0.001, le=1000)
    base_budget = read_number(
        raw.get("base_budget"), f"{prefix}.base_budget", errors, gt=0, le=1e12
    )

    normalized.update(
        {
            "cost": cost if cost is not None else 0.0,
            "ctr": ctr,
            "cvr": cvr if cvr is not None else 0.0,
            "aov": aov if aov is not None else 0.0,
            "margin": margin if margin is not None else 0.0,
            "headroom": headroom if headroom is not None else 0.0,
            "base_budget": base_budget if base_budget is not None else 0.0,
        }
    )
    return normalized


def validate_plan(payload: Any) -> dict[str, Any]:
    """Validate and normalise an allocation request."""

    if not isinstance(payload, dict):
        raise ValidationError("请求体必须是 JSON 对象", {"body": "必须是对象"})
    errors: dict[str, str] = {}
    total_budget = read_number(
        payload.get("total_budget"), "total_budget", errors, ge=0, le=1e12
    )
    raw_channels = payload.get("channels")
    channels: list[dict[str, Any]] = []
    if not isinstance(raw_channels, list) or not raw_channels:
        errors["channels"] = "至少需要 1 个渠道"
    elif len(raw_channels) > MAX_CHANNELS:
        errors["channels"] = f"最多支持 {MAX_CHANNELS} 个渠道"
    else:
        for index, raw in enumerate(raw_channels):
            channels.append(_normalise_channel(raw, index, errors))
        seen: set[str] = set()
        for index, channel in enumerate(channels):
            channel_id = channel.get("id")
            if channel_id in seen:
                errors[f"channels[{index}].id"] = "渠道 id 不能重复"
            seen.add(channel_id)
        if channels and not any(channel.get("active") for channel in channels):
            errors["channels"] = "至少需要启用 1 个渠道"
    _fail(errors)

    scenario_name_raw = payload.get("scenario_name")
    scenario_name = (
        str(scenario_name_raw).strip()[:100]
        if isinstance(scenario_name_raw, str) and scenario_name_raw.strip()
        else "未命名投放方案"
    )
    return {
        "scenario_name": scenario_name,
        "total_budget": float(total_budget if total_budget is not None else 0.0),
        "channels": channels,
    }


def build_channel_model(channel: dict[str, Any]) -> dict[str, Any]:
    """Derive the calibrated response parameters for one active channel."""

    base_budget = float(channel["base_budget"])
    cvr = float(channel["cvr"])
    if channel["cost_model"] == "cpc":
        effective_cpc = float(channel["cost"])
        ctr = None
        base_clicks = base_budget / effective_cpc
        base_impressions = None
    else:
        ctr = float(channel["ctr"])
        effective_cpc = float(channel["cost"]) / (1000.0 * ctr)
        base_impressions = base_budget / float(channel["cost"]) * 1000.0
        base_clicks = base_impressions * ctr

    base_orders = base_clicks * cvr
    potential_orders = base_orders * (1.0 + float(channel["headroom"]))
    saturation_scale = base_budget / math.log1p(1.0 / float(channel["headroom"]))
    marginal_at_zero = (
        float(channel["margin"]) * float(channel["aov"]) * potential_orders / saturation_scale
    )
    return {
        "id": channel["id"],
        "name": channel["name"],
        "color": channel["color"],
        "active": True,
        "cost_model": channel["cost_model"],
        "cost": float(channel["cost"]),
        "ctr": ctr,
        "cvr": cvr,
        "aov": float(channel["aov"]),
        "margin": float(channel["margin"]),
        "headroom": float(channel["headroom"]),
        "base_budget": base_budget,
        "effective_cpc": effective_cpc,
        "base_clicks": base_clicks,
        "base_impressions": base_impressions,
        "base_orders": base_orders,
        "potential_orders": potential_orders,
        "saturation_scale": saturation_scale,
        "marginal_at_zero": marginal_at_zero,
    }


def metrics_at_spend(model: dict[str, Any], spend: float) -> dict[str, Any]:
    """Evaluate orders, financials and marginal returns at a spend level."""

    spend = max(0.0, float(spend))
    if spend <= 0.0:
        orders = 0.0
    else:
        orders = model["potential_orders"] * (-math.expm1(-spend / model["saturation_scale"]))
    clicks = orders / model["cvr"]
    impressions = clicks / model["ctr"] if model["ctr"] is not None else None
    revenue = orders * model["aov"]
    gross_profit = revenue * model["margin"]
    contribution_profit = gross_profit - spend
    roas = revenue / spend if spend > 0.0 else None
    roi = contribution_profit / spend if spend > 0.0 else None
    marginal_gross = model["marginal_at_zero"] * math.exp(-spend / model["saturation_scale"])
    marginal_roas = marginal_gross / model["margin"]
    return {
        "spend": spend,
        "orders": orders,
        "clicks": clicks,
        "impressions": impressions,
        "revenue": revenue,
        "gross_profit": gross_profit,
        "contribution_profit": contribution_profit,
        "roas": roas,
        "roi": roi,
        "cac": model["effective_cpc"] / model["cvr"],
        "marginal_gross_profit_per_yuan": marginal_gross,
        "marginal_roi": marginal_gross - 1.0,
        "marginal_roas": marginal_roas,
    }


def _empty_metrics() -> dict[str, Any]:
    return {
        "spend": 0.0,
        "orders": 0.0,
        "clicks": 0.0,
        "impressions": None,
        "revenue": 0.0,
        "gross_profit": 0.0,
        "contribution_profit": 0.0,
        "roas": None,
        "roi": None,
        "cac": None,
        "marginal_gross_profit_per_yuan": None,
        "marginal_roi": None,
        "marginal_roas": None,
    }


def _aggregate(
    models: list[dict[str, Any]], spends: dict[str, float]
) -> dict[str, Any]:
    """Aggregate per-channel metrics into scenario totals."""

    parts = [metrics_at_spend(model, spends.get(model["id"], 0.0)) for model in models]
    spend = sum(part["spend"] for part in parts)
    orders = sum(part["orders"] for part in parts)
    clicks = sum(part["clicks"] for part in parts)
    revenue = sum(part["revenue"] for part in parts)
    gross_profit = sum(part["gross_profit"] for part in parts)
    contribution_profit = sum(part["contribution_profit"] for part in parts)
    has_impressions = any(part["impressions"] is not None for part in parts)
    impressions = (
        sum(part["impressions"] or 0.0 for part in parts) if has_impressions else None
    )
    return {
        "spend": spend,
        "orders": orders,
        "clicks": clicks,
        "impressions": impressions,
        "revenue": revenue,
        "gross_profit": gross_profit,
        "contribution_profit": contribution_profit,
        "roas": revenue / spend if spend > 0.0 else None,
        "roi": contribution_profit / spend if spend > 0.0 else None,
        "cac": spend / orders if orders > 0.0 else None,
    }


def _equal_cents(models: list[dict[str, Any]], total_cents: int) -> dict[str, int]:
    count = len(models)
    quotient, remainder = divmod(total_cents, count)
    return {
        model["id"]: quotient + (1 if index < remainder else 0)
        for index, model in enumerate(models)
    }


def _proportional_cents(models: list[dict[str, Any]], total_cents: int) -> dict[str, int]:
    weights = [model["base_budget"] for model in models]
    weight_sum = sum(weights)
    raw = [total_cents * weight / weight_sum for weight in weights]
    cents = [int(math.floor(value)) for value in raw]
    remainder = total_cents - sum(cents)
    order = sorted(
        range(len(models)),
        key=lambda index: (-(raw[index] - cents[index]), index),
    )
    for offset in range(remainder):
        cents[order[offset % len(order)]] += 1
    return {model["id"]: cents[index] for index, model in enumerate(models)}


def _optimise(models: list[dict[str, Any]], total_cents: int) -> dict[str, Any]:
    """Solve the concave allocation problem, then round to whole cents.

    The unconstrained optimum equalises each channel's *net* marginal
    contribution (gross marginal minus ¥1 of spend) to zero.  If that would use
    more than the budget, a common gross-marginal shadow price is found by
    bisection.  Spending is never allowed to exceed the cap.
    """

    if total_cents <= 0:
        return {
            "cents": {model["id"]: 0 for model in models},
            "binding": False,
            "shadow_price_gross": None,
            "net_marginal_roi": None,
            "unconstrained_spend": 0.0,
            "reserve_cents": max(0, total_cents),
        }

    total_budget = total_cents / 100.0
    unconstrained: list[float] = []
    for model in models:
        at_zero = model["marginal_at_zero"]
        if at_zero > 1.0:
            spend = model["saturation_scale"] * math.log(at_zero)
            if not math.isfinite(spend) or spend < 0.0:
                spend = 0.0
        else:
            spend = 0.0
        unconstrained.append(spend)
    unconstrained_spend = sum(unconstrained)

    # A tiny absolute tolerance lets a cap equal to the unconstrained optimum be
    # treated as fully spent instead of reporting a few cents of rounding
    # reserve.  It is deliberately not relative to budget size.
    binding = unconstrained_spend >= total_budget - 1e-6
    if not binding:
        allocations = [int(math.floor(spend * 100.0 + 1e-12)) for spend in unconstrained]
        spent_cents = sum(allocations)
        spent_cents = min(spent_cents, total_cents)
        # Guard against an impossible negative reserve from floating noise.
        if spent_cents < 0:
            spent_cents = 0
            allocations = [0 for _ in models]
        return {
            "cents": {model["id"]: allocations[index] for index, model in enumerate(models)},
            "binding": False,
            "shadow_price_gross": 1.0,
            "net_marginal_roi": 0.0,
            "unconstrained_spend": unconstrained_spend,
            "reserve_cents": total_cents - spent_cents,
        }

    # Bisection on theta = common gross marginal profit per yuan at the optimum.
    # For theta in (0, max(A)), spend(theta) is continuous and decreasing.
    high = max(model["marginal_at_zero"] for model in models)
    low = 0.0
    if high <= 0.0:
        theta = 0.0
        raw = [0.0 for _ in models]
    else:
        for _ in range(120):
            mid = (low + high) / 2.0
            if mid <= 0.0:
                low = mid
                continue
            proposed = 0.0
            for model in models:
                at_zero = model["marginal_at_zero"]
                if at_zero > mid:
                    proposed += model["saturation_scale"] * math.log(at_zero / mid)
            if proposed > total_budget:
                low = mid  # need a higher marginal hurdle to spend less
            else:
                high = mid
            if high - low <= 1e-13 * max(1.0, high):
                break
        theta = (low + high) / 2.0
        raw = []
        for model in models:
            at_zero = model["marginal_at_zero"]
            raw.append(
                model["saturation_scale"] * math.log(at_zero / theta)
                if at_zero > theta
                else 0.0
            )

    raw_cents = [max(0.0, spend * 100.0) for spend in raw]
    floors = [int(math.floor(value)) for value in raw_cents]
    remaining = total_cents - sum(floors)
    if remaining > 0:
        # Largest-remainder rounding.  Deterministic tie-break: channel order.
        order = sorted(
            range(len(models)),
            key=lambda index: (-(raw_cents[index] - floors[index]), index),
        )
        for offset in range(remaining):
            floors[order[offset % len(order)]] += 1
    elif remaining < 0:
        # Extremely defensive fallback; bisection should make this unreachable.
        order = sorted(
            range(len(models)),
            key=lambda index: (raw_cents[index] - floors[index], -index),
        )
        for offset in range(-remaining):
            index = order[offset % len(order)]
            if floors[index] > 0:
                floors[index] -= 1

    return {
        "cents": {model["id"]: floors[index] for index, model in enumerate(models)},
        "binding": True,
        "shadow_price_gross": theta,
        "net_marginal_roi": theta - 1.0,
        "unconstrained_spend": unconstrained_spend,
        "reserve_cents": max(0, total_cents - sum(floors)),
    }


def _nice_ceiling(value: float) -> float:
    """Round up to a clean chart-axis maximum (1, 1.2, 1.5, 2, ... × 10^n)."""

    if not math.isfinite(value) or value <= 0.0:
        return 1.0
    exponent = 10.0 ** math.floor(math.log10(value))
    fraction = value / exponent
    for step in (1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0):
        if fraction <= step + 1e-12:
            return step * exponent
    return 10.0 * exponent


def _response_curve(
    model: dict[str, Any], *, base_budget: float, optimized_spend: float, equal_spend: float
) -> dict[str, Any]:
    axis_max = max(base_budget * 1.8, optimized_spend * 1.45, equal_spend * 1.35, 1.0)
    x_max = _nice_ceiling(axis_max)
    points = []
    for index in range(49):
        spend = x_max * index / 48.0
        orders = model["potential_orders"] * (-math.expm1(-spend / model["saturation_scale"]))
        points.append({"spend": spend, "orders": orders})
    return {"x_max": x_max, "points": points}


def _action(model: dict[str, Any] | None, base_budget: float, optimized_spend: float) -> dict[str, str]:
    if model is None:
        return {"code": "off", "label": "未启用"}
    if optimized_spend <= 0.004:
        if model["marginal_at_zero"] <= 1.0:
            return {"code": "cut", "label": "停投"}
        return {"code": "hold", "label": "暂缓"}
    delta = optimized_spend - base_budget
    tolerance = max(base_budget * 0.05, 100.0)
    if delta > tolerance:
        return {"code": "scale", "label": "加码"}
    if delta < -tolerance:
        return {"code": "trim", "label": "收缩"}
    return {"code": "hold", "label": "维持"}


def _action_note(model: dict[str, Any] | None, action: str, optimized_spend: float) -> str:
    if model is None:
        return "该渠道已停用，不参与本次优化。"
    if model["marginal_at_zero"] <= 1.0:
        return "从零开始，下一元投放的边际毛利也不足 ¥1，理性最优为不投放。"
    if optimized_spend <= 0.004:
        return "在总预算约束下，该渠道的边际回报排序靠后，本轮暂不分配。"
    if action == "scale":
        return "边际回报仍高于组合门槛，加码至与其他渠道接近。"
    if action == "trim":
        return "基准花费下边际回报偏低，收缩预算以抬升组合效率。"
    return "预算接近基准盘，暂不作为主要调整对象。"


def _comparison(optimized: dict[str, Any], baseline: dict[str, Any]) -> dict[str, Any]:
    def lift_pct(delta: float, base: float) -> float | None:
        return delta / base * 100.0 if base > 1e-12 else None

    gross_delta = optimized["gross_profit"] - baseline["gross_profit"]
    contribution_delta = optimized["contribution_profit"] - baseline["contribution_profit"]
    revenue_delta = optimized["revenue"] - baseline["revenue"]
    return {
        "same_budget": abs(optimized["spend"] - baseline["spend"]) < 0.005,
        "incremental_spend": optimized["spend"] - baseline["spend"],
        "incremental_revenue": revenue_delta,
        "incremental_gross_profit": gross_delta,
        "incremental_contribution_profit": contribution_delta,
        "revenue_lift_pct": lift_pct(revenue_delta, baseline["revenue"]),
        "gross_profit_lift_pct": lift_pct(gross_delta, baseline["gross_profit"]),
        "contribution_profit_lift_pct": (
            lift_pct(contribution_delta, baseline["contribution_profit"])
            if baseline["contribution_profit"] > 0.0
            else None
        ),
    }


def allocate_plan(payload: Any) -> dict[str, Any]:
    """Validate inputs and return the complete allocation plan."""

    scenario = validate_plan(payload)
    total_budget = scenario["total_budget"]
    total_cents = int(round(total_budget * 100.0))
    channels = scenario["channels"]
    models = [build_channel_model(ch) for ch in channels if ch["active"]]
    models_by_id = {model["id"]: model for model in models}

    # All derived values must stay finite for an extreme-but-valid input set.
    channel_index_by_id = {channel["id"]: index for index, channel in enumerate(channels)}
    for model in models:
        required = (
            model["potential_orders"],
            model["saturation_scale"],
            model["marginal_at_zero"],
            model["effective_cpc"],
        )
        if not all(math.isfinite(value) for value in required):
            index = channel_index_by_id[model["id"]]
            raise ValidationError(
                "输入组合导致数值溢出，请降低预算或调整成本/转化假设",
                {f"channels[{index}].base_budget": "数值过于极端"},
            )

    equal_cents = _equal_cents(models, total_cents)
    proportional_cents = _proportional_cents(models, total_cents)
    optimized = _optimise(models, total_cents)
    baseline_cents = {
        model["id"]: int(round(model["base_budget"] * 100.0)) for model in models
    }
    spend_maps_cents = {
        "baseline": baseline_cents,
        "equal": equal_cents,
        "proportional": proportional_cents,
        "optimized": optimized["cents"],
    }
    spend_maps = {
        name: {key: value / 100.0 for key, value in mapping.items()}
        for name, mapping in spend_maps_cents.items()
    }
    totals = {
        name: _aggregate(models, spend_map)
        for name, spend_map in spend_maps.items()
    }
    optimized_total = totals["optimized"]
    optimized_total["budget"] = total_budget
    optimized_total["reserve"] = optimized["reserve_cents"] / 100.0
    optimized_total["budget_binding"] = optimized["binding"]

    optimized_spend_by_id = spend_maps["optimized"]
    channel_outputs: list[dict[str, Any]] = []
    for channel in channels:
        model = models_by_id.get(channel["id"])
        if model is None:
            base_metrics = _empty_metrics()
            channel_outputs.append(
                {
                    "id": channel["id"],
                    "name": channel["name"],
                    "color": channel["color"],
                    "active": False,
                    "inputs": {
                        "cost_model": channel["cost_model"],
                        "cost": channel["cost"],
                        "ctr": channel["ctr"],
                        "cvr": channel["cvr"],
                        "aov": channel["aov"],
                        "margin": channel["margin"],
                        "headroom": channel["headroom"],
                        "base_budget": channel["base_budget"],
                    },
                    "assumptions": None,
                    "base": base_metrics,
                    "equal": _empty_metrics(),
                    "proportional": _empty_metrics(),
                    "optimized": {**_empty_metrics(), "share": 0.0, "share_of_spend": 0.0},
                    "delta": {"spend": 0.0, "orders": 0.0, "revenue": 0.0, "gross_profit": 0.0, "contribution_profit": 0.0},
                    "action": {"code": "off", "label": "未启用"},
                    "note": _action_note(None, "off", 0.0),
                    "curve": None,
                }
            )
            continue

        per_scenario = {
            "base": metrics_at_spend(model, spend_maps["baseline"][channel["id"]]),
            "equal": metrics_at_spend(model, spend_maps["equal"][channel["id"]]),
            "proportional": metrics_at_spend(model, spend_maps["proportional"][channel["id"]]),
            "optimized": metrics_at_spend(model, spend_maps["optimized"][channel["id"]]),
        }
        optimized_spend = optimized_spend_by_id[channel["id"]]
        optimized_metrics = dict(per_scenario["optimized"])
        optimized_metrics["share"] = (
            optimized_spend / total_budget if total_budget > 0.0 else 0.0
        )
        optimized_metrics["share_of_spend"] = (
            optimized_spend / optimized_total["spend"]
            if optimized_total["spend"] > 0.0
            else 0.0
        )
        per_scenario["optimized"] = optimized_metrics
        action = _action(model, model["base_budget"], optimized_spend)
        base_metrics = per_scenario["base"]
        channel_outputs.append(
            {
                "id": channel["id"],
                "name": channel["name"],
                "color": channel["color"],
                "active": True,
                "inputs": {
                    "cost_model": model["cost_model"],
                    "cost": model["cost"],
                    "ctr": model["ctr"],
                    "cvr": model["cvr"],
                    "aov": model["aov"],
                    "margin": model["margin"],
                    "headroom": model["headroom"],
                    "base_budget": model["base_budget"],
                },
                "assumptions": {
                    "effective_cpc": model["effective_cpc"],
                    "base_clicks": model["base_clicks"],
                    "base_impressions": model["base_impressions"],
                    "base_orders": model["base_orders"],
                    "potential_orders": model["potential_orders"],
                    "saturation_scale": model["saturation_scale"],
                    "marginal_at_zero": model["marginal_at_zero"],
                    "break_even_roas": 1.0 / model["margin"],
                    "break_even_cvr": model["effective_cpc"] / (model["aov"] * model["margin"]),
                    "max_cpc": model["aov"] * model["margin"] * model["cvr"],
                    "max_cpa": model["aov"] * model["margin"],
                },
                "base": base_metrics,
                "equal": per_scenario["equal"],
                "proportional": per_scenario["proportional"],
                "optimized": optimized_metrics,
                "delta": {
                    "spend": optimized_metrics["spend"] - base_metrics["spend"],
                    "orders": optimized_metrics["orders"] - base_metrics["orders"],
                    "revenue": optimized_metrics["revenue"] - base_metrics["revenue"],
                    "gross_profit": optimized_metrics["gross_profit"] - base_metrics["gross_profit"],
                    "contribution_profit": optimized_metrics["contribution_profit"] - base_metrics["contribution_profit"],
                },
                "action": action,
                "note": _action_note(model, action["code"], optimized_spend),
                "curve": _response_curve(
                    model,
                    base_budget=model["base_budget"],
                    optimized_spend=optimized_spend,
                    equal_spend=spend_maps["equal"][channel["id"]],
                ),
            }
        )

    warnings = _plan_warnings(scenario, models, optimized)
    plan = {
        "model_version": MODEL_VERSION,
        "scenario_name": scenario["scenario_name"],
        "total_budget": total_budget,
        "allocated_budget": optimized_total["spend"],
        "reserve_budget": optimized["reserve_cents"] / 100.0,
        "budget_binding": optimized["binding"],
        "sum_base_budget": sum(model["base_budget"] for model in models),
        "active_channels": len(models),
        "shadow_price": {
            "gross_marginal_per_yuan": optimized["shadow_price_gross"],
            "net_marginal_per_yuan": optimized["net_marginal_roi"],
            "binding": optimized["binding"],
        },
        "totals": totals,
        "comparisons": {
            "optimized_vs_equal": _comparison(totals["optimized"], totals["equal"]),
            "optimized_vs_proportional": _comparison(totals["optimized"], totals["proportional"]),
            "optimized_vs_baseline": _comparison(totals["optimized"], totals["baseline"]),
        },
        "channels": channel_outputs,
        "warnings": warnings,
        "assumptions_note": (
            "响应模型按基准预算点标定：订单(S)=K×(1−e^(−S/λ))；"
            "毛利=收入×毛利率；贡献利润=毛利−广告花费。"
        ),
    }
    return plan


def _plan_warnings(
    scenario: dict[str, Any],
    models: list[dict[str, Any]],
    optimized: dict[str, Any],
) -> list[dict[str, Any]]:
    warnings: list[dict[str, Any]] = []
    total_budget = scenario["total_budget"]
    sum_base = sum(model["base_budget"] for model in models)
    def add(code: str, severity: str, message: str, *, channel_id: str | None = None, title: str = "") -> None:
        warnings.append(
            {
                "code": code,
                "severity": severity,
                "title": title or code,
                "message": message,
                "channel_id": channel_id,
            }
        )

    if total_budget <= 0.0:
        add("ZERO_BUDGET", "info", "总预算为 ¥0，所有渠道均不投放；调高预算后优化器会重新排序。", title="总预算为零")
    elif sum_base > 0.0:
        if total_budget > sum_base * 2.0 + 1e-9:
            add(
                "BIG_BUDGET_EXPANSION",
                "warn",
                f"总预算 ¥{total_budget:,.0f} 是基准盘合计 ¥{sum_base:,.0f} 的 {total_budget / sum_base:.1f} 倍。"
                "响应曲线正在向基准点之外外推，预测不确定性会随倍数放大。",
                title="大幅扩量外推",
            )
        elif total_budget <= sum_base * 0.5 + 1e-9:
            add(
                "BIG_BUDGET_CUT",
                "warn",
                f"总预算较基准盘缩减 {(1.0 - total_budget / sum_base) * 100.0:.0f}%。模型假设缩减不会改变竞争环境、学习期成本或转化率，"
                "真实世界中的急刹车往往伴随效率波动。",
                title="预算大幅缩减",
            )
        elif abs(total_budget - sum_base) > 1.0:
            add(
                "BUDGET_DIFFERS_FROM_BASE",
                "info",
                f"总预算 ¥{total_budget:,.0f} 与基准盘合计 ¥{sum_base:,.0f} 不同（差 ¥{total_budget - sum_base:+,.0f}）。"
                "均分基线与比例基线已按新的总预算重新标定。",
                title="总预算 ≠ 基准盘合计",
            )

    for model in models:
        channel_id = model["id"]
        name = model["name"]
        margin = model["margin"]
        break_even_roas = 1.0 / margin
        base_spend = model["base_budget"]
        base_orders = model["potential_orders"] * (
            -math.expm1(-base_spend / model["saturation_scale"])
        )
        base_revenue = base_orders * model["aov"]
        base_gross = base_revenue * margin
        base_contribution = base_gross - base_spend
        base_roas_value = base_revenue / base_spend if base_spend > 0.0 else 0.0
        base_roi_value = base_contribution / base_spend if base_spend > 0.0 else 0.0
        if base_roas_value < break_even_roas - 1e-12:
            add(
                "BASE_BELOW_BREAKEVEN",
                "warn",
                f"「{name}」基准预算的预计 ROAS 为 {base_roas_value:.2f}×，低于盈亏平衡 {break_even_roas:.2f}×；"
                f"贡献利润 ¥{base_contribution:,.0f}，单均亏损 ¥{-base_contribution / base_orders:,.2f}。优化器会优先削减。"
                if base_orders > 0.0
                else f"「{name}」基准预算的预计 ROAS 为 {base_roas_value:.2f}×，低于盈亏平衡 {break_even_roas:.2f}×。",
                channel_id=channel_id,
                title="基准盘亏损",
            )
        elif 0.0 <= base_roi_value < 0.15:
            add(
                "THIN_BASE_BUFFER",
                "info",
                f"「{name}」基准预算下 ROI 仅 {base_roi_value * 100.0:.1f}%，利润缓冲较薄，成本或转化率的小幅波动即可翻转为亏损。",
                channel_id=channel_id,
                title="基准盘缓冲偏薄",
            )
        if model["marginal_at_zero"] <= 1.0 + 1e-12:
            add(
                "NO_POSITIVE_MARGIN",
                "danger",
                f"「{name}」即使从 ¥0 开始，下一元的边际毛利最高也只有 ¥{model['marginal_at_zero']:.2f}，低于 ¥1 的投放成本；"
                "当前假设下不应投放。请核对 AOV、毛利率与 CVR。",
                channel_id=channel_id,
                title="无正边际回报",
            )
        elif model["marginal_at_zero"] < 1.0 + 0.1:
            add(
                "THIN_MARGINAL_AT_ZERO",
                "info",
                f"「{name}」的初始边际毛利只有 ¥{model['marginal_at_zero']:.2f}/元，几乎没有容错空间。",
                channel_id=channel_id,
                title="初始边际偏薄",
            )
        if model["headroom"] < 0.25:
            add(
                "HIGHLY_SATURATED",
                "warn",
                f"「{name}」可拓展空间仅 {model['headroom']:.2f}×（潜在订单上限为基准的 {1.0 + model['headroom']:.2f}×），"
                "高度饱和，追加预算很快会被递减的边际回报吞掉；若实际并非如此，请调高该假设。",
                channel_id=channel_id,
                title="高度饱和假设",
            )
        if model["headroom"] > 20.0:
            add(
                "HIGH_HEADROOM_EXTRAPOLATION",
                "warn",
                f"「{name}」可拓展空间设为 {model['headroom']:.1f}×，曲线在很宽的预算区间接近线性；"
                "这相当于假设渠道几乎不饱和，高预算外推时请谨慎。",
                channel_id=channel_id,
                title="近线性外推风险",
            )
        if model["margin"] < 0.15:
            add(
                "THIN_MARGIN",
                "warn",
                f"「{name}」毛利率仅 {model['margin'] * 100.0:.1f}%，对买量成本极其敏感，请确认已计入履约、退货与支付手续费。",
                channel_id=channel_id,
                title="毛利率偏薄",
            )
        if model["cvr"] > 0.25:
            add(
                "HIGH_CVR_ASSUMPTION",
                "warn",
                f"「{name}」点击转化率设为 {model['cvr'] * 100.0:.1f}%，显著高于常见投放水平；请核对是否把点击后更浅的行为（如加购）计成了成交。",
                channel_id=channel_id,
                title="转化率假设偏高",
            )

    reserve = optimized["reserve_cents"] / 100.0
    if reserve >= 1.0 and total_budget > 0.0:
        add(
            "RESERVE_RETAINED",
            "info",
            f"优化方案保留 ¥{reserve:,.0f}（总预算的 {reserve / total_budget * 100.0:.1f}%）不投放："
            "所有获投渠道下一元的边际毛利都已低于 ¥1，继续加投只会稀释贡献利润。",
            title="保留未投放预算",
        )
    binding = optimized["binding"]
    if binding and total_budget > 0.0:
        add(
            "BUDGET_BINDING",
            "info",
            f"总预算已用尽，组合的边际门槛约为每 ¥1 花费换回 ¥{optimized['shadow_price_gross']:.2f} 毛利"
            f"（净回报 ¥{optimized['shadow_price_gross'] - 1.0:.2f}）。下一元预算应投向边际回报高于该门槛的渠道。",
            title="预算约束生效",
        )

    order = {"danger": 0, "warn": 1, "info": 2}
    warnings.sort(key=lambda item: order.get(item["severity"], 3))
    return warnings


def compute_unit_economics(payload: Any) -> dict[str, Any]:
    """Standalone unit economics consistent with the allocator's assumptions."""

    if not isinstance(payload, dict):
        raise ValidationError("请求体必须是 JSON 对象", {"body": "必须是对象"})
    errors: dict[str, str] = {}
    spend = read_number(payload.get("spend"), "spend", errors, ge=0, le=1e12)
    cost_model_raw = payload.get("cost_model", "cpc")
    if cost_model_raw not in ("cpc", "cpm"):
        errors["cost_model"] = "必须是 cpc 或 cpm"
        cost_model_raw = "cpc"
    cost_model = str(cost_model_raw)
    cost = read_number(payload.get("cost"), "cost", errors, ge=1e-4, le=1e9)
    ctr: float | None = None
    if cost_model == "cpm":
        ctr = read_number(payload.get("ctr"), "ctr", errors, ge=1e-6, le=1)
    cvr = read_number(payload.get("cvr"), "cvr", errors, ge=1e-6, le=1)
    aov = read_number(payload.get("aov"), "aov", errors, ge=0.01, le=1e9)
    margin = read_number(payload.get("margin"), "margin", errors, gt=0, le=1)
    _fail(errors)
    assert spend is not None and cost is not None and cvr is not None
    assert aov is not None and margin is not None

    if cost_model == "cpc":
        effective_cpc = cost
        impressions = None
    else:
        assert ctr is not None
        effective_cpc = cost / (1000.0 * ctr)
        impressions = spend / cost * 1000.0
    clicks = spend / effective_cpc
    orders = clicks * cvr
    revenue = orders * aov
    unit_gross_profit = aov * margin
    gross_profit = revenue * margin
    contribution_profit = gross_profit - spend
    roas = revenue / spend if spend > 0.0 else None
    roi = contribution_profit / spend if spend > 0.0 else None
    cac = effective_cpc / cvr
    cpa = cac
    break_even_roas = 1.0 / margin
    break_even_cvr = effective_cpc / unit_gross_profit
    max_cpc = unit_gross_profit * cvr
    max_cpa = unit_gross_profit
    max_cpm = unit_gross_profit * cvr * ctr * 1000.0 if ctr is not None else None
    profit_per_order = unit_gross_profit - cac
    status = "no_spend" if spend <= 0.0 else ("profitable" if contribution_profit > 0 else ("loss" if contribution_profit < 0 else "break_even"))

    curve_max = min(1.0, max(cvr * 2.0, break_even_cvr * 1.2, 0.05))
    curve_points = []
    for index in range(41):
        curve_cvr = curve_max * index / 40.0
        contribution = spend * (unit_gross_profit * curve_cvr / effective_cpc - 1.0)
        curve_points.append({"cvr": curve_cvr, "contribution_profit": contribution})

    warnings: list[dict[str, Any]] = []

    def add(code: str, severity: str, title: str, message: str) -> None:
        warnings.append({"code": code, "severity": severity, "title": title, "message": message})

    if spend <= 0.0:
        add("ZERO_SPEND", "info", "预算为零", "月预算为 ¥0，无法评估投放回报；保本边界仍按当前成本与毛利假设计算。")
    elif contribution_profit < 0.0:
        add(
            "LOSS_MAKING",
            "danger",
            "当前假设下亏损",
            f"单均毛利 ¥{unit_gross_profit:,.2f} 低于获客成本 ¥{cac:,.2f}（CAC）。ROI 为 {roi * 100.0:.1f}%，每投 ¥1 亏损 ¥{-roi:.2f}。"
            f"要把 ROI 拉回 0，CVR 需达到 {break_even_cvr * 100.0:.2f}%（当前 {cvr * 100.0:.2f}%），或把有效 CPC 压到 ¥{max_cpc:.2f} 以下。",
        )
    elif roi is not None and roi < 0.15:
        add(
            "THIN_BUFFER",
            "warn",
            "利润缓冲偏薄",
            f"ROI 仅 {roi * 100.0:.1f}%（每投 ¥1 赚回 ¥{roi:.2f} 净贡献）。CVR、CPC 或退货率的小幅波动就可能让单元经济转负。",
        )
    if break_even_cvr > 1.0:
        add(
            "BREAKEVEN_CVR_IMPOSSIBLE",
            "danger",
            "盈亏平衡 CVR 超过 100%",
            f"按当前有效 CPC ¥{effective_cpc:,.2f} 与单均毛利 ¥{unit_gross_profit:,.2f}，即使每次点击都成交也无法保本。"
            "需要大幅降低成本、提高客单价或毛利率。",
        )
    elif break_even_cvr > 0.25:
        add(
            "HIGH_BREAKEVEN_CVR",
            "warn",
            "保本所需 CVR 偏高",
            f"保本 CVR 为 {break_even_cvr * 100.0:.1f}%，通常只有强意向流量（如品牌词搜索）才可能达到；请确认流量意图与落地页能力。",
        )
    if cvr > 0.25:
        add(
            "HIGH_CVR_ASSUMPTION",
            "warn",
            "转化率假设偏高",
            f"当前点击转化率 {cvr * 100.0:.1f}% 高于常见投放水平，请核对成交口径与归因窗口。",
        )

    warnings.sort(key=lambda item: {"danger": 0, "warn": 1, "info": 2}.get(item["severity"], 3))
    return {
        "model_version": MODEL_VERSION,
        "inputs": {
            "spend": spend,
            "cost_model": cost_model,
            "cost": cost,
            "ctr": ctr,
            "cvr": cvr,
            "aov": aov,
            "margin": margin,
            "effective_cpc": effective_cpc,
        },
        "status": status,
        "spend": spend,
        "impressions": impressions,
        "clicks": clicks,
        "orders": orders,
        "revenue": revenue,
        "unit_gross_profit": unit_gross_profit,
        "gross_profit": gross_profit,
        "contribution_profit": contribution_profit,
        "roas": roas,
        "roi": roi,
        "cac": cac,
        "cpa": cpa,
        "profit_per_order": profit_per_order,
        "break_even_roas": break_even_roas,
        "break_even_cvr": break_even_cvr,
        "max_cpc": max_cpc,
        "max_cpa": max_cpa,
        "max_cpm": max_cpm,
        "cvr_curve": {
            "x_max": curve_max,
            "points": curve_points,
            "break_even_cvr": break_even_cvr if break_even_cvr <= 1.0 else None,
        },
        "warnings": warnings,
    }
