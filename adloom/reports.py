"""CSV and Markdown exports for an allocation plan.

Exports are generated server-side from the same validated engine response that
the UI renders, so a downloaded plan cannot drift from the on-screen numbers.
"""

from __future__ import annotations

import csv
import io
from typing import Any

SCENARIO_LABELS = {
    "baseline": "基准盘（当前预算）",
    "equal": "等额均分",
    "proportional": "按基准比例",
    "optimized": "AdLoom 优化",
}


def _m(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"


def _p(value: float | None) -> str:
    return "—" if value is None else f"{value * 100.0:.2f}%"


def _r(value: float | None) -> str:
    return "—" if value is None else f"{value:.2f}"


def _md(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def _severity_label(value: str) -> str:
    return {"danger": "严重", "warn": "警告", "info": "提示"}.get(value, value)


def _channel_cost_label(channel: dict[str, Any]) -> str:
    return "CPC" if channel["inputs"]["cost_model"] == "cpc" else "CPM"


def _channel_gross_marginal(channel: dict[str, Any]) -> float | None:
    if not channel.get("active"):
        return None
    return channel["optimized"]["marginal_gross_profit_per_yuan"]


def build_csv(plan: dict[str, Any]) -> str:
    """Return UTF-8 CSV with a BOM so Excel opens Chinese text correctly."""

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(["AdLoom 投放预算方案"])
    writer.writerow(["场景", plan["scenario_name"]])
    writer.writerow(["模型版本", plan["model_version"]])
    writer.writerow(["总预算(元)", _m(plan["total_budget"])])
    writer.writerow(["优化后花费(元)", _m(plan["allocated_budget"])])
    writer.writerow(["预留预算(元)", _m(plan["reserve_budget"])])
    writer.writerow(["基准盘合计(元)", _m(plan["sum_base_budget"])])
    writer.writerow(["启用渠道数", plan["active_channels"]])
    writer.writerow([])

    writer.writerow(["方案对照"])
    writer.writerow(["方案", "花费(元)", "订单", "收入(元)", "毛利(元)", "贡献利润(元)", "ROAS", "ROI", "CAC(元)"])
    for key in ("baseline", "equal", "proportional", "optimized"):
        totals = plan["totals"][key]
        writer.writerow(
            [
                SCENARIO_LABELS[key],
                _m(totals["spend"]),
                _m(totals["orders"]),
                _m(totals["revenue"]),
                _m(totals["gross_profit"]),
                _m(totals["contribution_profit"]),
                _r(totals["roas"]),
                _p(totals["roi"]),
                _m(totals["cac"]),
            ]
        )
    writer.writerow([])

    writer.writerow(["优化相对基线的增量"])
    writer.writerow(["对比", "花费差(元)", "增量收入(元)", "增量毛利(元)", "增量贡献利润(元)", "收入增幅", "毛利增幅", "是否同预算"])
    comparison_keys = (
        ("optimized_vs_equal", "对比等额均分"),
        ("optimized_vs_proportional", "对比按基准比例"),
        ("optimized_vs_baseline", "对比基准盘"),
    )
    for key, label in comparison_keys:
        comparison = plan["comparisons"][key]
        writer.writerow(
            [
                label,
                _m(comparison["incremental_spend"]),
                _m(comparison["incremental_revenue"]),
                _m(comparison["incremental_gross_profit"]),
                _m(comparison["incremental_contribution_profit"]),
                _p(comparison["revenue_lift_pct"] / 100.0 if comparison["revenue_lift_pct"] is not None else None),
                _p(comparison["gross_profit_lift_pct"] / 100.0 if comparison["gross_profit_lift_pct"] is not None else None),
                "是" if comparison["same_budget"] else "否",
            ]
        )
    writer.writerow([])

    writer.writerow(["渠道明细（优化方案）"])
    writer.writerow(
        [
            "渠道",
            "启用",
            "计价模型",
            "成本假设(元)",
            "CTR",
            "点击转化率",
            "客单价(元)",
            "毛利率",
            "可拓展空间(倍)",
            "基准月预算(元)",
            "优化预算(元)",
            "预算变动(元)",
            "预算占比",
            "预计订单",
            "预计收入(元)",
            "预计毛利(元)",
            "贡献利润(元)",
            "ROAS",
            "ROI",
            "CAC(元)",
            "边际毛利(元/元)",
            "边际净ROI",
            "动作",
            "说明",
        ]
    )
    for channel in plan["channels"]:
        inputs = channel["inputs"]
        optimized = channel["optimized"]
        assumptions = channel.get("assumptions") or {}
        active = bool(channel["active"])
        cost_decimals = f"{inputs['cost']:.4f}".rstrip("0").rstrip(".")
        writer.writerow(
            [
                channel["name"],
                "是" if active else "否",
                _channel_cost_label(channel),
                cost_decimals,
                _p(inputs.get("ctr")) if active and inputs["cost_model"] == "cpm" else "",
                _p(inputs["cvr"]) if active else "",
                _m(inputs["aov"]) if active else "",
                _p(inputs["margin"]) if active else "",
                f"{inputs['headroom']:g}" if active else "",
                _m(inputs["base_budget"]),
                _m(optimized["spend"]),
                _m(channel["delta"]["spend"]),
                _p(optimized.get("share")) if active else "",
                _m(optimized["orders"]),
                _m(optimized["revenue"]),
                _m(optimized["gross_profit"]),
                _m(optimized["contribution_profit"]),
                _r(optimized["roas"]),
                _p(optimized["roi"]),
                _m(optimized["cac"]),
                _m(optimized["marginal_gross_profit_per_yuan"]),
                _p(optimized["marginal_roi"]),
                channel["action"]["label"],
                channel["note"] if active else "",
            ]
        )
    totals = plan["totals"]["optimized"]
    writer.writerow(
        [
            "合计",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            "",
            _m(plan["sum_base_budget"]),
            _m(totals["spend"]),
            _m(totals["spend"] - plan["sum_base_budget"]),
            "100.00%" if totals["spend"] > 0 else "0.00%",
            _m(totals["orders"]),
            _m(totals["revenue"]),
            _m(totals["gross_profit"]),
            _m(totals["contribution_profit"]),
            _r(totals["roas"]),
            _p(totals["roi"]),
            _m(totals["cac"]),
            "",
            "",
            "",
            "",
        ]
    )
    writer.writerow([])

    writer.writerow(["风险与模型提示"])
    writer.writerow(["级别", "代码", "渠道", "标题", "说明"])
    names = {channel["id"]: channel["name"] for channel in plan["channels"]}
    for warning in plan["warnings"]:
        writer.writerow(
            [
                _severity_label(warning["severity"]),
                warning["code"],
                names.get(warning.get("channel_id"), ""),
                warning["title"],
                warning["message"],
            ]
        )
    writer.writerow([])
    writer.writerow(["模型口径"])
    writer.writerow(["响应模型", "orders(S) = K * (1 - exp(-S / lambda))，按基准预算点标定"])
    writer.writerow(["参数", "K = 基准订单 × (1 + 可拓展空间)；lambda = 基准预算 / ln(1 + 1 / 可拓展空间)"])
    writer.writerow(["利润口径", "毛利 = 收入 × 毛利率；贡献利润 = 毛利 − 广告花费；ROI = 贡献利润 / 广告花费"])
    writer.writerow(["边际口径", "边际毛利/元 = 毛利率 × 客单价 × d订单/d花费；边际净 ROI = 边际毛利/元 − 1"])
    writer.writerow(["优化目标", "在花费不超过总预算的约束下最大化广告后贡献利润；金额四舍五入到分"])
    writer.writerow(["提示", "演示数据为虚构；模型为确定性情景推演，不是保证或因果预测。"])
    return "\ufeff" + buffer.getvalue()


def build_markdown(plan: dict[str, Any]) -> str:
    """Return a compact, GitHub-friendly Markdown decision memo."""

    lines: list[str] = []
    lines.append("# AdLoom 投放预算方案")
    lines.append("")
    lines.append(f"> **场景：** {plan['scenario_name']}  ")
    lines.append(f"> **模型：** `{plan['model_version']}` · 金额单位：人民币元 · 本报告由本地确定性模型生成")
    lines.append("")
    lines.append("## 决策摘要")
    lines.append("")
    totals = plan["totals"]
    opt = totals["optimized"]
    lines.append(f"- 总预算 **¥{plan['total_budget']:,.2f}**；优化后计划花费 **¥{plan['allocated_budget']:,.2f}**，保留 **¥{plan['reserve_budget']:,.2f}** 不投放。")
    lines.append(
        f"- 优化后预计订单 **{opt['orders']:,.2f}**、收入 **¥{opt['revenue']:,.2f}**、毛利 **¥{opt['gross_profit']:,.2f}**、"
        f"广告后贡献利润 **¥{opt['contribution_profit']:,.2f}**，ROAS **{_r(opt['roas'])}×**，ROI **{_p(opt['roi'])}**。"
    )
    vs_equal = plan["comparisons"]["optimized_vs_equal"]
    vs_prop = plan["comparisons"]["optimized_vs_proportional"]
    lines.append(
        f"- 对比等额均分：增量收入 **¥{vs_equal['incremental_revenue']:,.2f}**、增量毛利 **¥{vs_equal['incremental_gross_profit']:,.2f}**、"
        f"增量贡献利润 **¥{vs_equal['incremental_contribution_profit']:,.2f}**（花费差 ¥{vs_equal['incremental_spend']:,.2f}）。"
    )
    lines.append(
        f"- 对比按基准比例：增量收入 **¥{vs_prop['incremental_revenue']:,.2f}**、增量毛利 **¥{vs_prop['incremental_gross_profit']:,.2f}**、"
        f"增量贡献利润 **¥{vs_prop['incremental_contribution_profit']:,.2f}**（花费差 ¥{vs_prop['incremental_spend']:,.2f}）。"
    )
    lines.append("")
    lines.append("## 方案对照")
    lines.append("")
    lines.append("| 方案 | 花费 | 预计订单 | 收入 | 毛利 | 贡献利润 | ROAS | ROI | CAC |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for key in ("baseline", "equal", "proportional", "optimized"):
        total = totals[key]
        lines.append(
            f"| {SCENARIO_LABELS[key]} | {_m(total['spend'])} | {_m(total['orders'])} | {_m(total['revenue'])} | "
            f"{_m(total['gross_profit'])} | {_m(total['contribution_profit'])} | {_r(total['roas'])} | {_p(total['roi'])} | {_m(total['cac'])} |"
        )
    lines.append("")
    lines.append("> 基准盘为各渠道当前基准预算之和；等额均分与按基准比例都按总预算重新标定。优化方案在花费不超过总预算的前提下最大化贡献利润，因此可能保留部分预算。")
    lines.append("")
    lines.append("## 渠道明细（优化方案）")
    lines.append("")
    lines.append("| 渠道 | 基准预算 | 优化预算 | 变动 | 订单 | 收入 | 毛利 | 贡献利润 | ROAS | 边际毛利/¥ | 边际净 ROI | 动作 |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |")
    for channel in plan["channels"]:
        if not channel["active"]:
            lines.append(
                f"| {_md(channel['name'])} | {_m(channel['inputs']['base_budget'])} | — | — | — | — | — | — | — | — | — | 未启用 |"
            )
            continue
        optimized = channel["optimized"]
        delta = channel["delta"]["spend"]
        lines.append(
            f"| {_md(channel['name'])} | {_m(channel['inputs']['base_budget'])} | {_m(optimized['spend'])} | {delta:+,.2f} | "
            f"{_m(optimized['orders'])} | {_m(optimized['revenue'])} | {_m(optimized['gross_profit'])} | {_m(optimized['contribution_profit'])} | "
            f"{_r(optimized['roas'])} | {_m(optimized['marginal_gross_profit_per_yuan'])} | {_p(optimized['marginal_roi'])} | {channel['action']['label']} |"
        )
    lines.append("")
    lines.append("### 渠道备注")
    lines.append("")
    for channel in plan["channels"]:
        if channel["active"]:
            inputs = channel["inputs"]
            model_label = _channel_cost_label(channel)
            lines.append(
                f"- **{_md(channel['name'])}**（{model_label}，可拓展空间 {inputs['headroom']:g}×）：{_md(channel['note'])}"
            )
    lines.append("")
    lines.append("## 风险与模型提示")
    lines.append("")
    if plan["warnings"]:
        for warning in plan["warnings"]:
            lines.append(
                f"- **[{_severity_label(warning['severity'])}] {_md(warning['title'])}** `{_md(warning['code'])}` — {_md(warning['message'])}"
            )
    else:
        lines.append("- 当前假设下没有触发模型提示；这不代表外部市场风险不存在。")
    lines.append("")
    lines.append("## 模型口径与限制")
    lines.append("")
    lines.append("- 响应模型：`orders(S) = K × (1 − e^(−S/λ))`，其中 `K = 基准订单 × (1 + 可拓展空间)`，`λ = 基准预算 ÷ ln(1 + 1 / 可拓展空间)`。曲线严格经过基准点并保持边际递减。")
    lines.append("- 优化目标：在 `Σ 花费 ≤ 总预算` 下最大化 `Σ(收入 × 毛利率 − 花费)`。可拓展空间之外是外推，不是保证。")
    lines.append("- 利润口径：毛利 = 收入 × 毛利率；贡献利润 = 毛利 − 广告花费；ROI = 贡献利润 ÷ 广告花费。")
    lines.append("- 边际毛利/¥ = 毛利率 × 客单价 × d订单/d花费；边际净 ROI = 边际毛利/¥ − 1。平均 ROI = 贡献利润 ÷ 广告花费。")
    lines.append("- 模型不考虑渠道间交叉归因、增量性、学习期、竞价环境变化、退款/履约差异、延迟转化与预算最低消耗门槛。演示数据为虚构。")
    lines.append("")
    return "\n".join(lines)


def generate_report(payload: dict[str, Any], report_format: str) -> str:
    """Build a report from an allocation request payload."""

    from .engine import allocate_plan

    plan = allocate_plan(payload)
    if report_format == "csv":
        return build_csv(plan)
    if report_format == "markdown":
        return build_markdown(plan)
    raise ValueError(f"unsupported report format: {report_format}")
