from __future__ import annotations

import copy
import math
import unittest

from adloom.demo import demo_payload
from adloom.errors import ValidationError
from adloom.experiments import (
    _two_proportion_test,
    achieved_power_two_proportion,
    analyze_experiment,
    plan_experiment,
    sample_size_core,
)


def plan_input(**overrides):
    payload = {
        "baseline_rate": 0.042,
        "mde_relative": 0.12,
        "alpha": 0.05,
        "power": 0.8,
        "daily_traffic": 2200,
    }
    payload.update(overrides)
    return payload


def analyze_input(control, variant, **overrides):
    payload = {
        "control": {"visitors": control[0], "conversions": control[1]},
        "variant": {"visitors": variant[0], "conversions": variant[1]},
        "alpha": 0.05,
        "mde_relative": 0.12,
        "power": 0.8,
    }
    payload.update(overrides)
    return payload


class SampleSizeTests(unittest.TestCase):
    def test_known_reference_sample_size_case(self):
        """Baseline 10% -> 12% (20% relative lift), α=.05, power=.80."""

        core = sample_size_core(0.10, 0.20, 0.05, 0.80)
        self.assertAlmostEqual(core["p2"], 0.12, places=12)
        self.assertAlmostEqual(core["z_alpha"], 1.95996398454, places=8)
        self.assertAlmostEqual(core["z_beta"], 0.84162123357, places=8)
        self.assertAlmostEqual(core["n_per_arm_raw"], 3840.847482, places=4)
        self.assertEqual(core["n_per_arm"], 3841)
        self.assertEqual(core["total_sample"], 7682)
        self.assertGreaterEqual(core["achieved_power"], 0.80)
        self.assertLess(core["achieved_power"], 0.805)

    def test_second_reference_case_relative_lift(self):
        core = sample_size_core(0.05, 0.10, 0.05, 0.80)
        self.assertEqual(core["n_per_arm"], 31234)
        self.assertEqual(core["total_sample"], 62468)
        self.assertAlmostEqual(core["n_per_arm_raw"], 31233.43794, places=4)

    def test_sample_size_moves_in_expected_directions(self):
        base = sample_size_core(0.05, 0.10, 0.05, 0.80)["n_per_arm"]
        self.assertLess(sample_size_core(0.05, 0.20, 0.05, 0.80)["n_per_arm"], base)
        self.assertGreater(sample_size_core(0.05, 0.10, 0.05, 0.90)["n_per_arm"], base)
        self.assertLess(sample_size_core(0.05, 0.10, 0.10, 0.80)["n_per_arm"], base)
        self.assertGreater(sample_size_core(0.02, 0.10, 0.05, 0.80)["n_per_arm"], base)

    def test_achieved_power_matches_target_near_planned_n(self):
        core = sample_size_core(0.10, 0.20, 0.05, 0.80)
        power_at_n = achieved_power_two_proportion(core["n_per_arm"], 0.10, 0.12, 0.05)
        self.assertGreaterEqual(power_at_n, 0.80)
        self.assertLess(power_at_n, 0.805)
        power_below = achieved_power_two_proportion(core["n_per_arm"] - 1, 0.10, 0.12, 0.05)
        self.assertLess(power_below, power_at_n)
        self.assertEqual(achieved_power_two_proportion(0, 0.1, 0.12, 0.05), 0.0)

    def test_demo_plan_known_values_and_duration(self):
        result = plan_experiment(demo_payload()["experiment"]["plan"])
        self.assertEqual(result["n_per_arm"], 26287)
        self.assertEqual(result["total_sample"], 52574)
        self.assertAlmostEqual(result["mde_absolute"], 0.00504, places=12)
        self.assertEqual(result["duration_days"], 24)
        self.assertEqual(result["recommended_weeks"], 4)
        self.assertEqual(result["recommended_days"], 28)
        self.assertEqual(result["hypothesis"], "two-sided")
        self.assertEqual(result["allocation"], "equal (1:1)")
        self.assertAlmostEqual(result["power_at_planned_n"], 0.8000074151, places=8)
        self.assertEqual(len(result["power_curve"]["points"]), 41)
        self.assertEqual(result["warnings"], [])
        self.assertAlmostEqual(result["daily_traffic_per_arm"], 1100.0)

    def test_power_curve_is_monotone_and_contains_planned_point(self):
        result = plan_experiment(plan_input())
        points = result["power_curve"]["points"]
        powers = [point["power"] for point in points]
        for left, right in zip(powers, powers[1:]):
            self.assertLessEqual(left, right + 1e-12)
        self.assertTrue(any(abs(p["relative_lift"] - 0.12) < 0.01 for p in points))
        self.assertGreater(powers[-1], powers[0])
        self.assertGreaterEqual(max(powers), result["power_at_planned_n"] - 1e-9)

    def test_plan_warnings_for_risky_designs(self):
        result = plan_experiment(plan_input(
            baseline_rate=0.01, mde_relative=0.02, power=0.7, daily_traffic=100,
        ))
        codes = {warning["code"] for warning in result["warnings"]}
        self.assertIn("LOW_BASELINE", codes)
        self.assertIn("TINY_MDE", codes)
        self.assertIn("LOW_POWER_TARGET", codes)
        self.assertIn("LONG_DURATION", codes)
        self.assertGreater(result["duration_days"], 90)

        large = plan_experiment(plan_input(mde_relative=1.2))
        self.assertIn("LARGE_MDE", {warning["code"] for warning in large["warnings"]})

    def test_plan_validation(self):
        cases = [
            ({"baseline_rate": 0}, "baseline_rate"),
            ({"baseline_rate": 1}, "baseline_rate"),
            ({"mde_relative": 0.001}, "mde_relative"),
            ({"mde_relative": 0.2, "baseline_rate": 0.9}, "mde_relative"),
            ({"alpha": 0.5}, "alpha"),
            ({"alpha": 0}, "alpha"),
            ({"power": 0.5}, "power"),
            ({"power": 1.0}, "power"),
            ({"daily_traffic": 0}, "daily_traffic"),
            ({"baseline_rate": "0.05"}, "baseline_rate"),
        ]
        for overrides, field in cases:
            with self.subTest(overrides=overrides):
                with self.assertRaises(ValidationError) as ctx:
                    plan_experiment(plan_input(**overrides))
                self.assertIn(field, ctx.exception.fields)


class AnalysisTests(unittest.TestCase):
    def test_known_two_proportion_z_test_reference(self):
        """Control 100/1000 vs variant 120/1000, two-sided α=.05."""

        test = _two_proportion_test(1000, 100, 1000, 120, 0.05)
        self.assertAlmostEqual(test["p_control"], 0.1, places=12)
        self.assertAlmostEqual(test["p_variant"], 0.12, places=12)
        self.assertAlmostEqual(test["absolute_lift"], 0.02, places=12)
        self.assertAlmostEqual(test["pooled_rate"], 0.11, places=12)
        self.assertAlmostEqual(test["se_pooled"], 0.01399285532, places=9)
        self.assertAlmostEqual(test["z_statistic"], 1.42930085, places=7)
        self.assertAlmostEqual(test["p_value"], 0.15291778, places=7)
        self.assertFalse(test["significant"])
        self.assertAlmostEqual(test["z_critical"], 1.95996398454, places=8)
        self.assertAlmostEqual(test["ci_lower"], -0.007411482, places=8)
        self.assertAlmostEqual(test["ci_upper"], 0.047411482, places=8)
        self.assertEqual(test["srm"]["p_value"], 1.0)
        self.assertFalse(test["srm"]["alert"])

        significant = _two_proportion_test(1000, 100, 1000, 130, 0.05)
        self.assertAlmostEqual(significant["z_statistic"], 2.10274061, places=7)
        self.assertAlmostEqual(significant["p_value"], 0.03548845, places=7)
        self.assertTrue(significant["significant"])
        self.assertAlmostEqual(significant["ci_lower"], 0.002067934, places=8)
        self.assertAlmostEqual(significant["ci_upper"], 0.057932066, places=8)

    def test_demo_readout_known_values_and_significant_state(self):
        result = analyze_experiment(demo_payload()["experiment"]["analysis"])
        self.assertEqual(result["status"], "significant")
        self.assertEqual(result["winner"], "variant")
        self.assertTrue(result["significant"])
        self.assertEqual(result["headline"], "变体 B 显著胜出")
        self.assertAlmostEqual(result["z_statistic"], 3.5136105864, places=7)
        self.assertAlmostEqual(result["p_value"], 0.00044206036, places=8)
        self.assertAlmostEqual(result["absolute_lift_pp"], 0.6333738651, places=7)
        self.assertAlmostEqual(result["relative_lift_pct"], 15.0824999527, places=6)
        self.assertAlmostEqual(result["ci_lower_pp"], 0.2801638254, places=7)
        self.assertAlmostEqual(result["ci_upper_pp"], 0.9865839048, places=7)
        self.assertLess(result["ci_lower_pp"], result["absolute_lift_pp"])
        self.assertGreater(result["ci_upper_pp"], result["absolute_lift_pp"])
        self.assertGreater(result["ci_lower_pp"], 0)
        planning = result["planning"]
        self.assertEqual(planning["required_n_per_arm"], 26291)
        self.assertEqual(planning["observed_min_arm"], 26480)
        self.assertTrue(planning["planned_sample_met"])
        self.assertAlmostEqual(planning["achieved_power_for_planned_mde"], 0.80281034, places=6)
        self.assertFalse(result["srm"]["alert"])
        self.assertEqual(result["warnings"], [])

    def test_swapping_arms_flips_sign_but_not_p_value(self):
        original = analyze_experiment(demo_payload()["experiment"]["analysis"])
        swapped = analyze_experiment(analyze_input(
            (26610, 1286), (26480, 1112),
            mde_relative=0.12, alpha=0.05, power=0.8,
        ))
        self.assertEqual(swapped["winner"], "control")
        self.assertEqual(swapped["status"], "significant")
        self.assertAlmostEqual(swapped["p_value"], original["p_value"], places=12)
        self.assertAlmostEqual(swapped["z_statistic"], -original["z_statistic"], places=12)
        self.assertAlmostEqual(swapped["ci_lower_pp"], -original["ci_upper_pp"], places=10)
        self.assertAlmostEqual(swapped["ci_upper_pp"], -original["ci_lower_pp"], places=10)

    def test_underpowered_state_is_explicit(self):
        demo = demo_payload()
        example = demo["experiment"]["examples"]["underpowered"]
        result = analyze_experiment(analyze_input(
            (example["control"]["visitors"], example["control"]["conversions"]),
            (example["variant"]["visitors"], example["variant"]["conversions"]),
        ))
        self.assertEqual(result["status"], "underpowered")
        self.assertEqual(result["headline"], "数据不足，暂不能下结论")
        self.assertFalse(result["significant"])
        self.assertIsNone(result["winner"])
        self.assertAlmostEqual(result["p_value"], 0.4198, places=4)
        planning = result["planning"]
        self.assertGreater(planning["required_n_per_arm"], 26000)
        self.assertEqual(planning["observed_min_arm"], 6150)
        self.assertFalse(planning["planned_sample_met"])
        self.assertLess(planning["achieved_power_for_planned_mde"], 0.5)
        self.assertIn("样本不足", result["state_message"])
        codes = {warning["code"] for warning in result["warnings"]}
        self.assertIn("UNDERPOWERED", codes)
        self.assertNotIn("SIGNIFICANT_UNDERPLANNED", codes)
        self.assertFalse(result["srm"]["alert"])

    def test_adequate_sample_but_not_significant(self):
        result = analyze_experiment(analyze_input((30000, 1260), (30000, 1290)))
        self.assertEqual(result["status"], "not_significant")
        self.assertEqual(result["headline"], "未观察到显著差异")
        self.assertFalse(result["significant"])
        self.assertIsNone(result["winner"])
        self.assertAlmostEqual(result["p_value"], 0.5437645681, places=9)
        planning = result["planning"]
        self.assertGreater(planning["observed_min_arm"], planning["required_n_per_arm"])
        self.assertTrue(planning["planned_sample_met"])
        self.assertNotIn("UNDERPOWERED", {w["code"] for w in result["warnings"]})
        self.assertIn("已达到计划样本量", result["state_message"])

    def test_srm_alert_is_raised_before_trusting_significance(self):
        result = analyze_experiment(analyze_input((12000, 480), (8000, 320)))
        self.assertTrue(result["srm"]["alert"])
        self.assertAlmostEqual(result["srm"]["chi_square"], 800.0, places=6)
        self.assertLess(result["srm"]["p_value"], 1e-100)
        self.assertEqual(result["p_value"], 1.0)
        self.assertEqual(result["status"], "underpowered")
        codes = {warning["code"] for warning in result["warnings"]}
        self.assertIn("SRM", codes)
        self.assertIn("UNDERPOWERED", codes)

    def test_low_cell_counts_and_zero_control_warnings(self):
        small = analyze_experiment(analyze_input((100, 1), (100, 3)))
        self.assertIn("LOW_CELL_COUNTS", {w["code"] for w in small["warnings"]})
        zero = analyze_experiment(analyze_input((500, 0), (500, 2)))
        self.assertIsNone(zero["relative_lift"])
        self.assertIsNone(zero["relative_lift_pct"])
        self.assertIsNone(zero["planning"])
        codes = {w["code"] for w in zero["warnings"]}
        self.assertIn("ZERO_CONTROL_RATE", codes)
        self.assertIn("LOW_CELL_COUNTS", codes)

    def test_analysis_validation(self):
        cases = [
            (analyze_input((0, 0), (100, 10)), "control.visitors"),
            (analyze_input((100, 10), (0, 0)), "variant.visitors"),
            (analyze_input((100, 101), (100, 10)), "control.conversions"),
            (analyze_input((100, 10), (100, -1)), "variant.conversions"),
            (analyze_input((100, 10.5), (100, 10)), "control.conversions"),
            (analyze_input((100, 10), (100, 11), alpha=0.5), "alpha"),
            (analyze_input((100, 10), (100, 11), mde_relative=0.001), "mde_relative"),
            (analyze_input((100, 10), (100, 11), power=0.95 + 0.06), "power"),
            ({"control": {"visitors": 100, "conversions": 10}, "variant": {"visitors": 100, "conversions": 11}, "alpha": 0.05, "mde_relative": 0.1, "power": 0.8, "control_extra": True, "variant_typo": 1}, None),
        ]
        for payload, field in cases:
            with self.subTest(field=field):
                if field is None:
                    # Extra ignored keys must not break a valid readout.
                    result = analyze_experiment(payload)
                    self.assertIn(result["status"], {"significant", "underpowered", "not_significant"})
                    continue
                with self.assertRaises(ValidationError) as ctx:
                    analyze_experiment(payload)
                self.assertIn(field, ctx.exception.fields)
        with self.assertRaises(ValidationError):
            analyze_experiment("not an object")

    def test_threshold_alpha_matches_two_sided_p_value(self):
        # p just below 0.05 is significant; switching α to 0.01 makes the same data not significant.
        payload = analyze_input((1000, 100), (1000, 130), alpha=0.05)
        at_five = analyze_experiment(payload)
        self.assertTrue(at_five["significant"])
        self.assertLess(at_five["p_value"], 0.05)
        at_one = analyze_experiment({**copy.deepcopy(payload), "alpha": 0.01})
        self.assertFalse(at_one["significant"])
        self.assertAlmostEqual(at_one["p_value"], at_five["p_value"], places=12)
        self.assertAlmostEqual(at_five["p_value"], math.erfc(at_five["z_statistic"] / math.sqrt(2)), places=12)


if __name__ == "__main__":
    unittest.main(verbosity=2)
