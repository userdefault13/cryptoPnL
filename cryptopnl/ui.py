"""Read-only local HTTP UI for a P5 report; binding is limited to loopback or Tailscale IPv4."""
import argparse
import http.server
import ipaddress
import json
import os
import re
import signal
import sys
from urllib.parse import parse_qsl, urlsplit

class BindRefused(ValueError):
    """The requested address is outside the explicitly allowed local ranges."""


def validate_bind(host):
    """Allow only the loopback literal or an IPv4 address in Tailscale CGNAT."""
    if not isinstance(host, str) or not host or host != host.strip():
        raise BindRefused("host must be an allowed IPv4 literal")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        raise BindRefused("host must be an allowed IPv4 literal")
    if address.version == 4 and (host == "127.0.0.1" or address in ipaddress.ip_network("100.64.0.0/10")):
        return host
    raise BindRefused("host must be 127.0.0.1 or an IPv4 address in 100.64.0.0/10")


def validate_port(port):
    """Accept an integer TCP port, including zero for an ephemeral test port."""
    if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= 65535:
        raise ValueError("port must be an integer from 0 through 65535")
    return port


class FileSource:
    """Reload a canonical report dict from a local JSON file."""
    def __init__(self, path):
        self.path = os.fspath(path)
        self._report = None
        self.reload()

    def reload(self):
        from . import report
        with open(self.path, "r", encoding="utf-8") as f:
            d = json.load(f)
        report.assert_no_floats(d)
        self._report = d
        return d

    def report(self):
        """Return the currently cached report dict."""
        if self._report is None:
            return self.reload()
        return self._report

    def describe(self):
        """Identify the local report without exposing unrelated process configuration."""
        from . import report
        d = self.report()
        return {"mode": "file", "path": self.path, "report_md5": d.get("report_md5"),
                "recomputed_report_md5": report.report_md5(d)}


class DbSource:
    """Recompute and cache a P5 report inside PostgreSQL read-only transactions."""
    def __init__(self, chain=8453, as_of=None):
        self.chain = chain
        self.as_of = as_of
        self._report = None
        self._database = None
        self._role_can_write = None
        self.reload()

    def reload(self):
        """Recompute the report and read safe database metadata; never commit or retain a connection."""
        from . import db, report
        from .config import DSN
        if _dsn_contains_password(DSN):
            raise ValueError("database password must be provided through PGPASSWORD, not the DSN")
        conn = db.connect()
        try:
            d = report.compute(conn, self.chain, self.as_of)[0]
            d["report_md5"] = report.report_md5(d)
            conn.rollback()
            conn.execute("SET TRANSACTION READ ONLY")
            self._database = conn.execute("SELECT current_database()").fetchone()[0]
            self._role_can_write = bool(conn.execute(
                "SELECT has_table_privilege(current_user, 'ledger_entry', 'INSERT,UPDATE,DELETE')"
            ).fetchone()[0])
            conn.rollback()
            self._report = d
            return d
        finally:
            conn.rollback()
            conn.close()

    def report(self):
        """Return the currently cached report dict."""
        if self._report is None:
            return self.reload()
        return self._report

    def describe(self):
        """Return report identity and write-privilege status, never connection details."""
        d = self.report()
        return {"mode": "db", "database": self._database, "as_of_block": d.get("as_of_block"),
                "engine_md5": d.get("engine", {}).get("engine_md5"), "report_md5": d.get("report_md5"),
                "role_can_write": self._role_can_write}


def _dsn_contains_password(dsn):
    """Detect password-bearing libpq URI or keyword DSNs without exposing their values."""
    text = str(dsn)
    if "://" in text:
        parsed = urlsplit(text)
        if parsed.password is not None or any(k.lower() in ("password", "passfile") for k, _ in parse_qsl(parsed.query)):
            return True
    return re.search(r"(?:^|\s)(?:password|passfile)\s*=", text, re.IGNORECASE) is not None


def pages(path, query):
    """Stage 1 placeholder page; stage 2 replaces this renderer with report views."""
    body = ('<!doctype html><html><head><meta charset="utf-8"><title>cryptoPnL</title></head>'
            '<body><main><h1>user_default: P5.2 UI (stage 1)</h1>'
            '<footer>Not financial or tax advice.</footer></main></body></html>')
    return 200, "text/html; charset=utf-8", body.encode("utf-8")


def _host_part(value):
    """Return a syntactically plain host header's host component, or None if malformed."""
    if not value or value != value.strip() or any(c in value for c in "@,/\\"):
        return None
    try:
        parsed = urlsplit("//" + value)
        if parsed.username is not None or parsed.password is not None or parsed.path or parsed.query or parsed.fragment:
            return None
        host = parsed.hostname
        if host is None:
            return None
        # Accessing port rejects malformed/non-numeric/out-of-range suffixes.
        parsed.port
        return host.lower()
    except ValueError:
        return None


def make_server(host, port, source):
    """Build one threaded server socket after strict address and port validation."""
    host = validate_bind(host)
    port = validate_port(port)

    class LocalHTTPServer(http.server.ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request, client_address):
            return

    class Handler(http.server.BaseHTTPRequestHandler):
        """Serve read-only routes and suppress access logs that might reveal query data."""
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            return

        def _headers(self, content_type, length=None, extra=()):
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'")
            self.send_header("Referrer-Policy", "no-referrer")
            if length is not None:
                self.send_header("Content-Length", str(length))
            for key, value in extra:
                self.send_header(key, value)

        def _send(self, status, content_type, body=b"", extra=()):
            self.send_response(status)
            self._headers(content_type, len(body), extra)
            self.end_headers()
            if self.command != "HEAD" and body:
                self.wfile.write(body)

        def _host_allowed(self):
            allowed_hosts = {host.lower()}
            if host == "127.0.0.1":
                allowed_hosts.add("localhost")
            return _host_part(self.headers.get("Host")) in allowed_hosts

        def _dispatch(self):
            if not self._host_allowed():
                self._send(421, "text/plain; charset=utf-8", b"Misdirected Request\n")
                return
            try:
                parsed = urlsplit(self.path)
                if parsed.path == "/healthz":
                    payload = {"status": "ok", "bound": "{}:{}".format(host, self.server.server_address[1]),
                               "read_only": True, "source": source.describe()}
                    self._send(200, "application/json; charset=utf-8", json.dumps(payload, sort_keys=True).encode("utf-8"))
                elif parsed.path == "/reload":
                    source.reload()
                    self._send(303, "text/plain; charset=utf-8", b"", (("Location", "/"),))
                else:
                    status, content_type, body = self.server.pages(parsed.path, parsed.query)
                    self._send(status, content_type, body)
            except Exception:
                self._send(500, "text/plain; charset=utf-8", b"Internal Server Error\n")

        def do_GET(self):
            self._dispatch()

        def do_HEAD(self):
            self._dispatch()

        def _not_allowed(self):
            if not self._host_allowed():
                self._send(421, "text/plain; charset=utf-8", b"Misdirected Request\n")
                return
            self._send(405, "text/plain; charset=utf-8", b"Method Not Allowed\n", (("Allow", "GET, HEAD"),))

        def __getattr__(self, name):
            if name.startswith("do_"):
                return self._not_allowed
            raise AttributeError(name)

        do_POST = _not_allowed
        do_PUT = _not_allowed
        do_DELETE = _not_allowed
        do_OPTIONS = _not_allowed
        do_PATCH = _not_allowed
        do_TRACE = _not_allowed
        do_CONNECT = _not_allowed

    server = LocalHTTPServer((host, port), Handler)
    if server.server_address[0] != host:
        server.server_close()
        raise BindRefused("bound address differs from validated host")
    server.pages = pages
    server.source = source
    return server


def main(argv=None):
    """Validate binding before loading a report, then serve until interrupted or terminated."""
    parser = argparse.ArgumentParser(description="Serve the read-only local cryptoPnL report UI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8452)
    parser.add_argument("--report-json")
    parser.add_argument("--chain", type=int, default=8453)
    parser.add_argument("--as-of", type=int)
    args = parser.parse_args(argv)
    try:
        host = validate_bind(args.host)
        port = validate_port(args.port)
    except BindRefused as exc:
        print("Bind refused: {}".format(exc), file=sys.stderr)
        return 2
    except ValueError as exc:
        parser.error(str(exc))
    try:
        source = FileSource(args.report_json) if args.report_json else DbSource(args.chain, args.as_of)
        server = make_server(host, port, source)
    except Exception:
        print("Unable to load report source or bind server.", file=sys.stderr)
        return 1

    def stop_signal(signum, frame):
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, stop_signal)
    try:
        bound_host, bound_port = server.server_address[:2]
        print("LISTENING http://{}:{}/ (read-only; Ctrl-C to stop)".format(bound_host, bound_port), flush=True)
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        signal.signal(signal.SIGTERM, previous)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
