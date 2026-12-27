from __future__ import annotations

import copy
import json
import math
import unittest

from adloom.demo import demo_payload
from adloom.engine import (
    allocate_plan,
    build_channel_model,
    compute_unit_economics,
    metrics_at_spend,
    validate_plan,
)
from adloom.errors import ValidationError


def make_channel(**overrides):
    channel = {
        "id": "base",
        "name": "测试渠道",
        "color": "#FFB454",
        "active": True,
        "cost_model": "cpc",
        "cost": 2.0,
        "ctr": None,
        "cvr": 0.05,
        "aov": 200,
        "margin": 0.5,
        "headroom": 3.0,
        "base_budget": 10000,
    }
    channel.update(overrides)
    return channel


def make_plan(channels, total_budget=20000):
    return allocate_plan({"scenario_name": "单测方案", "total_budget": total_budget, "channels": channels})


def warning_codes(plan):
    return {warning["code"] for warning in plan["warnings"]}


class ResponseModelTests(unittest.TestCase):
    def test_curve_passes_through_baseline_and_is_monotone_concave(self):
        channel = make_channel()
        model = build_channel_model(validate_plan({"total_budget": 10000, "channels": [channel]})["channels"][0])
        base = channel["base_budget"]
        self.assertAlmostEqual(
            metrics_at_spend(model, base)["orders"], model["base_orders"], places=9
        )
        self.assertAlmostEqual(
            model["potential_orders"], model["base_orders"] * (1 + channel["headroom"]), places=9
        )
        equal_step_spends = [base * 0.5 * i for i in range(7)]
        spends = equal_step_spends + [base * 100]
        orders = [metrics_at_spend(model, spend)["orders"] for spend in spends]
        marginals = [
            metrics_at_spend(model, spend)["marginal_gross_profit_per_yuan"] for spend in spends
        ]
        self.assertEqual(orders[0], 0.0)
        for left, right in zip(orders, orders[1:]):
            self.assertLess(left, right)
        for left, right in zip(marginals, marginals[1:]):
            self.assertGreater(left, right)
        equal_step_orders = orders[:len(equal_step_spends)]
        increments = [equal_step_orders[i + 1] - equal_step_orders[i] for i in range(len(equal_step_orders) - 1)]
        for left, right in zip(increments, increments[1:]):
            self.assertGreater(left, right)
        far_slope = (orders[-1] - orders[-2]) / (spends[-1] - spends[-2])
        last_step_slope = increments[-1] / (spends[1] - spends[0])
        self.assertLess(far_slope, last_step_slope)
        self.assertLess(orders[-1], model["potential_orders"])
        self.assertGreater(orders[-1], 0.99 * model["potential_orders"])
        self.assertLess(marginals[-1], marginals[0] * 0.01)

    def test_cpc_and_cpm_calibration(self):
        cpc_model = build_channel_model(make_channel(cost=2.5, cvr=0.04, base_budget=5000))
        self.assertAlmostEqual(cpc_model["effective_cpc"], 2.5)
        self.assertAlmostEqual(cpc_model["base_clicks"], 2000.0)
        self.assertAlmostEqual(cpc_model["base_orders"], 80.0)
        self.assertIsNone(cpc_model["base_impressions"])

        cpm_channel = make_channel(cost_model="cpm", cost=30.0, ctr=0.01, cvr=0.02, base_budget=10000)
        cpm_model = build_channel_model(cpm_channel)
        self.assertAlmostEqual(cpm_model["effective_cpc"], 3.0)
        self.assertAlmostEqual(cpm_model["base_impressions"], 10000 / 30.0 * 1000)
        self.assertAlmostEqual(cpm_model["base_clicks"], cpm_model["base_impressions"] * 0.01)
        self.assertAlmostEqual(cpm_model["base_orders"], cpm_model["base_clicks"] * 0.02)
        self.assertAlmostEqual(
            metrics_at_spend(cpm_model, 10000)["orders"], cpm_model["base_orders"], places=9
        )

    def test_marginal_roi_and_metrics_are_consistent(self):
        model = build_channel_model(make_channel())
        point = metrics_at_spend(model, 12000)
        self.assertAlmostEqual(point["gross_profit"], point["revenue"] * 0.5)
        self.assertAlmostEqual(point["contribution_profit"], point["gross_profit"] - 12000)
        self.assertAlmostEqual(point["roas"], point["revenue"] / 12000)
        self.assertAlmostEqual(point["roi"], point["contribution_profit"] / 12000)
        self.assertAlmostEqual(point["marginal_roi"], point["marginal_gross_profit_per_yuan"] - 1)
        self.assertAlmostEqual(
            point["marginal_roas"], point["marginal_gross_profit_per_yuan"] / model["margin"]
        )
        self.assertAlmostEqual(point["cac"], 2.0 / 0.05)
        self.assertAlmostEqual(point["clicks"], point["orders"] / 0.05)


class AllocatorTests(unittest.TestCase):
    def test_demo_case_known_optimum_and_improvement(self):
        demo = demo_payload()
        plan = allocate_plan({**demo["scenario"], "scenario_name": demo["scenario_name"]})
        optimized = plan["totals"]["optimized"]
        equal = plan["totals"]["equal"]
        proportional = plan["totals"]["proportional"]
        self.assertEqual(plan["active_channels"], 5)
        self.assertAlmostEqual(plan["allocated_budget"], 300000.0)
        self.assertAlmostEqual(plan["reserve_budget"], 0.0)
        self.assertTrue(plan["budget_binding"])
        self.assertAlmostEqual(optimized["contribution_profit"], 758984.58, places=2)
        self.assertAlmostEqual(optimized["orders"], 6971.758016, places=5)
        self.assertAlmostEqual(optimized["revenue"], 1712481.24164, places=2)
        self.assertAlmostEqual(equal["contribution_profit"], 557622.69, places=2)
        self.assertAlmostEqual(proportional["contribution_profit"], 539769.28, places=2)
        self.assertGreater(optimized["contribution_profit"], equal["contribution_profit"])
        self.assertGreater(optimized["gross_profit"], proportional["gross_profit"])
        self.assertGreater(plan["comparisons"]["optimized_vs_equal"]["incremental_gross_profit"], 0)
        self.assertGreater(plan["comparisons"]["optimized_vs_equal"]["incremental_revenue"], 0)
        expected_spend = {
            "douyin": 0.0,
            "xiaohongshu": 58118.37,
            "search": 167214.16,
            "feed": 0.0,
            "email": 74667.47,
        }
        for channel in plan["channels"]:
            self.assertAlmostEqual(channel["optimized"]["spend"], expected_spend[channel["id"]], places=2)
        self.assertAlmostEqual(plan["shadow_price"]["gross_marginal_per_yuan"], 1.7113956529, places=6)

    def test_optimizer_beats_equal_split_on_known_asymmetric_case(self):
        channels = [
            make_channel(id="high", name="高效率", cost=1.0, cvr=0.08, aov=200, margin=0.6, headroom=5.0, base_budget=10000),
            make_channel(id="low", name="低效率", cost=4.0, cvr=0.02, aov=150, margin=0.3, headroom=1.0, base_budget=10000),
        ]
        plan = make_plan(channels, total_budget=20000)
        optimized = plan["totals"]["optimized"]
        equal = plan["totals"]["equal"]
        self.assertAlmostEqual(optimized["spend"], 20000.0)
        self.assertAlmostEqual(optimized["contribution_profit"], 156000.0, places=2)
        self.assertAlmostEqual(equal["contribution_profit"], 78250.0, places=2)
        self.assertGreater(optimized["contribution_profit"], equal["contribution_profit"])
        self.assertAlmostEqual(
            plan["comparisons"]["optimized_vs_equal"]["incremental_gross_profit"],
            156000.0 - 78250.0,
            places=2,
        )
        by_id = {channel["id"]: channel for channel in plan["channels"]}
        self.assertAlmostEqual(by_id["high"]["optimized"]["spend"], 20000.0)
        self.assertAlmostEqual(by_id["low"]["optimized"]["spend"], 0.0)
        self.assertEqual(by_id["low"]["action"]["code"], "cut")

    def test_binding_optimum_equalises_marginal_gross_profit(self):
        demo = demo_payload()
        plan = allocate_plan(demo["scenario"])
        shadow = plan["shadow_price"]["gross_marginal_per_yuan"]
        funded = []
        for channel in plan["channels"]:
            if channel["optimized"]["spend"] > 0.005:
                funded.append(channel["optimized"]["marginal_gross_profit_per_yuan"])
                self.assertAlmostEqual(
                    channel["optimized"]["marginal_gross_profit_per_yuan"], shadow, places=4
                )
            else:
                self.assertLessEqual(channel["assumptions"]["marginal_at_zero"], shadow + 1e-9)
        self.assertGreater(len(funded), 1)
        self.assertLess(max(funded) - min(funded), 1e-3)
        self.assertAlmostEqual(shadow - 1.0, plan["shadow_price"]["net_marginal_per_yuan"])

    def test_allocator_respects_total_budget_to_the_cent(self):
        channels = [
            make_channel(id=f"c{i}", name=f"渠道 {i}", cost=1.5 + i * 0.4, cvr=0.04, headroom=2.0 + i, base_budget=7000)
            for i in range(3)
        ]
        plan = make_plan(channels, total_budget=12345.67)
        self.assertAlmostEqual(plan["totals"]["optimized"]["spend"], 12345.67, places=8)
        self.assertAlmostEqual(sum(c["optimized"]["spend"] for c in plan["channels"]), 12345.67, places=8)
        self.assertAlmostEqual(plan["allocated_budget"] + plan["reserve_budget"], 12345.67, places=8)
        for channel in plan["channels"]:
            cents = channel["optimized"]["spend"] * 100
            self.assertAlmostEqual(cents, round(cents), places=6)

        tiny = make_plan(channels, total_budget=0.05)
        self.assertAlmostEqual(tiny["allocated_budget"], 0.05, places=8)
        self.assertAlmostEqual(sum(c["optimized"]["spend"] for c in tiny["channels"]), 0.05, places=8)
        for channel in tiny["channels"]:
            self.assertIn(round(channel["optimized"]["spend"] * 100), (0, 1, 2, 3, 4, 5))

    def test_budget_not_binding_when_all_marginal_returns_below_hurdle(self):
        channel = make_channel(id="solo", name="独立渠道", cost=2.0, cvr=0.05, aov=200, margin=0.5, headroom=1.0, base_budget=10000)
        plan = make_plan([channel], total_budget=100000)
        self.assertFalse(plan["budget_binding"])
        self.assertAlmostEqual(plan["allocated_budget"], 17931.61, places=2)
        self.assertAlmostEqual(plan["reserve_budget"], 82068.39, places=2)
        self.assertAlmostEqual(plan["allocated_budget"] + plan["reserve_budget"], 100000.0, places=8)
        optimized_channel = plan["channels"][0]["optimized"]
        self.assertAlmostEqual(optimized_channel["marginal_gross_profit_per_yuan"], 1.0, places=4)
        codes = warning_codes(plan)
        self.assertIn("RESERVE_RETAINED", codes)
        self.assertNotIn("BUDGET_BINDING", codes)
        self.assertGreater(plan["totals"]["optimized"]["contribution_profit"], 0)

    def test_unprofitable_channel_gets_zero_and_budget_is_fully_reserved(self):
        channel = make_channel(cost=10.0, cvr=0.02, aov=100, margin=0.5, headroom=2.0)
        plan = make_plan([channel], total_budget=5000)
        self.assertFalse(plan["budget_binding"])
        self.assertEqual(plan["allocated_budget"], 0.0)
        self.assertEqual(plan["reserve_budget"], 5000.0)
        self.assertEqual(plan["totals"]["optimized"]["contribution_profit"], 0.0)
        self.assertEqual(plan["channels"][0]["action"]["code"], "cut")
        self.assertIn("NO_POSITIVE_MARGIN", warning_codes(plan))
        self.assertIn("RESERVE_RETAINED", warning_codes(plan))

    def test_zero_budget_and_zero_baseline_handling(self):
        plan = make_plan([make_channel()], total_budget=0)
        self.assertEqual(plan["allocated_budget"], 0.0)
        self.assertEqual(plan["reserve_budget"], 0.0)
        self.assertFalse(plan["budget_binding"])
        self.assertIsNone(plan["totals"]["optimized"]["roas"])
        self.assertEqual(plan["totals"]["optimized"]["contribution_profit"], 0.0)
        self.assertIsNone(plan["shadow_price"]["gross_marginal_per_yuan"])
        self.assertIn("ZERO_BUDGET", warning_codes(plan))
        self.assertEqual(plan["channels"][0]["action"]["code"], "hold")

    def test_equal_and_proportional_baselines_sum_to_budget(self):
        channels = [
            make_channel(id="a", name="A", base_budget=10000),
            make_channel(id="b", name="B", base_budget=20000, cost=2.5),
            make_channel(id="c", name="C", base_budget=30000, cost=3.0),
        ]
        plan = make_plan(channels, total_budget=30000)
        equal = [channel["equal"]["spend"] for channel in plan["channels"]]
        proportional = [channel["proportional"]["spend"] for channel in plan["channels"]]
        self.assertEqual(equal, [10000.0, 10000.0, 10000.0])
        self.assertEqual(proportional, [5000.0, 10000.0, 15000.0])
        self.assertAlmostEqual(plan["totals"]["baseline"]["spend"], 60000.0, places=8)
        for key in ("equal", "proportional", "optimized"):
            self.assertAlmostEqual(plan["totals"][key]["spend"], 30000.0, places=8)
        self.assertAlmostEqual(plan["sum_base_budget"], 60000.0)

        odd = make_plan(channels, total_budget=100.01)
        self.assertEqual([c["equal"]["spend"] for c in odd["channels"]], [33.34, 33.34, 33.33])
        self.assertAlmostEqual(sum(c["equal"]["spend"] for c in odd["channels"]), 100.01, places=8)
        self.assertAlmostEqual(sum(c["proportional"]["spend"] for c in odd["channels"]), 100.01, places=8)
        for channel in odd["channels"]:
            self.assertAlmostEqual(channel["proportional"]["spend"] * 100, round(channel["proportional"]["spend"] * 100), places=6)

    def test_plan_is_deterministic(self):
        demo = demo_payload()
        first = allocate_plan(demo["scenario"])
        second = allocate_plan(copy.deepcopy(demo["scenario"]))
        self.assertEqual(json.dumps(first, ensure_ascii=False, sort_keys=True), json.dumps(second, ensure_ascii=False, sort_keys=True))

    def test_inactive_channel_is_ignored_and_preserved(self):
        disabled = make_channel(id="off", name="停用渠道", active=False, cvr=-5, cost=-1, base_budget=-1)
        good = make_channel(id="on", name="启用渠道")
        plan = make_plan([disabled, good], total_budget=5000)
        self.assertEqual(plan["active_channels"], 1)
        self.assertAlmostEqual(plan["allocated_budget"], 5000.0)
        by_id = {channel["id"]: channel for channel in plan["channels"]}
        self.assertFalse(by_id["off"]["active"])
        self.assertEqual(by_id["off"]["optimized"]["spend"], 0.0)
        self.assertEqual(by_id["off"]["action"]["code"], "off")
        self.assertEqual(by_id["on"]["optimized"]["spend"], 5000.0)

    def test_validation_rejects_bad_inputs_with_field_errors(self):
        base = {"total_budget": 10000, "channels": [make_channel()]}
        cases = [
            ("total negative", {**base, "total_budget": -1}, "total_budget"),
            ("no channels", {**base, "channels": []}, "channels"),
            ("zero cost", {**base, "channels": [make_channel(cost=0)]}, "channels[0].cost"),
            ("cvr over one", {**base, "channels": [make_channel(cvr=1.2)]}, "channels[0].cvr"),
            ("missing ctr", {**base, "channels": [make_channel(cost_model="cpm", ctr=None)]}, "channels[0].ctr"),
            ("zero headroom", {**base, "channels": [make_channel(headroom=0)]}, "channels[0].headroom"),
            ("zero margin", {**base, "channels": [make_channel(margin=0)]}, "channels[0].margin"),
            ("boolean number", {**base, "channels": [make_channel(aov=True)]}, "channels[0].aov"),
            ("duplicate ids", {**base, "channels": [make_channel(), make_channel()]}, "channels[1].id"),
            ("all inactive", {**base, "channels": [make_channel(active=False)]}, "channels"),
        ]
        for name, payload, expected_field in cases:
            with self.subTest(name=name):
                with self.assertRaises(ValidationError) as ctx:
                    allocate_plan(payload)
                self.assertIn(expected_field, ctx.exception.fields)
                self.assertTrue(ctx.exception.message)
        with self.assertRaises(ValidationError) as ctx:
            allocate_plan([1, 2, 3])
        self.assertIn("body", ctx.exception.fields)

    def test_model_warnings_cover_consistency_risks(self):
        demo = demo_payload()
        base_codes = warning_codes(allocate_plan(demo["scenario"]))
        self.assertTrue({"NO_POSITIVE_MARGIN", "BASE_BELOW_BREAKEVEN", "BUDGET_BINDING"}.issubset(base_codes))

        expanded = copy.deepcopy(demo["scenario"])
        expanded["total_budget"] = 1200000
        expanded_codes = warning_codes(allocate_plan(expanded))
        self.assertIn("BIG_BUDGET_EXPANSION", expanded_codes)

        cut = copy.deepcopy(demo["scenario"])
        cut["total_budget"] = 100000
        cut_codes = warning_codes(allocate_plan(cut))
        self.assertIn("BIG_BUDGET_CUT", cut_codes)

        risky = copy.deepcopy(demo["scenario"])
        risky["channels"][0]["headroom"] = 0.1
        risky["channels"][1]["headroom"] = 25
        risky["channels"][0]["cvr"] = 0.3
        risky["channels"][0]["margin"] = 0.1
        risky_codes = warning_codes(allocate_plan(risky))
        self.assertIn("HIGHLY_SATURATED", risky_codes)
        self.assertIn("HIGH_HEADROOM_EXTRAPOLATION", risky_codes)
        self.assertIn("HIGH_CVR_ASSUMPTION", risky_codes)
        self.assertIn("THIN_MARGIN", risky_codes)


class UnitEconomicsTests(unittest.TestCase):
    def test_known_cpc_case(self):
        result = compute_unit_economics({
            "spend": 60000, "cost_model": "cpc", "cost": 3.1,
            "cvr": 0.028, "aov": 340, "margin": 0.62,
        })
        self.assertEqual(result["status"], "profitable")
        self.assertAlmostEqual(result["clicks"], 60000 / 3.1, places=7)
        self.assertAlmostEqual(result["orders"], 60000 / 3.1 * 0.028, places=7)
        self.assertAlmostEqual(result["revenue"], 184258.064516, places=4)
        self.assertAlmostEqual(result["gross_profit"], 114240.0, places=6)
        self.assertAlmostEqual(result["contribution_profit"], 54240.0, places=6)
        self.assertAlmostEqual(result["roas"], 3.070967742, places=6)
        self.assertAlmostEqual(result["roi"], 0.904, places=9)
        self.assertAlmostEqual(result["cac"], 3.1 / 0.028, places=7)
        self.assertAlmostEqual(result["break_even_roas"], 1 / 0.62, places=9)
        self.assertAlmostEqual(result["break_even_cvr"], 3.1 / (340 * 0.62), places=9)
        self.assertAlmostEqual(result["max_cpc"], 340 * 0.62 * 0.028, places=9)
        self.assertAlmostEqual(result["max_cpa"], 340 * 0.62, places=9)
        self.assertAlmostEqual(result["profit_per_order"], 340 * 0.62 - 3.1 / 0.028, places=7)
        self.assertIsNone(result["max_cpm"])
        self.assertEqual(result["warnings"], [])
        self.assertAlmostEqual(result["inputs"]["effective_cpc"], 3.1)
        self.assertEqual(len(result["cvr_curve"]["points"]), 41)

    def test_break_even_cvr_produces_zero_contribution(self):
        aov, margin, cost = 100.0, 0.5, 2.0
        break_even_cvr = cost / (aov * margin)
        self.assertAlmostEqual(break_even_cvr, 0.04)
        result = compute_unit_economics({
            "spend": 10000, "cost_model": "cpc", "cost": cost,
            "cvr": break_even_cvr, "aov": aov, "margin": margin,
        })
        self.assertAlmostEqual(result["break_even_cvr"], 0.04, places=12)
        self.assertAlmostEqual(result["contribution_profit"], 0.0, places=7)
        self.assertAlmostEqual(result["roi"], 0.0, places=9)
        self.assertAlmostEqual(result["profit_per_order"], 0.0, places=9)
        self.assertAlmostEqual(result["max_cpc"], 2.0, places=9)
        self.assertAlmostEqual(result["max_cpa"], 50.0, places=9)
        self.assertEqual(result["status"], "profitable" if result["contribution_profit"] > 0 else ("loss" if result["contribution_profit"] < 0 else "break_even"))
        # Nudge CVR just above the break-even point and the contribution turns positive.
        above = compute_unit_economics({
            "spend": 10000, "cost_model": "cpc", "cost": cost,
            "cvr": break_even_cvr + 1e-5, "aov": aov, "margin": margin,
        })
        self.assertGreater(above["contribution_profit"], 0.0)

    def test_cpm_effective_cpc_and_max_cpm(self):
        result = compute_unit_economics({
            "spend": 10000, "cost_model": "cpm", "cost": 30.0, "ctr": 0.01,
            "cvr": 0.05, "aov": 200, "margin": 0.5,
        })
        self.assertAlmostEqual(result["inputs"]["effective_cpc"], 3.0)
        self.assertAlmostEqual(result["impressions"], 10000 / 30.0 * 1000, places=7)
        self.assertAlmostEqual(result["clicks"], 10000 / 30.0 * 1000 * 0.01, places=7)
        self.assertAlmostEqual(result["orders"], 10000 / 3.0 * 0.05, places=7)
        self.assertAlmostEqual(result["break_even_cvr"], 0.03)
        self.assertAlmostEqual(result["max_cpc"], 100.0 * 0.05, places=9)
        self.assertAlmostEqual(result["max_cpm"], 100.0 * 0.05 * 0.01 * 1000, places=9)
        self.assertAlmostEqual(result["roi"], 0.6666666667, places=6)

    def test_loss_making_warnings_and_impossible_break_even(self):
        result = compute_unit_economics({
            "spend": 1000, "cost_model": "cpc", "cost": 20.0,
            "cvr": 0.02, "aov": 100, "margin": 0.5,
        })
        self.assertEqual(result["status"], "loss")
        self.assertAlmostEqual(result["roi"], -0.95, places=9)
        self.assertAlmostEqual(result["break_even_cvr"], 0.4, places=9)
        codes = {warning["code"] for warning in result["warnings"]}
        self.assertIn("LOSS_MAKING", codes)
        self.assertIn("HIGH_BREAKEVEN_CVR", codes)
        impossible = compute_unit_economics({
            "spend": 1000, "cost_model": "cpc", "cost": 60.0,
            "cvr": 0.02, "aov": 100, "margin": 0.5,
        })
        self.assertGreater(impossible["break_even_cvr"], 1.0)
        self.assertIn("BREAKEVEN_CVR_IMPOSSIBLE", {w["code"] for w in impossible["warnings"]})

    def test_no_spend_state_and_thin_buffer(self):
        zero = compute_unit_economics({
            "spend": 0, "cost_model": "cpc", "cost": 3.0,
            "cvr": 0.03, "aov": 200, "margin": 0.6,
        })
        self.assertEqual(zero["status"], "no_spend")
        self.assertIsNone(zero["roas"])
        self.assertIsNone(zero["roi"])
        self.assertEqual(zero["orders"], 0.0)
        self.assertAlmostEqual(zero["cac"], 3.0 / 0.03)
        self.assertIn("ZERO_SPEND", {w["code"] for w in zero["warnings"]})
        thin = compute_unit_economics({
            "spend": 1000, "cost_model": "cpc", "cost": 2.9,
            "cvr": 0.05, "aov": 100, "margin": 0.6,
        })
        # ROI = 0.6 * 100 * 0.05 / 2.9 - 1 = 0.0345
        self.assertGreater(thin["roi"], 0)
        self.assertLess(thin["roi"], 0.15)
        self.assertIn("THIN_BUFFER", {w["code"] for w in thin["warnings"]})

    def test_unit_economics_validation_and_no_mutation(self):
        with self.assertRaises(ValidationError) as ctx:
            compute_unit_economics({
                "spend": 100, "cost_model": "cpm", "cost": 20,
                "cvr": 0.02, "aov": 100, "margin": 0.5,
            })
        self.assertIn("ctr", ctx.exception.fields)
        payload = {
            "spend": 60000, "cost_model": "cpc", "cost": 3.1,
            "cvr": 0.028, "aov": 340, "margin": 0.62,
        }
        original = copy.deepcopy(payload)
        compute_unit_economics(payload)
        self.assertEqual(payload, original)


if __name__ == "__main__":
    unittest.main(verbosity=2)
