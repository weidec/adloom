"""Experiment design and readout statistics for two-proportion A/B tests.

Only the Python standard library is used.  The normal distribution comes from
``statistics.NormalDist`` (quantiles) and ``math.erfc`` (upper-tail
probabilities).  All proportions are fractions (0.042 = 4.2%).
"""

from __future__ import annotations

import math
from statistics import NormalDist
from typing import Any

from .errors import ValidationError, read_number, validation_summary

_STD_NORMAL = NormalDist()
_SQRT_TWO = math.sqrt(2.0)


def normal_cdf(x: float) -> float:
    """Standard normal CDF via the complementary error function."""

    return 0.5 * math.erfc(-x / _SQRT_TWO)


def normal_quantile(probability: float) -> float:
    return _STD_NORMAL.inv_cdf(probability)


def _fail(errors: dict[str, str]) -> None:
    if errors:
        raise ValidationError(validation_summary(errors), errors)


def achieved_power_two_proportion(
    n_per_arm: int | float, p1: float, p2: float, alpha: float
) -> float:
    """Approximate two-sided power at a fixed per-arm sample size.

    Uses the pooled-null standard error for the critical value and the
    unpooled-alternative standard error for the non-centrality, matching the
    classic sample-size formula.  The second lower-tail term is tiny but kept
    for completeness.
    """

    if n_per_arm <= 0:
        return 0.0
    z_critical = normal_quantile(1.0 - alpha / 2.0)
    p_bar = (p1 + p2) / 2.0
    se_null = math.sqrt(2.0 * p_bar * (1.0 - p_bar) / n_per_arm)
    se_alt = math.sqrt(
        (p1 * (1.0 - p1) + p2 * (1.0 - p2)) / n_per_arm
    )
    if se_alt <= 0.0:
        return 0.0
    delta = abs(p2 - p1)
    upper = normal_cdf((delta - z_critical * se_null) / se_alt)
    lower = normal_cdf((-delta - z_critical * se_null) / se_alt)
    return min(1.0, max(0.0, upper + lower))


def sample_size_core(
    p1: float, mde_relative: float, alpha: float, power: float
) -> dict[str, Any]:
    """Classic two-proportion sample-size formula (two-sided, equal arms).

    n per arm = ceil( (z_{1-alpha/2} * sqrt(2*p_bar*(1-p_bar))
                       + z_power * sqrt(p1*(1-p1) + p2*(1-p2)))^2 / (p2-p1)^2 )
    """

    p2 = p1 * (1.0 + mde_relative)
    p_bar = (p1 + p2) / 2.0
    delta = p2 - p1
    z_alpha = normal_quantile(1.0 - alpha / 2.0)
    z_beta = normal_quantile(power)
    se_null = math.sqrt(2.0 * p_bar * (1.0 - p_bar))
    se_alt = math.sqrt(p1 * (1.0 - p1) + p2 * (1.0 - p2))
    numerator = z_alpha * se_null + z_beta * se_alt
    n_raw = (numerator / delta) ** 2
    n_per_arm = int(math.ceil(n_raw))
    achieved = achieved_power_two_proportion(n_per_arm, p1, p2, alpha)
    return {
        "p1": p1,
        "p2": p2,
        "p_bar": p_bar,
        "delta": delta,
        "z_alpha": z_alpha,
        "z_beta": z_beta,
        "n_per_arm_raw": n_raw,
        "n_per_arm": n_per_arm,
        "total_sample": n_per_arm * 2,
        "achieved_power": achieved,
    }


def _power_curve(
    p1: float, mde_relative: float, alpha: float, n_per_arm: int
) -> dict[str, Any]:
    p2_planned = p1 * (1.0 + mde_relative)
    hard_max = (0.995 - p1) / p1
    if hard_max <= mde_relative * 0.1 or not math.isfinite(hard_max):
        return {"points": [], "min_lift": mde_relative, "max_lift": mde_relative}
    low = max(mde_relative * 0.2, 0.0005)
    high = min(max(mde_relative * 2.5, mde_relative + 0.02), hard_max)
    if high <= low:
        low = max(0.0001, mde_relative * 0.5)
        high = max(mde_relative, hard_max)
    points = []
    for index in range(41):
        lift = low + (high - low) * index / 40.0
        target = p1 * (1.0 + lift)
        if target >= 1.0:
            continue
        points.append(
            {
                "relative_lift": lift,
                "target_rate": target,
                "power": achieved_power_two_proportion(n_per_arm, p1, target, alpha),
            }
        )
    return {"points": points, "min_lift": low, "max_lift": high, "planned_lift": mde_relative}


def plan_experiment(payload: Any) -> dict[str, Any]:
    """Validate planning inputs and return sample size, duration, and power curve."""

    if not isinstance(payload, dict):
        raise ValidationError("请求体必须是 JSON 对象", {"body": "必须是对象"})
    errors: dict[str, str] = {}
    baseline_rate = read_number(payload.get("baseline_rate"), "baseline_rate", errors, gt=1e-6, lt=1.0)
    mde_relative = read_number(payload.get("mde_relative"), "mde_relative", errors, ge=0.005, le=5.0)
    alpha = read_number(payload.get("alpha", 0.05), "alpha", errors, gt=0.0, lt=0.5)
    power = read_number(payload.get("power", 0.8), "power", errors, gt=0.5, lt=1.0)
    daily_traffic = read_number(payload.get("daily_traffic"), "daily_traffic", errors, ge=1.0, le=1e9)
    if (
        baseline_rate is not None
        and mde_relative is not None
        and baseline_rate * (1.0 + mde_relative) >= 1.0
    ):
        errors["mde_relative"] = "基线转化率 × (1 + 相对提升) 必须小于 100%"
    _fail(errors)
    assert baseline_rate is not None and mde_relative is not None
    assert alpha is not None and power is not None and daily_traffic is not None

    core = sample_size_core(baseline_rate, mde_relative, alpha, power)
    n_per_arm = core["n_per_arm"]
    total_sample = core["total_sample"]
    duration_raw = total_sample / daily_traffic
    duration_days = int(math.ceil(duration_raw))
    recommended_weeks = int(math.ceil(duration_days / 7.0))
    recommended_days = recommended_weeks * 7
    curve = _power_curve(baseline_rate, mde_relative, alpha, n_per_arm)

    warnings: list[dict[str, Any]] = []

    def add(code: str, severity: str, title: str, message: str) -> None:
        warnings.append({"code": code, "severity": severity, "title": title, "message": message})

    if baseline_rate <= 0.01:
        add(
            "LOW_BASELINE",
            "warn",
            "基线转化率偏低",
            "基线低于 1% 时，小样本正态近似容易失真，所需样本量也会迅速膨胀。"
            "可以考虑改用更接近转化的上游指标（如加购率）或在更长的周期内验证。",
        )
    elif baseline_rate > 0.5:
        add(
            "HIGH_BASELINE",
            "info",
            "基线转化率高于 50%",
            "高基线率下请确认随机分流单位（用户/会话）与指标定义是否正确；不要在同一会话内混用不同实验版本。",
        )
    if mde_relative < 0.05:
        add(
            "TINY_MDE",
            "info",
            "检测效应很小",
            f"相对提升 {mde_relative * 100.0:.1f}% 属于微小效应，样本量对假设非常敏感，也会显著拉长实验周期。"
            "请确认这个幅度在业务上足以覆盖实验成本。",
        )
    elif mde_relative > 1.0:
        add(
            "LARGE_MDE",
            "warn",
            "检测效应很大",
            f"要求检测 {mde_relative * 100.0:.0f}% 的相对提升并不常见，请复核基线转化率与预期收益是否匹配。",
        )
    if power < 0.8:
        add(
            "LOW_POWER_TARGET",
            "warn",
            "目标功效低于 80%",
            f"当前目标功效 {power * 100.0:.0f}%，意味着即使真实效应达到 MDE，也有 {(1.0 - power) * 100.0:.0f}% 的概率漏掉它。",
        )
    if duration_days > 90:
        add(
            "LONG_DURATION",
            "warn",
            "实验周期过长",
            f"按当前流量预计需要 {duration_days} 天。周期越长，季节、促销和新奇效应越可能污染结果；"
            "建议放大 MDE 或选择更高频的指标。",
        )
    if recommended_days > 90:
        add(
            "LONG_RECOMMENDED_DURATION",
            "info",
            "补齐自然周后仍超过 90 天",
            f"为覆盖完整自然周，建议运行 {recommended_days} 天。请预留足够流量或重新评估实验优先级。",
        )
    order = {"danger": 0, "warn": 1, "info": 2}
    warnings.sort(key=lambda item: order.get(item["severity"], 3))

    return {
        "model_version": "normal-approx-v1",
        "inputs": {
            "baseline_rate": baseline_rate,
            "mde_relative": mde_relative,
            "alpha": alpha,
            "power": power,
            "daily_traffic": daily_traffic,
        },
        "hypothesis": "two-sided",
        "allocation": "equal (1:1)",
        "baseline_rate": baseline_rate,
        "mde_relative": mde_relative,
        "mde_absolute": core["delta"],
        "target_rate": core["p2"],
        "alpha": alpha,
        "power": power,
        "z_alpha": core["z_alpha"],
        "z_beta": core["z_beta"],
        "n_per_arm_raw": core["n_per_arm_raw"],
        "n_per_arm": n_per_arm,
        "total_sample": total_sample,
        "daily_traffic": daily_traffic,
        "daily_traffic_per_arm": daily_traffic / 2.0,
        "duration_raw_days": duration_raw,
        "duration_days": duration_days,
        "recommended_days": recommended_days,
        "recommended_weeks": recommended_weeks,
        "power_at_planned_n": core["achieved_power"],
        "power_curve": curve,
        "warnings": warnings,
    }


def _read_count(
    group: Any,
    field: str,
    path: str,
    errors: dict[str, str],
    *,
    minimum: int,
    maximum: int | None = None,
) -> int | None:
    if not isinstance(group, dict):
        errors[path.rsplit(".", 1)[0]] = "必须是对象"
        return None
    value = read_number(group.get(field), path, errors, ge=minimum)
    if value is None:
        return None
    if not value.is_integer():
        errors[path] = "必须是整数"
        return None
    if maximum is not None and value > maximum:
        errors[path] = f"不能超过 {maximum}"
        return None
    return int(value)


def _two_proportion_test(
    n_control: int,
    x_control: int,
    n_variant: int,
    x_variant: int,
    alpha: float,
) -> dict[str, Any]:
    p_control = x_control / n_control
    p_variant = x_variant / n_variant
    diff = p_variant - p_control
    pooled = (x_control + x_variant) / (n_control + n_variant)
    se_pooled = math.sqrt(
        pooled * (1.0 - pooled) * (1.0 / n_control + 1.0 / n_variant)
    )
    if se_pooled <= 0.0:
        z_stat = 0.0
        p_value = 1.0
    else:
        z_stat = diff / se_pooled
        p_value = min(1.0, max(0.0, math.erfc(abs(z_stat) / _SQRT_TWO)))
    z_critical = normal_quantile(1.0 - alpha / 2.0)
    se_diff = math.sqrt(
        p_control * (1.0 - p_control) / n_control
        + p_variant * (1.0 - p_variant) / n_variant
    )
    ci_lower = max(-1.0, diff - z_critical * se_diff)
    ci_upper = min(1.0, diff + z_critical * se_diff)
    significant = p_value < alpha

    # Pearson chi-square for sample-ratio mismatch (df=1), equal expected split.
    total = n_control + n_variant
    expected = total / 2.0
    srm_chi2 = ((n_control - expected) ** 2 + (n_variant - expected) ** 2) / expected
    srm_p = math.erfc(math.sqrt(srm_chi2 / 2.0))
    return {
        "p_control": p_control,
        "p_variant": p_variant,
        "absolute_lift": diff,
        "relative_lift": diff / p_control if p_control > 0.0 else None,
        "pooled_rate": pooled,
        "se_pooled": se_pooled,
        "z_statistic": z_stat,
        "p_value": p_value,
        "significant": significant,
        "z_critical": z_critical,
        "confidence_level": 1.0 - alpha,
        "ci_lower": ci_lower,
        "ci_upper": ci_upper,
        "ci_method": "Wald, unpooled standard error",
        "srm": {
            "chi_square": srm_chi2,
            "p_value": srm_p,
            "alert": bool(srm_p < 0.001),
            "observed_control_share": n_control / total,
            "observed_variant_share": n_variant / total,
            "method": "Pearson chi-square, df=1, expected 50/50 split",
        },
    }


def analyze_experiment(payload: Any) -> dict[str, Any]:
    """Two-proportion z-test, confidence interval, and powered/underpowered state."""

    if not isinstance(payload, dict):
        raise ValidationError("请求体必须是 JSON 对象", {"body": "必须是对象"})
    errors: dict[str, str] = {}
    control = payload.get("control")
    variant = payload.get("variant")
    if not isinstance(control, dict):
        errors["control"] = "必须是包含 visitors 与 conversions 的对象"
    if not isinstance(variant, dict):
        errors["variant"] = "必须是包含 visitors 与 conversions 的对象"
    n_control = _read_count(control, "visitors", "control.visitors", errors, minimum=1)
    n_variant = _read_count(variant, "visitors", "variant.visitors", errors, minimum=1)
    x_control = _read_count(control, "conversions", "control.conversions", errors, minimum=0)
    x_variant = _read_count(variant, "conversions", "variant.conversions", errors, minimum=0)
    alpha = read_number(payload.get("alpha", 0.05), "alpha", errors, gt=0.0, lt=0.5)
    mde_relative = read_number(payload.get("mde_relative", 0.10), "mde_relative", errors, ge=0.005, le=5.0)
    power = read_number(payload.get("power", 0.8), "power", errors, gt=0.5, lt=1.0)
    if (
        n_control is not None
        and x_control is not None
        and x_control > n_control
    ):
        errors["control.conversions"] = f"不能超过对照组访客数 {n_control}"
    if (
        n_variant is not None
        and x_variant is not None
        and x_variant > n_variant
    ):
        errors["variant.conversions"] = f"不能超过变体组访客数 {n_variant}"
    _fail(errors)
    assert n_control is not None and n_variant is not None
    assert x_control is not None and x_variant is not None
    assert alpha is not None and mde_relative is not None and power is not None

    test = _two_proportion_test(n_control, x_control, n_variant, x_variant, alpha)
    p_control = test["p_control"]
    p_variant = test["p_variant"]
    significant = test["significant"]
    diff = test["absolute_lift"]
    target_rate = p_control * (1.0 + mde_relative)

    planning: dict[str, Any] | None = None
    underpowered = False
    if p_control > 0.0 and target_rate < 1.0:
        planning_core = sample_size_core(p_control, mde_relative, alpha, power)
        required = planning_core["n_per_arm"]
        min_arm_n = min(n_control, n_variant)
        underpowered = min_arm_n < required
        achieved_at_current = achieved_power_two_proportion(
            min_arm_n, p_control, target_rate, alpha
        )
        planning = {
            "planning_baseline_rate": p_control,
            "mde_relative": mde_relative,
            "mde_absolute": planning_core["delta"],
            "target_rate": target_rate,
            "alpha": alpha,
            "target_power": power,
            "required_n_per_arm": required,
            "required_total": planning_core["total_sample"],
            "observed_min_arm": min_arm_n,
            "observed_total": n_control + n_variant,
            "sample_progress": min(1.0, min_arm_n / required),
            "planned_sample_met": not underpowered,
            "achieved_power_for_planned_mde": achieved_at_current,
        }
    else:
        planning = None

    if significant:
        status = "significant"
        winner = "variant" if diff > 0 else "control" if diff < 0 else None
        if diff > 0:
            headline = "变体 B 显著胜出"
            state_message = (
                f"在 α={alpha:.2f} 的双侧检验下，变体组转化率显著高于对照组"
                f"（相对提升 {test['relative_lift'] * 100.0:.1f}%，p={test['p_value']:.4f}）。"
            )
        else:
            headline = "对照组 A 显著胜出"
            state_message = (
                f"在 α={alpha:.2f} 的双侧检验下，变体组转化率显著低于对照组"
                f"（相对变化 {test['relative_lift'] * 100.0:.1f}%，p={test['p_value']:.4f}）。"
            )
        if underpowered and planning is not None:
            state_message += (
                f" 但当前每组样本仍低于计划所需的 {planning['required_n_per_arm']:,}，"
                "请警惕早停/窥视偏差，建议复验后再全面放量。"
            )
    elif underpowered and planning is not None:
        status = "underpowered"
        winner = None
        headline = "数据不足，暂不能下结论"
        state_message = (
            f"样本不足：当前每组最少只有 {planning['observed_min_arm']:,} 位访客，"
            f"检测 {mde_relative * 100.0:.1f}% 的相对提升需要每组 {planning['required_n_per_arm']:,} 位"
            f"（目标功效 {power * 100.0:.0f}%）。目前功效仅约 {planning['achieved_power_for_planned_mde'] * 100.0:.0f}%，"
            "“未显著”不等于“没有效果”，请继续收集到计划样本量。"
        )
    else:
        status = "not_significant"
        winner = None
        headline = "未观察到显著差异"
        suffix = (
            "已达到计划样本量，"
            if planning is not None and planning["planned_sample_met"]
            else ""
        )
        state_message = (
            f"{suffix}在 α={alpha:.2f} 下尚未发现统计显著差异（p={test['p_value']:.4f}）。"
            "这不等于证明两者相同；若业务影响很大，可考虑扩大样本或重新评估 MDE。"
        )

    warnings: list[dict[str, Any]] = []

    def add(code: str, severity: str, title: str, message: str) -> None:
        warnings.append({"code": code, "severity": severity, "title": title, "message": message})

    if status == "underpowered" and planning is not None:
        add("UNDERPOWERED", "warn", "样本不足 · Underpowered", state_message)
    if significant and underpowered and planning is not None:
        add(
            "SIGNIFICANT_UNDERPLANNED",
            "warn",
            "已显著，但样本低于原计划",
            state_message,
        )
    # Normal approximation is shaky when any observed cell is small.
    small_cells = any(
        count < 5
        for count in (
            x_control,
            n_control - x_control,
            x_variant,
            n_variant - x_variant,
        )
    )
    if small_cells:
        add(
            "LOW_CELL_COUNTS",
            "warn",
            "正态近似可能不稳定",
            "至少一个组的成功或失败次数少于 5。两比例 z 检验与 Wald 置信区间此时可能不可靠，"
            "请考虑延长实验，或改用精确检验 / 重抽样方法。",
        )
    if p_control <= 0.0:
        add(
            "ZERO_CONTROL_RATE",
            "warn",
            "对照组零转化",
            "对照组转化率为 0%，相对提升没有定义。请先确认埋点与流量是否正常，并用绝对差或更长周期评估。",
        )
    if test["srm"]["alert"]:
        add(
            "SRM",
            "danger",
            "样本比例失衡（SRM）",
            f"分流比例与 50/50 显著不符（χ²={test['srm']['chi_square']:.2f}，p={test['srm']['p_value']:.4g}）。"
            "在解读转化率差异前，请先排查分流、埋点丢失或某个版本加载失败；SRM 下的显著性通常不可信。",
        )
    order = {"danger": 0, "warn": 1, "info": 2}
    warnings.sort(key=lambda item: order.get(item["severity"], 3))

    return {
        "model_version": "normal-approx-v1",
        "hypothesis": "two-sided",
        "inputs": {
            "alpha": alpha,
            "mde_relative": mde_relative,
            "power": power,
            "control": {"visitors": n_control, "conversions": x_control},
            "variant": {"visitors": n_variant, "conversions": x_variant},
        },
        "alpha": alpha,
        "control": {
            "visitors": n_control,
            "conversions": x_control,
            "rate": p_control,
        },
        "variant": {
            "visitors": n_variant,
            "conversions": x_variant,
            "rate": p_variant,
        },
        "pooled_rate": test["pooled_rate"],
        "absolute_lift": diff,
        "absolute_lift_pp": diff * 100.0,
        "relative_lift": test["relative_lift"],
        "relative_lift_pct": test["relative_lift"] * 100.0 if test["relative_lift"] is not None else None,
        "z_statistic": test["z_statistic"],
        "p_value": test["p_value"],
        "significant": significant,
        "winner": winner,
        "status": status,
        "headline": headline,
        "state_message": state_message,
        "z_critical": test["z_critical"],
        "confidence_level": test["confidence_level"],
        "ci_lower": test["ci_lower"],
        "ci_upper": test["ci_upper"],
        "ci_lower_pp": test["ci_lower"] * 100.0,
        "ci_upper_pp": test["ci_upper"] * 100.0,
        "ci_method": test["ci_method"],
        "planning": planning,
        "srm": test["srm"],
        "warnings": warnings,
    }
