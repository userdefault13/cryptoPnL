"""P5.2 UI: bind policy, safe source description, local HTTP, and pure report rendering."""
import copy
import http.client
import json
import os
import re
import threading
import unittest
from decimal import Decimal, ROUND_HALF_EVEN

from cryptopnl import report, report_files, ui_pages
from cryptopnl.ui import BindRefused, FileSource, make_server, validate_bind, validate_port
from tests.test_p5_1_files import synthetic_both_reasons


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

    def test_asset_qty_held_is_variant_specific_exact_and_formatted(self):
        assets = report_files.assets_from_report(REPORT)
        for variant in ("all", "excl_low"):
            with self.subTest(variant=variant):
                status, body = self.page("/assets", "variant=" + variant)
                self.assertEqual(status, 200)
                rows = re.findall(r'<tbody class="asset"[^>]*>.*?</tbody>', body, re.S)
                self.assertEqual(len(rows), len(assets))
                for asset in assets:
                    aid = str(asset["asset_id"])
                    asset_row = next(row for row in rows if 'id="asset-{}"'.format(aid) in row)
                    qty_held = asset.get(variant + "_qty_held")
                    main_row = re.search(r"<tr>(.*?)</tr>", asset_row, re.S).group(1)
                    cells = re.findall(r'<td[^>]*>(.*?)</td>', main_row, re.S)
                    self.assertEqual(len(cells), 8)
                    qty_cell = cells[1]
                    if qty_held not in (None, ""):
                        self.assertIn('title="exact: {}"'.format(qty_held), qty_cell)
                        self.assertIn(ui_pages.fmt_qty(qty_held), qty_cell)
                        self.assertNotIn("—", qty_cell)
                        self.assertIn('data-sort="{}"'.format(qty_held), main_row)
                    else:
                        self.assertIn("—", qty_cell)

    def test_asset_groups_keep_report_order_exact_sort_values_and_sources(self):
        for group in ("tokens", "nfts", "other"):
            rows = [a for a in report_files.assets_from_report(REPORT) if a["group"] == group]
            if not rows:
                continue
            status, body = self.page("/assets", "variant=all&group=" + group)
            self.assertEqual(status, 200)
            groups = re.findall(r'<tbody class="asset"[^>]*><tr>(.*?)</tr>', body, re.S)
            self.assertEqual(len(groups), len(rows))
            main_rows = [a for a in rows if not report.excluded_reason(a.get("all_value_status"))]
            positions = [body.index('id="asset-{}"'.format(a["asset_id"])) for a in main_rows]
            self.assertEqual(positions, sorted(positions))
            main_table = body[body.index('<table class="sortable">'):body.index('</table>')]
            self.assertEqual(main_table.count('aria-sort="none"><button'), 8)
            for a in main_rows:
                for field in ("all_market_value", "all_unrealized", "all_realized", "all_cost_basis"):
                    raw = a.get(field)
                    if raw not in (None, ""):
                        self.assertIn('title="exact: {}"'.format(raw), body)
                raw_market_value = a.get("all_market_value")
                self.assertIn('data-sort="{}"'.format(raw_market_value if raw_market_value not in (None, "") else ""), body)
                if raw_market_value in (None, ""):
                    asset_tbody = next(group for group in re.findall(
                        r'<tbody class="asset"[^>]*>.*?</tbody>', body, re.S)
                        if 'id="asset-{}"'.format(a["asset_id"]) in group)
                    asset_cells = re.findall(r'<td[^>]*data-sort="[^"]*">(.*?)</td>', asset_tbody, re.S)
                    self.assertEqual(len(asset_cells), 8)
                    self.assertIn("—", asset_cells[4])
                    self.assertRegex(asset_tbody, r'<td[^>]*data-sort="">[^<]*<span class="muted"[^>]*>—</span>')
                self.assertIn('<tr class="detail">', body)
            for lot in REPORT["lots"]:
                if str(lot["asset_id"]) in {str(a["asset_id"]) for a in rows}:
                    self.assertIn('href="https://basescan.org/tx/{}"'.format(lot["tx_hash"]), body)
            self.assertIn('role="tablist"', body)
            self.assertIn('aria-label="Filter assets"', body)
            _, both_body = self.page("/assets", "variant=both&group=" + group)
            both_groups = re.findall(r'<tbody class="asset"[^>]*><tr>', both_body)
            self.assertEqual(len(both_groups), 2 * len(rows))

    def test_both_variant_blocks_have_unique_ids_and_variant_exclusions(self):
        status, body = self.page("/assets", "variant=both")
        self.assertEqual(status, 200)
        self.assertIn("<h2>All marks</h2>", body)
        self.assertIn("<h2>Excluding low-confidence marks (excl_low)</h2>", body)
        ids = re.findall(r'\bid="([^"]+)"', body)
        self.assertEqual(len(ids), len(set(ids)))
        excluded_block = body[body.index("<h2>Excluding low-confidence marks (excl_low)</h2>"):]
        excluded_section = excluded_block[excluded_block.index('<section class="excluded">'):]
        asset_28_rows = [row for row in re.findall(r'<tbody class="asset"[^>]*>.*?</tbody>', excluded_section, re.S)
                         if 'asset-28-excl_low' in row]
        self.assertEqual(len(asset_28_rows), 1)
        self.assertIn("Excluded from totals", excluded_section)
        self.assertIn("excluded: low_confidence (dex_reserves_thin)", asset_28_rows[0])
        self.assertIn("excluded: low_confidence (dex_reserves_thin)", body)

    def test_excl_low_overview_asset_anchors_exist(self):
        _, body = self.page("/assets", "variant=excl_low")
        overview_body = self.page("/")[1]
        linked_ids = set(re.findall(r'href="/assets#asset-(\d+)"', overview_body))
        page_ids = set(re.findall(r'\bid="asset-(\d+)"', body))
        self.assertTrue(linked_ids)
        self.assertTrue(linked_ids.issubset(page_ids))

    def test_sort_filter_script_is_static_and_nojs_markup_is_visible(self):
        for path, query in (("/assets", ""), ("/lots", ""), ("/sources", "")):
            _, body = self.page(path, query)
            scripts = re.findall(r"<script\b[^>]*>(.*?)</script>", body, re.I | re.S)
            self.assertEqual(len(scripts), 1)
            self.assertIn("addEventListener", scripts[0])
            self.assertIn("aria-sort", scripts[0])
            for banned in ("fetch(", "XMLHttpRequest", "WebSocket", "eval(", "innerHTML", "document.write", "http://", "https://"):
                self.assertNotIn(banned, scripts[0])
            self.assertNotRegex(body, r"(?i)\shidden(?:=|\s|>)")
            self.assertIn(".js .asset-panel[hidden]{display:none}", body)

    def test_assets_lots_sources_have_no_empty_cells(self):
        for d in (REPORT,):
            for path, query in (("/assets", ""), ("/lots", ""), ("/sources", "")):
                _, body = self.page(path, query, d=d)
                self.assertNotRegex(body, r"<td>\s*</td>")

    def test_assets_excluded_rows_stay_out_of_main_table_and_show_reason_basis(self):
        d, _ = synthetic_both_reasons()
        _, body = self.page("/assets", "variant=all", d=d)
        assets = report_files.assets_from_report(d)
        excluded = [a for a in assets if report.excluded_reason(a.get("all_value_status"))]
        for a in excluded:
            aid = str(a["asset_id"])
            self.assertNotIn('id="asset-{}"'.format(aid), body[:body.index('<section class="excluded">')])
            self.assertIn('title="{}"'.format(a.get("all_value_status")), body)
            self.assertIn("—", body)
        self.assertIn("low_confidence", body)
        self.assertIn("unmarked", body)
        for reason in ("low_confidence", "unmarked"):
            item = d["totals"]["all"]["excluded_open_basis_usdc"][reason]
            if item.get("count", 0):
                self.assertIn('title="exact: {}"'.format(item["basis_usdc"]), body)
                self.assertIn("{} assets".format(item["count"]), body)
            else:
                self.assertIn("none", body)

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
        self.assertNotIn("<script>alert(1)</script>", body)
        self.assertEqual(len(re.findall(r"<script\b", body, re.I)), 1)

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

    def test_formatting_helpers(self):
        self.assertEqual(ui_pages.fmt_usdc("1234.5"), "1,234.50")
        self.assertEqual(ui_pages.fmt_usdc("-0.004"), "0.00")
        self.assertEqual(ui_pages.fmt_usdc_signed("1234.5"), "+1,234.50")
        self.assertEqual(ui_pages.fmt_usdc_signed("-1.005"), "-1.00")
        self.assertEqual(ui_pages.fmt_usdc_signed("0"), "0.00")
        self.assertEqual(ui_pages.fmt_price("123456789.1234567"), "123,457,000")
        self.assertEqual(ui_pages.fmt_price("0.000000123456789"), "0.000000123457")
        self.assertEqual(ui_pages.fmt_qty("1234.56789"), "1,234.5679")
        self.assertEqual(ui_pages.fmt_qty("0.000000123456789"), "0.000000123457")
        self.assertEqual(ui_pages.fmt_qty("999999999999999999999999"), "999,999,999,999,999,999,999,999")
        self.assertEqual(ui_pages.fmt_qty("3"), "3")
        self.assertNotRegex(ui_pages.fmt_price("1e-100"), r"[eE][+-]?\d")

    def test_hash_and_explorer_links_are_allowlisted(self):
        self.assertEqual(ui_pages.short_hash("0x1234abcdef5678"), "0x1234…5678")
        self.assertEqual(ui_pages.short_hash("short-value"), "short-value")
        linked = ui_pages.link_tx("0x" + "a" * 64, "https://basescan.org/tx/0x" + "a" * 64)
        self.assertIn('<a class="mono"', linked)
        self.assertIn('title="0x' + "a" * 64 + '"', linked)
        self.assertNotIn("<a ", ui_pages.link_tx("0x" + "a" * 64, "https://elsewhere.example/tx"))
        address = "0x" + "a1" * 20
        self.assertIn("https://basescan.org/address/" + address, ui_pages.link_addr(address))
        self.assertNotIn("<a ", ui_pages.link_addr("0x123"))
        self.assertEqual(ui_pages.dash(), '<span class="muted">—</span>')
        self.assertIn('title="exact: -1"', ui_pages.pnl("-1"))
        self.assertIn('class="pnl neg"', ui_pages.pnl("-1"))

    def test_overview_cards_format_report_values_and_keep_exact_values(self):
        _, body = self.page("/")
        keys = ("open_basis_usdc", "market_value_usdc", "realized_usdc", "unrealized_usdc", "total_usdc")
        expected_cards = []
        for variant in report.VARIANTS:
            for key in keys:
                exact = REPORT["totals"][variant][key]
                formatted = ui_pages.fmt_usdc_signed(exact) if key in ("realized_usdc", "unrealized_usdc", "total_usdc") else ui_pages.fmt_usdc(exact)
                expected_cards.append(formatted)
                self.assertIn('title="exact: {}"'.format(exact), body)
        displayed_cards = re.findall(r'<div class="amount"><span[^>]*>(.*?)</span><span class="unit">USDC</span>', body)
        self.assertEqual(displayed_cards, expected_cards)
        self.assertIn("Total PnL (report total_usdc = realized + unrealized)", body)

    def test_missing_mark_and_market_value_use_em_dash(self):
        d = copy.deepcopy(REPORT)
        target = next(a for a in d["assets"]["all"] if a.get("group") == "nfts")
        target["mark_price"] = None
        target["market_value"] = None
        _, body = self.page("/assets", "variant=all", d=d)
        self.assertIn("—", body)
        self.assertNotIn("<td></td>", body)

    def test_no_external_urls_or_embedded_active_content(self):
        aid = str(report_files.assets_from_report(REPORT)[0]["asset_id"])
        paths = [("/", ""), ("/assets", ""), ("/assets", "variant=all&group=tokens"),
                 ("/assets", "variant=excl_low&group=nfts"), ("/assets", "variant=both&group=other"),
                 ("/lots", ""), ("/lots", "asset=" + aid), ("/sources", ""), ("/missing", ""),
                 ("/assets", "variant=bad"), ("/assets", "group=bad"), ("/lots", "asset=abc")]
        for path, query in paths:
            _, body = self.page(path, query)
            for value in re.findall(r'(?:href|src|action)="([^"]*)"|url\(([^)]*)\)', body, re.I):
                url = next((part for part in value if part), "").strip("'\" ")
                if re.match(r"https?://", url):
                    self.assertTrue(url.startswith("https://basescan.org/"), url)
            self.assertNotRegex(body, r"(?i)<script\s+src|<link\b|@import|<img\b|<iframe\b|<form\b")
            for script in re.findall(r"<script\b[^>]*>(.*?)</script>", body, re.I | re.S):
                self.assertNotRegex(script, r"(?i)fetch\s*\(|XMLHttpRequest|WebSocket|eval\s*\(|innerHTML|http://|https://")

    def test_excluded_reasons_render_for_populated_and_empty_cases(self):
        d, _ = synthetic_both_reasons()
        _, body = self.page("/", d=d)
        self.assertIn("unmarked", body)
        self.assertIn("low_confidence", body)
        self.assertIn('class="excluded"', body)
        self.assertIn('title="exact: 8"', body)
        self.assertIn("1 assets", body)
        self.assertIn(">none</p>", body)

    def test_footer_identity_on_success_and_error_pages(self):
        for path, query in (("/", ""), ("/assets", ""), ("/lots", ""), ("/sources", ""), ("/missing", ""), ("/assets", "variant=bad")):
            _, body = self.page(path, query)
            self.assertIn("Not financial or tax advice", body)
            self.assertIn("user_default", body)
            self.assertNotIn("julius", body.lower())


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
                             "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; connect-src 'none'; img-src 'none'")
            for directive in ("default-src 'none'", "base-uri 'none'", "form-action 'none'", "connect-src 'none'"):
                self.assertIn(directive, normalized["content-security-policy"])
            self.assertNotRegex(normalized["content-security-policy"], r"https?://|\*\s*(?:;|$)")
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
