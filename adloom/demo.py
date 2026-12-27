"""Clearly-labelled fictional demo data for AdLoom.

The brand, product economics and experiment readouts are synthetic and exist
only to make the cockpit explorable in one click.  They are not benchmarks or
real client results.
"""

from __future__ import annotations

from typing import Any


def demo_payload() -> dict[str, Any]:
    channels = [
        {
            "id": "douyin",
            "name": "抖音信息流",
            "color": "#FFB454",
            "active": True,
            "cost_model": "cpc",
            "cost": 2.4,
            "ctr": 0.0,
            "cvr": 0.022,
            "aov": 260,
            "margin": 0.55,
            "headroom": 5.0,
            "base_budget": 90000,
        },
        {
            "id": "xiaohongshu",
            "name": "小红书种草",
            "color": "#FF7E99",
            "active": True,
            "cost_model": "cpc",
            "cost": 3.1,
            "ctr": 0.0,
            "cvr": 0.028,
            "aov": 340,
            "margin": 0.62,
            "headroom": 4.0,
            "base_budget": 60000,
        },
        {
            "id": "search",
            "name": "搜索广告",
            "color": "#6EDCFF",
            "active": True,
            "cost_model": "cpc",
            "cost": 1.9,
            "ctr": 0.0,
            "cvr": 0.058,
            "aov": 280,
            "margin": 0.58,
            "headroom": 1.2,
            "base_budget": 75000,
        },
        {
            "id": "feed",
            "name": "程序化信息流",
            "color": "#B7A0FF",
            "active": True,
            "cost_model": "cpm",
            "cost": 32.0,
            "ctr": 0.009,
            "cvr": 0.020,
            "aov": 220,
            "margin": 0.50,
            "headroom": 6.0,
            "base_budget": 45000,
        },
        {
            "id": "email",
            "name": "邮件营销",
            "color": "#9FE7A8",
            "active": True,
            "cost_model": "cpm",
            "cost": 18.0,
            "ctr": 0.022,
            "cvr": 0.045,
            "aov": 180,
            "margin": 0.70,
            "headroom": 1.0,
            "base_budget": 30000,
        },
    ]

    significant_example = {
        "label": "示例：显著胜出",
        "control": {"visitors": 26480, "conversions": 1112},
        "variant": {"visitors": 26610, "conversions": 1286},
    }
    underpowered_example = {
        "label": "示例：样本不足",
        "control": {"visitors": 6200, "conversions": 256},
        "variant": {"visitors": 6150, "conversions": 272},
    }

    return {
        "is_demo": True,
        "brand": "澄野生活",
        "brand_latin": "CHENGYE LIVING",
        "brand_note": "虚构香氛个护品牌 · 全部数字为演示用途",
        "scenario_name": "澄野生活 · 虚构演示方案",
        "scenario": {"total_budget": 300000, "channels": channels},
        "unit": {
            "source_channel": "xiaohongshu",
            "inputs": {
                "spend": 60000,
                "cost_model": "cpc",
                "cost": 3.1,
                "ctr": 0.009,
                "cvr": 0.028,
                "aov": 340,
                "margin": 0.62,
            },
        },
        "experiment": {
            "plan": {
                "baseline_rate": 0.042,
                "mde_relative": 0.12,
                "alpha": 0.05,
                "power": 0.8,
                "daily_traffic": 2200,
            },
            "analysis": {
                **significant_example,
                "mde_relative": 0.12,
                "power": 0.8,
                "alpha": 0.05,
            },
            "examples": {
                "significant": significant_example,
                "underpowered": underpowered_example,
            },
        },
    }
