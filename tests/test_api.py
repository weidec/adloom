from __future__ import annotations

import csv
import http.client
import io
import json
import threading
import unittest

from adloom.api import create_server
from adloom.demo import demo_payload
from adloom.engine import allocate_plan
from adloom.reports import build_csv, build_markdown


class ApiTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = create_server(0, quiet=True)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()
        cls.demo = demo_payload()
        cls.plan_payload = {**cls.demo["scenario"], "scenario_name": cls.demo["scenario_name"]}

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def request(self, method, path, payload=None, raw=None, headers=None):
        body = None
        request_headers = dict(headers or {})
        if raw is not None:
            body = raw if isinstance(raw, bytes) else raw.encode("utf-8")
        elif payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            request_headers.setdefault("Content-Type", "application/json")
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.request(method, path, body=body, headers=request_headers)
            response = connection.getresponse()
            data = response.read()
            response_headers = {key.lower(): value for key, value in response.getheaders()}
            return response.status, response_headers, data
        finally:
            connection.close()

    def json_request(self, method, path, payload=None):
        status, headers, data = self.request(method, path, payload=payload)
        return status, headers, json.loads(data.decode("utf-8"))

    def test_health_and_demo_endpoints(self):
        status, headers, data = self.json_request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "application/json; charset=utf-8")
        self.assertEqual(headers["cache-control"], "no-store")
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertEqual(data["status"], "ok")
        self.assertEqual(data["service"], "adloom")
        self.assertEqual(data["model_version"], "saturation-v1")

        status, _, demo = self.json_request("GET", "/api/demo")
        self.assertEqual(status, 200)
        self.assertTrue(demo["is_demo"])
        self.assertIn("虚构", demo["scenario_name"])
        self.assertEqual(len(demo["scenario"]["channels"]), 5)
        self.assertEqual(demo["scenario"]["total_budget"], 300000)
        self.assertEqual(demo["experiment"]["plan"]["baseline_rate"], 0.042)
        self.assertIn("significant", demo["experiment"]["examples"])
        self.assertIn("underpowered", demo["experiment"]["examples"])

    def test_allocate_endpoint_matches_engine(self):
        status, headers, plan = self.json_request("POST", "/api/allocate", self.plan_payload)
        self.assertEqual(status, 200)
        self.assertEqual(headers["content-type"], "application/json; charset=utf-8")
        direct = allocate_plan(self.plan_payload)
        self.assertEqual(json.dumps(plan, sort_keys=True), json.dumps(direct, sort_keys=True))
        self.assertEqual(plan["model_version"], "saturation-v1")
        self.assertAlmostEqual(plan["totals"]["optimized"]["contribution_profit"], 758984.58, places=2)
        self.assertAlmostEqual(plan["totals"]["optimized"]["revenue"], 1712481.24, places=2)
        self.assertTrue(plan["budget_binding"])
        self.assertEqual([channel["id"] for channel in plan["channels"]], ["douyin", "xiaohongshu", "search", "feed", "email"])

        changed = {**self.plan_payload, "total_budget": 150000}
        status, _, cut_plan = self.json_request("POST", "/api/allocate", changed)
        self.assertEqual(status, 200)
        self.assertAlmostEqual(cut_plan["allocated_budget"], 150000.0)
        self.assertLess(cut_plan["totals"]["optimized"]["revenue"], plan["totals"]["optimized"]["revenue"])
        self.assertIn("BIG_BUDGET_CUT", {warning["code"] for warning in cut_plan["warnings"]})

    def test_unit_and_experiment_endpoints(self):
        status, _, unit = self.json_request("POST", "/api/unit-economics", self.demo["unit"]["inputs"])
        self.assertEqual(status, 200)
        self.assertAlmostEqual(unit["roas"], 3.070967742, places=6)
        self.assertAlmostEqual(unit["roi"], 0.904, places=9)
        self.assertEqual(unit["status"], "profitable")
        self.assertEqual(len(unit["cvr_curve"]["points"]), 41)

        status, _, plan = self.json_request("POST", "/api/experiment/plan", self.demo["experiment"]["plan"])
        self.assertEqual(status, 200)
        self.assertEqual(plan["n_per_arm"], 26287)
        self.assertEqual(plan["total_sample"], 52574)
        self.assertEqual(plan["duration_days"], 24)
        self.assertEqual(plan["recommended_days"], 28)
        self.assertGreaterEqual(plan["power_at_planned_n"], 0.8)

        status, _, analysis = self.json_request("POST", "/api/experiment/analyze", self.demo["experiment"]["analysis"])
        self.assertEqual(status, 200)
        self.assertEqual(analysis["status"], "significant")
        self.assertEqual(analysis["winner"], "variant")
        self.assertAlmostEqual(analysis["p_value"], 0.00044206036, places=8)
        self.assertGreater(analysis["ci_lower_pp"], 0)
        self.assertTrue(analysis["planning"]["planned_sample_met"])

        under = self.demo["experiment"]["examples"]["underpowered"]
        under_payload = {
            "control": under["control"], "variant": under["variant"],
            "alpha": 0.05, "mde_relative": 0.12, "power": 0.8,
        }
        status, _, under_result = self.json_request("POST", "/api/experiment/analyze", under_payload)
        self.assertEqual(status, 200)
        self.assertEqual(under_result["status"], "underpowered")
        self.assertFalse(under_result["significant"])

    def test_validation_errors_and_malformed_requests(self):
        status, headers, data = self.json_request("POST", "/api/allocate", {"total_budget": -5, "channels": []})
        self.assertEqual(status, 400)
        self.assertEqual(headers["content-type"], "application/json; charset=utf-8")
        self.assertEqual(data["error"]["code"], "VALIDATION_ERROR")
        self.assertIn("total_budget", data["error"]["fields"])
        self.assertIn("channels", data["error"]["fields"])

        status, _, data = self.json_request("POST", "/api/allocate", {**self.plan_payload, "channels": [{**self.demo["scenario"]["channels"][0], "cost": 0}]})
        self.assertEqual(status, 400)
        self.assertIn("channels[0].cost", data["error"]["fields"])

        status, _, data = self.json_request("POST", "/api/experiment/analyze", {"control": {"visitors": 100, "conversions": 101}, "variant": {"visitors": 100, "conversions": 10}})
        self.assertEqual(status, 400)
        self.assertEqual(data["error"]["code"], "VALIDATION_ERROR")
        self.assertIn("control.conversions", data["error"]["fields"])

        status, headers, data = self.request("POST", "/api/allocate", raw="{not valid JSON")
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(data)["error"]["code"], "INVALID_JSON")

        status, headers, data = self.json_request("GET", "/api/unknown")
        self.assertEqual(status, 404)
        self.assertEqual(data["error"]["code"], "NOT_FOUND")
        status, _, data = self.json_request("POST", "/api/unknown", {"x": 1})
        self.assertEqual(status, 404)
        self.assertEqual(data["error"]["code"], "NOT_FOUND")

    def test_missing_length_and_oversized_body(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.putrequest("POST", "/api/allocate")
            connection.putheader("Content-Type", "application/json")
            connection.endheaders()
            response = connection.getresponse()
            body = json.loads(response.read().decode("utf-8"))
            self.assertEqual(response.status, 411)
            self.assertEqual(body["error"]["code"], "LENGTH_REQUIRED")
        finally:
            connection.close()

        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            connection.putrequest("POST", "/api/allocate")
            connection.putheader("Content-Type", "application/json")
            connection.putheader("Content-Length", "2000000")
            connection.endheaders()
            response = connection.getresponse()
            body = json.loads(response.read().decode("utf-8"))
            self.assertEqual(response.status, 413)
            self.assertEqual(body["error"]["code"], "PAYLOAD_TOO_LARGE")
        finally:
            connection.close()

    def test_export_csv_endpoint_and_content(self):
        status, headers, data = self.request("POST", "/api/export", payload={**self.plan_payload, "format": "csv"})
        self.assertEqual(status, 200)
        self.assertTrue(headers["content-type"].startswith("text/csv"))
        self.assertIn('filename="adloom-plan-', headers["content-disposition"])
        self.assertTrue(headers["content-disposition"].endswith('.csv"'))
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        text = data.decode("utf-8-sig")
        rows = list(csv.reader(io.StringIO(text)))
        self.assertEqual(rows[0], ["AdLoom 投放预算方案"])
        self.assertEqual(rows[3], ["总预算(元)", "300000.00"])
        self.assertEqual(rows[5], ["预留预算(元)", "0.00"])
        self.assertIn(["场景", "澄野生活 · 虚构演示方案"], rows)
        header_index = next(i for i, row in enumerate(rows) if row and row[0] == "渠道明细（优化方案）")
        header = rows[header_index + 1]
        self.assertIn("优化预算(元)", header)
        self.assertIn("边际净ROI", header)
        channel_rows = {row[0]: row for row in rows[header_index + 2:header_index + 7]}
        self.assertEqual(set(channel_rows), {"抖音信息流", "小红书种草", "搜索广告", "程序化信息流", "邮件营销"})
        search = channel_rows["搜索广告"]
        self.assertEqual(search[header.index("优化预算(元)")], "167214.16")
        self.assertEqual(search[header.index("动作")], "加码")
        self.assertEqual(channel_rows["程序化信息流"][header.index("动作")], "停投")
        self.assertTrue(any(row and row[0] == "合计" for row in rows))
        self.assertIn("NO_POSITIVE_MARGIN", text)
        self.assertIn("orders(S) = K * (1 - exp(-S / lambda))", text)
        self.assertNotIn("None", text)
        self.assertGreater(len(text.splitlines()), 20)

    def test_export_markdown_endpoint_and_content(self):
        status, headers, data = self.request("POST", "/api/export", payload={**self.plan_payload, "format": "markdown"})
        self.assertEqual(status, 200)
        self.assertTrue(headers["content-type"].startswith("text/markdown"))
        self.assertTrue(headers["content-disposition"].endswith('.md"'))
        text = data.decode("utf-8")
        self.assertTrue(text.startswith("# AdLoom 投放预算方案"))
        for expected in (
            "## 决策摘要", "## 方案对照", "## 渠道明细（优化方案）", "## 风险与模型提示",
            "## 模型口径与限制", "澄野生活 · 虚构演示方案", "等额均分", "按基准比例",
            "¥758,984.58", "¥201,361.90", "¥219,215.31", "搜索广告", "加码", "停投",
            "NO_POSITIVE_MARGIN", "贡献利润 = 毛利 − 广告花费", "演示数据为虚构",
        ):
            self.assertIn(expected, text)
        self.assertIn("| AdLoom 优化 |", text)
        self.assertNotIn("None", text)
        self.assertGreater(len(text), 1500)

    def test_export_validation_and_direct_report_determinism(self):
        status, _, data = self.json_request("POST", "/api/export", {**self.plan_payload, "format": "xlsx"})
        self.assertEqual(status, 400)
        self.assertEqual(data["error"]["code"], "VALIDATION_ERROR")
        self.assertIn("format", data["error"]["fields"])
        status, _, data = self.json_request("POST", "/api/export", {**self.plan_payload, "format": "csv", "total_budget": -1})
        self.assertEqual(status, 400)
        self.assertIn("total_budget", data["error"]["fields"])
        status, _, data = self.json_request("POST", "/api/export", ["not", "an", "object"])
        self.assertEqual(status, 400)
        self.assertEqual(data["error"]["code"], "VALIDATION_ERROR")

        plan = allocate_plan(self.plan_payload)
        self.assertEqual(build_csv(plan), build_csv(plan))
        self.assertEqual(build_markdown(plan), build_markdown(plan))
        self.assertTrue(build_csv(plan).startswith("\ufeff"))
        markdown = build_markdown(plan)
        csv_text = build_csv(plan)
        # A pipe in a user-supplied channel name must not split Markdown table cells.
        piped = {**self.plan_payload, "channels": [{**self.demo["scenario"]["channels"][0], "name": "A|B 渠道"}] + self.demo["scenario"]["channels"][1:]}
        piped_md = build_markdown(allocate_plan(piped))
        self.assertIn("A\\|B 渠道", piped_md)
        self.assertIn("A|B 渠道", build_csv(allocate_plan(piped)))
        self.assertIn("邮件营销", csv_text)

    def test_static_files_headers_and_traversal_protection(self):
        status, headers, data = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertTrue(headers["content-type"].startswith("text/html"))
        self.assertIn("default-src 'self'", headers["content-security-policy"])
        self.assertIn("frame-ancestors 'none'", headers["content-security-policy"])
        self.assertEqual(headers["x-frame-options"], "DENY")
        html = data.decode("utf-8")
        self.assertIn("AdLoom · 付费投放预算与实验作战室", html)
        self.assertIn('/app.js', html)
        self.assertIn('/styles.css', html)
        self.assertNotIn("https://", html)
        self.assertNotIn("http://", html)
        self.assertNotIn("cdn", html.lower())
        self.assertIn('id="panel-allocate"', html)
        self.assertIn('id="panel-unit"', html)
        self.assertIn('id="panel-experiment"', html)
        self.assertIn('role="tablist"', html)

        for path, mime in (("/app.js", "text/javascript"), ("/styles.css", "text/css"), ("/favicon.svg", "image/svg+xml")):
            with self.subTest(path=path):
                status, headers, data = self.request("GET", path)
                self.assertEqual(status, 200)
                self.assertTrue(headers["content-type"].startswith(mime))
                self.assertGreater(len(data), 100)

        for path in ("/server.py", "/adloom/engine.py", "/../server.py", "/..%2fserver.py", "/%2e%2e/server.py", "/missing.txt"):
            with self.subTest(path=path):
                status, _, data = self.request("GET", path)
                self.assertEqual(status, 404)
                self.assertNotIn(b"def allocate_plan", data)
                self.assertNotIn(b"secret", data.lower())

    def test_head_request_and_favicon_alias(self):
        status, headers, data = self.request("HEAD", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(data, b"")
        self.assertGreater(int(headers["content-length"]), 0)
        status, headers, data = self.request("GET", "/favicon.ico")
        self.assertEqual(status, 200)
        self.assertTrue(headers["content-type"].startswith("image/svg+xml"))
        self.assertIn(b"<svg", data)


if __name__ == "__main__":
    unittest.main(verbosity=2)
