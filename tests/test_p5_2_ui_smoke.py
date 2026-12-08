"""P5.2 local UI smoke and read-only DB-mode checks; no external services are used."""
import errno
import hashlib
import html
import json
import os
import shutil
import socket
import subprocess
import sys
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from cryptopnl import report
from cryptopnl.ui import DbSource

ROOT = Path(__file__).resolve().parents[1]
REPORT_PATH = ROOT / "docs/evidence/p5_1_report_8453.json"


def _fetch(url):
    """Fetch one local HTTP response with a bounded wait."""
    with urllib.request.urlopen(url, timeout=5) as response:
        return response.status, response.read()


class UiSmoke(unittest.TestCase):
    """Exercise the server process, loopback-only socket, report pages, and shutdown path."""

    def _start(self):
        env = os.environ.copy()
        env["ENVIO_API_TOKEN"] = "x"
        proc = subprocess.Popen(
            [sys.executable, "-m", "cryptopnl.ui", "--report-json",
             "docs/evidence/p5_1_report_8453.json", "--port", "0"],
            cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1)
        try:
            import select
            ready, _, _ = select.select([proc.stdout], [], [], 20)
            if not ready:
                self.fail("server did not print its LISTENING line within 20 seconds; stderr={!r}".format(proc.stderr.read()))
            line = proc.stdout.readline().strip()
            if not line:
                self.fail("server exited before its LISTENING line; stderr={!r}".format(proc.stderr.read()))
            self.assertRegex(line, r"^LISTENING http://127\.0\.0\.1:\d+/ ")
            port = int(line.split("127.0.0.1:", 1)[1].split("/", 1)[0])
            return proc, port
        except BaseException:
            proc.kill()
            proc.wait(timeout=5)
            raise

    def test_report_pages_and_loopback_lifecycle(self):
        proc = None
        port = None
        test_ok = False
        try:
            proc, port = self._start()
            base = "http://127.0.0.1:{}".format(port)
            stored = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
            pages = {}
            for path in ("/", "/assets", "/lots?asset=28", "/sources", "/report.json", "/healthz"):
                status, body = _fetch(base + path)
                self.assertEqual(status, 200, path)
                pages[path] = body.decode("utf-8")

            overview = pages["/"]
            # The overview's complete totals block is rendered from the stored report dict verbatim.
            totals_json = html.escape(json.dumps(stored["totals"], indent=1, sort_keys=True))
            self.assertIn(totals_json, overview)
            for variant in ("all", "excl_low"):
                total = stored["totals"][variant]
                for key in ("realized_usdc", "unrealized_usdc", "total_usdc", "market_value_usdc", "open_basis_usdc",
                            "unmarked_lots", "low_excluded", "pending_lots_open", "pending_disposals"):
                    self.assertIn(str(total[key]), overview, "{}.{}".format(variant, key))
                excluded = total["excluded_open_basis_usdc"]
                for reason in ("unmarked", "low_confidence"):
                    item = excluded[reason]
                    if variant == "excl_low" and reason == "low_confidence":
                        self.assertEqual(item["basis_usdc"], "12.33008484242933212435374013419869203467544524078")
                        self.assertEqual(item["count"], 4)
                        self.assertEqual([x["symbol"] for x in item["assets"]], ["KEK", "FUD", "FOMO", "ALPHA"])
                    else:
                        self.assertEqual(item["basis_usdc"], "0")
                        self.assertEqual(item["count"], 0)
                        self.assertEqual(item["assets"], [])
            for path in ("/", "/assets", "/lots?asset=28", "/sources"):
                self.assertIn("Not financial or tax advice", pages[path], path)
            self.assertEqual(json.loads(pages["/report.json"])["report_md5"], "f14fb636d260bc849959a28a99badda5")
            health = json.loads(pages["/healthz"])
            self.assertEqual(health["bound"], "127.0.0.1:{}".format(port))
            self.assertIs(health["read_only"], True)

            if shutil.which("lsof"):
                result = subprocess.run(["lsof", "-nP", "-iTCP", "-sTCP:LISTEN", "-a", "-p", str(proc.pid)],
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                listeners = [line.rsplit(None, 2)[-2] for line in result.stdout.splitlines() if " (LISTEN)" in line]
                self.assertTrue(listeners, result.stdout)
                self.assertEqual(listeners, ["127.0.0.1:{}".format(port)])
                self.assertFalse(any(x.startswith(("*:", "0.0.0.0:", "[::]:")) for x in listeners))

            # A UDP route lookup reveals a local interface address without sending any packet.
            local_ipv4 = None
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                    probe.connect(("192.0.2.1", 9))
                    address = probe.getsockname()[0]
                    if not address.startswith("127."):
                        local_ipv4 = address
            except OSError:
                pass
            if local_ipv4:
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                    sock.settimeout(2)
                    self.assertEqual(sock.connect_ex((local_ipv4, port)), errno.ECONNREFUSED)
            test_ok = True
        finally:
            if proc is not None:
                if test_ok:
                    proc.terminate()
                else:
                    proc.kill()
                try:
                    proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
                    if test_ok:
                        self.fail("server did not stop after SIGTERM")
                if test_ok:
                    self.assertEqual(proc.returncode, 0, proc.stderr.read())
                    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                        sock.settimeout(1)
                        self.assertEqual(sock.connect_ex(("127.0.0.1", port)), errno.ECONNREFUSED)
                proc.stdout.close()
                proc.stderr.close()

    def test_nonlocal_and_nonliteral_hosts_are_refused_before_file_read(self):
        for host in ("0.0.0.0", "::", "192.168.1.5", "localhost"):
            with self.subTest(host=host):
                missing = "missing-ui-report-{}.json".format(host.replace(":", "_").replace(".", "_"))
                proc = subprocess.run(
                    [sys.executable, "-m", "cryptopnl.ui", "--host", host, "--report-json", missing],
                    cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=10)
                self.assertEqual(proc.returncode, 2)
                self.assertIn("Bind refused", proc.stderr)
                self.assertNotIn("Unable to load report source", proc.stderr)


try:
    from tests import test_p4_db as T
except Exception:
    T = None


if T is not None:
    class UiDbMode(T.P4Db):
        """Check the database source against the P4 unit fixture using a recording connection."""
        def test_rebuild_roundtrip_incremental_snapshot_reconcile(self):
            pass  # covered by P4Db

        def test_db_source_is_read_only_and_hides_connection_configuration(self):
            self.setup_engine()
            expected = report.compute(self.c, T.C, 6)[0]
            expected["report_md5"] = report.report_md5(expected)
            real_connect = __import__("cryptopnl.db", fromlist=["connect"]).connect
            recording = {"sql": [], "commits": 0, "connection": None}

            class RecordingConnection:
                """Record SQL and lifecycle calls while delegating to a fresh real connection."""
                def __init__(self, conn):
                    self.conn = conn
                    self.closed = False

                def execute(self, sql, *args, **kwargs):
                    recording["sql"].append(str(sql))
                    return self.conn.execute(sql, *args, **kwargs)

                def commit(self):
                    recording["commits"] += 1
                    return self.conn.commit()

                def rollback(self):
                    return self.conn.rollback()

                def close(self):
                    self.closed = True
                    return self.conn.close()

                def __getattr__(self, name):
                    return getattr(self.conn, name)

            def connect():
                recording["connection"] = RecordingConnection(real_connect())
                return recording["connection"]

            with mock.patch("cryptopnl.db.connect", side_effect=connect):
                source = DbSource(T.C, 6)
            self.assertEqual(source.report(), expected)
            self.assertEqual(report.report_md5(expected), expected["report_md5"])
            self.assertFalse(any("pnl_snapshot" in sql.lower() for sql in recording["sql"]))
            forbidden = ("insert", "update", "delete", "create", "alter", "drop", "truncate", "commit", "grant")
            for sql in recording["sql"]:
                first = sql.lstrip().split(None, 1)[0].rstrip("; ").lower()
                self.assertNotIn(first, forbidden, sql)
            self.assertEqual(recording["commits"], 0)
            self.assertTrue(recording["connection"].closed)
            desc = source.describe()
            serialized = json.dumps(desc, sort_keys=True).lower()
            self.assertNotIn("password", serialized)
            dsn = os.environ.get("CRYPTOPNL_DSN", "")
            if dsn:
                self.assertNotIn(dsn, serialized)
            self.assertIsInstance(desc["role_can_write"], bool)
else:
    class UiDbMode(unittest.TestCase):
        @unittest.skip("tests.test_p4_db is unavailable")
        def test_db_source_is_read_only_and_hides_connection_configuration(self):
            pass


if __name__ == "__main__":
    unittest.main()
