"""P5.2 stage 1: bind policy, safe source description, and local HTTP behavior."""
import http.client
import json
import os
import threading
import unittest

from cryptopnl import report
from cryptopnl.ui import BindRefused, FileSource, make_server, validate_bind, validate_port


REPORT_PATH = os.path.join(os.path.dirname(__file__), "..", "docs", "evidence", "p5_1_report_8453.json")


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
        server = make_server("127.0.0.1", 0, source)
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
