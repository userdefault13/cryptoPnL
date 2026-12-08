"""P5.2 UI: bind policy, safe source description, local HTTP, and pure report rendering."""
import copy
import http.client
import json
import os
import re
import threading
import unittest

from cryptopnl import report, report_files, ui_pages
from cryptopnl.ui import BindRefused, FileSource, make_server, validate_bind, validate_port


REPORT_PATH = os.path.join(os.path.dirname(__file__), "..", "docs", "evidence", "p5_1_report_8453.json")
with open(REPORT_PATH, "r", encoding="utf-8") as _f:
    REPORT = json.load(_f)
INFO = {"mode": "file", "report_md5": REPORT["report_md5"], "engine_md5": REPORT["engine"]["engine_md5"]}


class PurePages(unittest.TestCase):
    def page(self, path, query="", d=None, info=None):
        status, content_type, body = ui_pages.render(d or REPORT, path, query, info or INFO)
        self.assertEqual(content_type, "text/html; charset=utf-8")
        return status, body.decode("utf-8")

    def test_overview_excluded_basis_and_exact_totals(self):
        status, body = self.page("/")
        self.assertEqual(status, 200)
        self.assertIn("[excl_low]", body)
        for aid, symbol in ((28, "KEK"), (39, "FUD"), (96, "FOMO"), (97, "ALPHA")):
            self.assertIn('href="/assets#asset-{}"'.format(aid), body)
            self.assertIn("{} ({})".format(aid, symbol), body)
        breakdown = REPORT["totals"]["excl_low"]["excluded_open_basis_usdc"]
        self.assertIn("12.33008484242933212435374013419869203467544524078", body)
        self.assertIn(str(breakdown["low_confidence"]["count"]), body)
        self.assertIn("[excl_low] excluded open basis, unmarked: 0 USDC, 0 assets", body)
        self.assertIn("[all] excluded open basis, unmarked: 0 USDC, 0 assets", body)
        self.assertIn("[all] excluded open basis, low_confidence: 0 USDC, 0 assets", body)
        def strings(value):
            if isinstance(value, dict):
                for item in value.values():
                    yield from strings(item)
            elif isinstance(value, list):
                for item in value:
                    yield from strings(item)
            elif isinstance(value, str):
                yield value
        for variant in report.VARIANTS:
            for value in strings(REPORT["totals"][variant]):
                self.assertIn(value, body)
        self.assertIsNone(re.search(r"\d[eE]-\d", body))

    def test_assets_keep_excluded_status_and_exact_mark_values(self):
        status, body = self.page("/assets", "variant=both")
        self.assertEqual(status, 200)
        row = next(a for a in report_files.assets_from_report(REPORT) if str(a["asset_id"]) == "28")
        self.assertIn("excluded: low_confidence (dex_reserves_thin)", body)
        self.assertIn("p3_mark:dex_reserves_thin@52911467", body)
        self.assertIn(row["all_mark_price"], body)
        self.assertIn(row["all_market_value"], body)
        asset_row = next(line for line in body.split("<tr>") if 'id="asset-28"' in line)
        self.assertNotIn('<td>0</td>', asset_row)

    def test_lots_asset_validation_and_basescan_citation(self):
        status, body = self.page("/lots", "asset=28")
        self.assertEqual(status, 200)
        lot = next(x for x in REPORT["lots"] if str(x["asset_id"]) == "28")
        self.assertIn(lot["tx_hash"], body)
        self.assertIn('href="{}"'.format(lot["basescan"]), body)
        status, _ = self.page("/lots", "asset=abc")
        self.assertEqual(status, 400)

    def test_shared_shell_and_bad_routes(self):
        for path in ("/", "/assets", "/lots", "/sources", "/missing"):
            status, body = self.page(path)
            self.assertIn("Not financial or tax advice", body)
            self.assertIn("user_default", body)
            self.assertNotIn("julius", body.lower())
        self.assertEqual(self.page("/missing")[0], 404)
        self.assertEqual(self.page("/assets", "variant=nope")[0], 400)
        self.assertEqual(self.page("/assets", "group=nope")[0], 400)

    def test_dynamic_symbol_is_html_escaped(self):
        d = copy.deepcopy(REPORT)
        target = next(a for a in d["assets"]["all"] if str(a["asset_id"]) == "28")
        target["symbol"] = "<script>alert(1)</script>"
        status, body = self.page("/assets", "variant=all", d=d)
        self.assertEqual(status, 200)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", body)
        self.assertNotIn("<script>", body)

    def test_sources_and_json_route(self):
        status, body = self.page("/sources")
        self.assertEqual(status, 200)
        self.assertIn("The UI never reads pnl_snapshot", body)
        self.assertIn("report.json computed by cryptopnl/report.py", body)
        status, content_type, raw = ui_pages.render(REPORT, "/report.json", "", INFO)
        self.assertEqual((status, content_type), (200, "application/json"))
        self.assertEqual(json.loads(raw), REPORT)
        with open(os.path.join(os.path.dirname(__file__), "..", "cryptopnl", "ui_pages.py"), encoding="utf-8") as f:
            source = f.read()
        self.assertNotIn("import psycopg", source)
        self.assertNotIn("cryptopnl.db", source)


class BindValidation(unittest.TestCase):
    def test_allowed_ipv4_literals(self):
        self.assertEqual(validate_bind("127.0.0.1"), "127.0.0.1")
        self.assertEqual(validate_bind("100.122.134.33"), "100.122.134.33")

    def test_refused_hosts(self):
        for host in ("0.0.0.0", "", "::", "::1", "localhost", "192.168.1.5", "10.0.0.1", "8.8.8.8",
                     "100.63.255.255", "100.128.0.0", "127.0.0.2", "example.com", " 127.0.0.1", None, 5,
                     "2001:db8::1", "[::1]", "::ffff:127.0.0.1"):
            with self.subTest(host=host):
                with self.assertRaises(BindRefused):
                    validate_bind(host)

    def test_port_validation(self):
        for port in (-1, 65536, "80", True):
            with self.subTest(port=port):
                with self.assertRaises(ValueError):
                    validate_port(port)
        self.assertEqual(validate_port(0), 0)
        self.assertEqual(validate_port(65535), 65535)

    def test_refused_server_does_not_bind(self):
        with self.assertRaises(BindRefused):
            make_server("0.0.0.0", 0, object())


class LocalServer(unittest.TestCase):
    def run_server(self, check):
        source = FileSource(REPORT_PATH)
        try:
            server = make_server("127.0.0.1", 0, source)
        except PermissionError:
            self.skipTest("sandbox blocks loopback sockets; pure rendering tests remain available")
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            check(server)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        self.assertFalse(thread.is_alive())

    def request(self, server, method="GET", path="/healthz", host=None):
        conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        headers = {} if host is None else {"Host": host}
        conn.request(method, path, headers=headers)
        response = conn.getresponse()
        body = response.read()
        result = response.status, dict(response.getheaders()), body
        conn.close()
        return result

    def test_health_method_guard_host_guard_and_headers(self):
        def check(server):
            self.assertEqual(server.server_address[0], "127.0.0.1")
            status, headers, body = self.request(server)
            self.assertEqual(status, 200)
            data = json.loads(body)
            self.assertEqual(data["bound"], "127.0.0.1:{}".format(server.server_address[1]))
            self.assertTrue(data["read_only"])
            self.assertEqual(data["source"]["mode"], "file")
            self.assertNotIn("password", json.dumps(data).lower())
            self.assertNotIn("dsn", json.dumps(data).lower())
            normalized = {k.lower(): v for k, v in headers.items()}
            self.assertEqual(normalized["cache-control"], "no-store")
            self.assertEqual(normalized["x-content-type-options"], "nosniff")
            self.assertEqual(normalized["content-security-policy"],
                             "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'")
            self.assertEqual(normalized["referrer-policy"], "no-referrer")
            for method in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
                with self.subTest(method=method):
                    status, headers, _ = self.request(server, method=method, path="/")
                    self.assertEqual(status, 405)
                    self.assertEqual({k.lower(): v for k, v in headers.items()}["allow"], "GET, HEAD")
            status, _, _ = self.request(server, host="evil.example")
            self.assertEqual(status, 421)
        self.run_server(check)

    def test_file_source_checksum(self):
        source = FileSource(REPORT_PATH)
        desc = source.describe()
        self.assertEqual(desc["recomputed_report_md5"], source.report()["report_md5"])
        self.assertEqual(desc["recomputed_report_md5"], report.report_md5(source.report()))


if __name__ == "__main__":
    unittest.main()
