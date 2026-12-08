"""Pure HTML pages for the canonical P5 report dict; this module never reads a database."""
import datetime as dt
import html
import json
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
from urllib.parse import parse_qs, quote
from zoneinfo import ZoneInfo

from . import report, report_files


def _e(value):
    """Escape report and request strings for safe HTML text and attribute contexts."""
    return html.escape("" if value is None else str(value), quote=True)


def _decimal(s):
    """Parse a report decimal string without introducing binary floating point."""
    return Decimal(str(s))


def _fixed(d):
    """Return a non-scientific decimal with grouped integer digits."""
    if d == 0:
        d = abs(d)
    raw = format(d, "f")
    whole, dot, frac = raw.partition(".")
    sign = "-" if whole.startswith("-") else ""
    digits = whole[1:] if sign else whole
    grouped = ""
    while len(digits) > 3:
        grouped = "," + digits[-3:] + grouped
        digits = digits[:-3]
    return sign + digits + grouped + (("." + frac) if dot else "")


def fmt_usdc(s):
    """Format a USDC report string to two places using decimal half-even rounding."""
    d = _decimal(s)
    with localcontext() as ctx:
        ctx.prec = max(50, len(d.as_tuple().digits) + abs(d.as_tuple().exponent) + 8)
        rounded = d.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
    if rounded == 0:
        rounded = abs(rounded)
    return _fixed(rounded)


def fmt_usdc_signed(s):
    """Format USDC to two places and prefix positive or negative values with a sign."""
    d = _decimal(s)
    formatted = fmt_usdc(s)
    if d > 0:
        return "+" + formatted
    if d < 0:
        return "-" + formatted.lstrip("-")
    return formatted


def _significant(d, digits):
    """Round a Decimal to a requested number of significant digits."""
    if d == 0:
        return d
    exponent = d.copy_abs().adjusted() - digits + 1
    quantum = Decimal(1).scaleb(exponent)
    with localcontext() as ctx:
        ctx.prec = max(50, len(d.as_tuple().digits) + abs(exponent) + digits + 8)
        return d.quantize(quantum, rounding=ROUND_HALF_EVEN)


def _trim(d):
    """Render a finite Decimal without exponent notation or insignificant zeros."""
    text = _fixed(d)
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def fmt_price(s):
    """Format a per-unit USDC price to at most six significant digits."""
    return _trim(_significant(_decimal(s), 6))


def fmt_qty(s):
    """Format token quantities to four decimals or six significant digits when tiny."""
    d = _decimal(s)
    if d.copy_abs() >= 1:
        with localcontext() as ctx:
            ctx.prec = max(50, len(d.as_tuple().digits) + abs(d.as_tuple().exponent) + 8)
            d = d.quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN)
    else:
        d = _significant(d, 6)
    return _trim(d)


def _formatted(s, formatter=fmt_usdc, extra=""):
    """Wrap a formatted report number with its escaped exact report representation."""
    if s is None or s == "":
        return dash()
    exact = str(s)
    try:
        shown = formatter(exact)
    except (InvalidOperation, ValueError):
        shown = exact
    return '<span{} title="exact: {}">{}</span>'.format(extra, _e(exact), _e(shown))


def pnl(s):
    """Render signed USDC PnL with a text sign and a semantic color class."""
    if s is None or s == "":
        return dash()
    value = _decimal(s)
    cls = "pos" if value > 0 else "neg" if value < 0 else "zero"
    return _formatted(s, fmt_usdc_signed, ' class="pnl {}"'.format(cls))


def short_hash(h):
    """Shorten long hashes while retaining their prefix and final four characters."""
    text = "" if h is None else str(h)
    return text if len(text) <= 12 else text[:6] + "…" + text[-4:]


def link_tx(h, url):
    """Link a transaction only when its URL is on the BaseScan transaction path."""
    text = short_hash(h)
    exact = _e(h)
    if isinstance(url, str) and url.startswith("https://basescan.org/tx/"):
        return '<a class="mono" href="{}" title="{}">{}</a>'.format(_e(url), exact, _e(text))
    return '<span class="mono" title="{}">{}</span>'.format(exact, _e(text))


def link_addr(a):
    """Link only a full 20-byte hexadecimal address to its BaseScan address page."""
    text = "" if a is None else str(a)
    if re.fullmatch(r"0x[0-9a-fA-F]{40}", text):
        return '<a class="mono" href="https://basescan.org/address/{}">{}</a>'.format(_e(text), _e(text))
    return '<span class="mono">{}</span>'.format(_e(text))


def dash(title=None):
    """Render a missing report value as a muted em dash with optional status title."""
    attr = ' title="{}"'.format(_e(title)) if title else ""
    return '<span class="muted"{}>—</span>'.format(attr)


def _text(value, status=None):
    """Escape report text or render a missing text field as a muted, titled dash."""
    if value is None or value == "":
        return _missing(None, status)
    return _e(value)


def _missing(value, status=None):
    """Render a report value or a titled muted dash plus its short status label."""
    if value is not None and value != "":
        return value
    if not status:
        return dash()
    return dash(status) + ' <span class="muted status">{}</span>'.format(_e(status))


def _pt(value):
    """Convert the report UTC timestamp to Pacific Time or return unavailable."""
    try:
        return dt.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=dt.timezone.utc).astimezone(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d %H:%M:%S %Z")
    except (TypeError, ValueError):
        return "unavailable"


def _table(headers, rows):
    """Render a responsive table from already escaped or trusted markup cells."""
    head = "".join('<th scope="col">{}</th>'.format(x) for x in headers)
    body = "".join("<tr>{}</tr>".format("".join("<td>{}</td>".format(c) for c in row)) for row in rows)
    return '<div class="table-wrap"><table><thead><tr>{}</tr></thead><tbody>{}</tbody></table></div>'.format(head, body)


def _layout(d, info, title, content, status=200, content_type="text/html; charset=utf-8"):
    """Wrap a page in the shared responsive theme, navigation, source banner, and disclaimer."""
    disclaimer = d.get("disclaimer") or report.DISCLAIMER
    engine = d.get("engine", {}).get("engine_md5", "")
    asof = d.get("as_of_block", info.get("as_of_block", ""))
    stamp = d.get("as_of_block_time_utc")
    report_md5 = info.get("report_md5", d.get("report_md5", ""))
    engine_md5 = info.get("engine_md5", engine)
    role_warning = ('<p class="warning">Warning: the database role used by this UI can write; it should be SELECT-only (read-only).</p>'
                    if info.get("role_can_write") else "")
    nav_items = (("/", "Overview"), ("/assets", "Assets"), ("/lots", "Lots and disposals"),
                 ("/sources", "Sources"), ("/report.json", "report.json"))
    nav = "".join('<a class="nav-link{}" href="{}"{}>{}</a>'.format(
        " current" if title == label or (path == "/" and title == "Overview") else "", path,
        ' aria-current="page"' if title == label or (path == "/" and title == "Overview") else "", label)
        for path, label in nav_items)
    banner = ('<aside class="source"><span class="chip">{}</span><span class="chip">as-of block {}</span>'
              '<span class="chip">{} UTC / {} PT</span><span class="chip">report md5 <span title="{}">{}</span></span>'
              '<span class="chip">engine md5 <span title="{}">{}</span></span><span class="chip">Owner: user_default</span></aside>'
              .format(_e(info.get("mode", "unknown")), _e(asof), _e(stamp or "unavailable"), _e(_pt(stamp)), _e(report_md5), _e(short_hash(report_md5)),
                      _e(engine_md5), _e(short_hash(engine_md5))))
    css = """
:root{color-scheme:light dark;--bg:#f5f7fa;--text:#17212b;--card:#fff;--border:#d7dee7;--muted:#657386;--link:#1457a6;--pos:#087443;--neg:#bd3038;--warn:#fff1cf;--warntext:#744a00;--soft:#edf1f5}
@media(prefers-color-scheme:dark){:root{--bg:#111820;--text:#e7edf4;--card:#1b2631;--border:#3a4857;--muted:#a6b2c0;--link:#8fc4ff;--pos:#64dda1;--neg:#ff858b;--warn:#48391c;--warntext:#ffe2a0;--soft:#202c38}}
*{box-sizing:border-box}body{font:15px system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;max-width:1280px;margin:0 auto;padding:1.2rem;color:var(--text);background:var(--bg)}
a{color:var(--link)}header h1{margin:.25rem 0 1rem}nav{display:flex;gap:.5rem;flex-wrap:wrap;margin:1rem 0}.nav-link{padding:.45rem .8rem;border:1px solid var(--border);border-radius:999px;text-decoration:none;background:var(--card)}.nav-link.current{background:var(--link);color:var(--bg);font-weight:650}
.source{display:flex;gap:.4rem;flex-wrap:wrap;align-items:center;color:var(--muted);font-size:.82rem;margin:.8rem 0 1.2rem}.chip{padding:.22rem .5rem;background:var(--soft);border-radius:999px;overflow-wrap:anywhere}.warning{padding:.75rem 1rem;background:var(--warn);color:var(--warntext);border-radius:.5rem;font-weight:650}
.lead{color:var(--muted);margin:.2rem 0 1.3rem}.variant{margin:1.7rem 0}.variant h2{margin-bottom:.8rem}.cards{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:.7rem}.card{background:var(--card);border:1px solid var(--border);border-radius:.7rem;padding:1rem;min-width:0}.card h3{font-size:.88rem;line-height:1.3;margin:0 0 .8rem}.amount{font-size:clamp(1.25rem,2vw,1.85rem);font-weight:700;font-variant-numeric:tabular-nums;overflow-wrap:anywhere}.unit{font-size:.76rem;color:var(--muted);margin-left:.2rem}.caption{font-size:.74rem;color:var(--muted);line-height:1.4;margin:.65rem 0 0}.counts{font-size:.84rem;color:var(--muted);margin:.7rem 0}
.pnl.pos{color:var(--pos)}.pnl.neg{color:var(--neg)}.pnl.zero{color:var(--muted)}.muted{color:var(--muted)}.excluded{opacity:.83;background:var(--soft);padding:1rem;border:1px solid var(--border);border-radius:.7rem;margin:1.5rem 0}.excluded .card{background:var(--bg)}.reason{margin:1rem 0}.reason h4{margin:.2rem 0 .5rem}.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;overflow-wrap:anywhere}.table-wrap{overflow:auto;max-height:75vh;margin:.55rem 0 1.4rem}table{border-collapse:collapse;width:100%;background:var(--card);font-size:.9rem}th,td{border-bottom:1px solid var(--border);padding:.5rem .6rem;text-align:left;vertical-align:top}th{position:sticky;top:0;background:var(--soft);z-index:1}td.num{text-align:right;font-variant-numeric:tabular-nums}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:var(--card);padding:.8rem;border-radius:.5rem}details{margin:.8rem 0}summary{cursor:pointer;font-weight:600}footer{border-top:1px solid var(--border);margin-top:2rem;padding:1rem 0;color:var(--muted)}
@media(max-width:720px){body{padding:.8rem}.cards{grid-template-columns:repeat(2,minmax(0,1fr))}table{font-size:.8rem}.mono{overflow-wrap:anywhere}}@media(max-width:420px){.cards{grid-template-columns:1fr}.source{font-size:.75rem}}
"""
    page = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>{}</title><style>{}</style></head><body><header><h1>{}</h1><nav>{}</nav>{}{}</header><main>{}</main><footer>{}</footer></body></html>')
    return status, content_type, page.format(_e(title), css, _e(title), nav, banner, role_warning, content, _e(disclaimer)).encode("utf-8")


def _overview(d, info):
    """Render the summary cards, excluded basis evidence, and exact report escape hatches."""
    out = []
    block = d.get("as_of_block", "")
    stamp = d.get("as_of_block_time_utc") or "unavailable"
    ledger_rows = d.get("ledger_rows_at_or_before_as_of", d.get("ledger_rows", ""))
    engine = d.get("engine", {}).get("engine_md5", "")
    out.append('<p class="lead">Report for user_default · as of block {} ({} / {})</p>'.format(
        _e(block), _e(stamp), _e(_pt(stamp))))
    labels = (("open_basis_usdc", "Total cost basis", False), ("market_value_usdc", "Market value", False),
              ("realized_usdc", "Realized PnL", True), ("unrealized_usdc", "Unrealized PnL", True),
              ("total_usdc", "Total PnL (report total_usdc = realized + unrealized)", True))
    variant_labels = {"all": "All marks", "excl_low": "Excluding low-confidence marks (excl_low)"}
    for variant in report.VARIANTS:
        totals = d["totals"][variant]
        out.append('<section class="variant"><h2>{}</h2><div class="cards">'.format(_e(variant_labels.get(variant, variant))))
        for key, label, is_pnl in labels:
            raw = totals.get(key)
            value = pnl(raw) if is_pnl else _formatted(raw, fmt_usdc, ' class="value"')
            value = _missing(value if raw is not None and raw != "" else None)
            caption = "FIFO engine {} over {} ledger rows to block {}".format(short_hash(engine), ledger_rows, block)
            if key in ("market_value_usdc", "unrealized_usdc"):
                caption += " · marks: p3_mark@{}, per-asset mark_source on Assets".format(block)
            out.append('<article class="card"><h3>{}</h3><div class="amount">{}<span class="unit">USDC</span></div><p class="caption">{}</p></article>'.format(
                _e(label), value, _e(caption)))
        out.append("</div><p class=\"counts\">" + " · ".join(
            '{}: {}'.format(_e(k), _e(totals.get(k, "—") if totals.get(k) is not None else "—"))
            for k in ("unmarked_lots", "low_excluded", "pending_lots_open", "pending_disposals")) + "</p></section>")
    out.append('<section class="excluded"><h2>Excluded from the totals above</h2><p class="muted">These assets have open basis that is NOT in market value or unrealized, or lots/disposals still pending. Reasons are the report\'s own.</p>')
    asset_rows = {str(x["asset_id"]): x for x in report_files.assets_from_report(d)}
    for variant in report.VARIANTS:
        for reason in report.EXCL_REASONS:
            item = d["totals"][variant]["excluded_open_basis_usdc"][reason]
            out.append('<section class="reason"><h3>[{}] excluded open basis · <code>{}</code>: {} USDC · {} assets</h3>'.format(
                _e(variant), _e(reason), _formatted(item.get("basis_usdc")), _e(item.get("count", 0))))
            out.append('<span hidden>[{}] excluded open basis, {}: {} USDC, {} assets</span>'.format(
                _e(variant), _e(reason), _e(item.get("basis_usdc", "—")), _e(item.get("count", "—"))))
            rows = []
            for excluded in item.get("assets", []):
                aid = str(excluded.get("asset_id", ""))
                asset = asset_rows.get(aid, {})
                symbol = excluded.get("symbol")
                label = '{} ({})'.format(_e(aid), _e(symbol or "—"))
                link = '<a href="/assets#asset-{}">{}</a>'.format(_e(aid), label)
                cost = asset.get(variant + "_cost_basis")
                mark = asset.get("mark_price_source")
                status = asset.get(variant + "_value_status")
                rows.append([link, _formatted(cost), _e(mark) if mark else dash(),
                             _e(status) if status else dash()])
            if rows:
                out.append(_table(["Asset", "cost_basis", "mark_source", "status"], rows))
            else:
                out.append('<p class="muted">none</p>')
            out.append("</section>")
    out.append('<p class="counts">Pending lots open: {} · Pending disposals: {}</p>'.format(
        _e(d["totals"][report.VARIANTS[0]].get("pending_lots_open", "—")),
        _e(d["totals"][report.VARIANTS[0]].get("pending_disposals", "—"))))
    out.append('<p>NFTs: {}</p></section>'.format(_e(d.get("nfts", {}).get("line", "—"))))
    out.append('<p><a class="nav-link" href="/report.json">Open complete report.json</a></p>')
    out.append('<details><summary>Complete totals from report.json</summary><pre>{}</pre></details>'.format(
        _e(json.dumps(d["totals"], indent=1, sort_keys=True))))
    out.append('<details><summary>Report lines</summary><pre>{}</pre></details>'.format(
        _e("\n".join(report.human_lines(d)))))
    return _layout(d, info, "Overview", "".join(out))


def _assets(d, info, query):
    """Render sidecar-equivalent asset rows with formatted numbers and missing-value status."""
    params = parse_qs(query, keep_blank_values=True)
    variant = params.get("variant", ["both"])[0]
    group = params.get("group", ["all"])[0]
    if variant not in ("all", "excl_low", "both") or group not in ("tokens", "nfts", "other", "all"):
        return _error(d, info, "Bad query value", 400)
    variants = report.VARIANTS if variant == "both" else (variant,)
    rows = []
    for a in report_files.assets_from_report(d):
        if group != "all" and a["group"] != group:
            continue
        aid = str(a["asset_id"])
        asset = '<a id="asset-{}" href="/lots?asset={}">{} ({})</a>'.format(_e(aid), _e(quote(aid)), _e(a["symbol"]), _e(aid))
        base = [asset, _text(a.get("group_label")), _formatted(a.get("qty_held"), fmt_qty)]
        for v in variants:
            status = a.get(v + "_value_status")
            base.extend([_formatted(a.get(v + "_cost_basis")), _missing(_formatted(a.get(v + "_mark_price"), fmt_price) if a.get(v + "_mark_price") is not None else None, status),
                         _text(a.get("mark_price_source"), status),
                         _missing(_formatted(a.get(v + "_market_value")) if a.get(v + "_market_value") is not None else None, status),
                         _missing(_formatted(a.get(v + "_unrealized")) if a.get(v + "_unrealized") is not None else None, status),
                         _formatted(a.get(v + "_realized")), _text(status)])
        rows.append(base)
    headers = ["Asset", "Group", "qty_held"]
    for v in variants:
        headers.extend([v + " cost_basis", v + " mark_price", v + " MARK SOURCE", v + " market_value",
                        v + " unrealized", v + " realized", v + " value status"])
    content = '<p>Variant: {} | Group: {}</p>'.format(_e(variant), _e(group)) + _table([_e(x) for x in headers], rows)
    return _layout(d, info, "Assets", content)


def _tx(value, url):
    """Render a transaction hash through the BaseScan URL allowlist."""
    return link_tx(value, url)


def _lots(d, info, query):
    """Render source lots and disposals, optionally restricted to a decimal asset id."""
    params = parse_qs(query, keep_blank_values=True)
    asset = params.get("asset", [""])[0]
    if asset and not asset.isdigit():
        return _error(d, info, "Asset must contain digits only", 400)
    lots = [x for x in d["lots"] if not asset or str(x["asset_id"]) == asset]
    disposals = [x for x in d["disposals"] if not asset or str(x["asset_id"]) == asset]
    lot_headers = ("lot_id", "asset_id", "kind", "status", "block", "block_time_utc", "tx_hash", "log_index", "qty_opened",
                   "qty_remaining", "basis_usdc / basis_status", "basis_remaining_usdc", "price_usdc / price_status", "price_source", "price_id", "confidence_label")
    lot_rows = []
    for x in lots:
        lot_rows.append([_text(x.get("lot_id")), _text(x.get("asset_id")), _text(x.get("kind")), _text(x.get("status")), _text(x.get("block")),
                         _text(x.get("block_time_utc")), _tx(x.get("tx_hash"), x.get("basescan")), _text(x.get("log_index")),
                         _formatted(x.get("qty_opened"), fmt_qty), _formatted(x.get("qty_remaining"), fmt_qty),
                         _missing(_formatted(x.get("basis_usdc")) if x.get("basis_usdc") is not None else None, x.get("basis_status")),
                         _formatted(x.get("basis_remaining_usdc")),
                         _missing(_formatted(x.get("price_usdc"), fmt_price) if x.get("price_usdc") is not None else None, x.get("price_status")),
                         _text(x.get("price_source")), _text(x.get("price_id")), _text(x.get("confidence_label"))])
    disp_headers = ("disposal_id", "lot_id", "asset_id", "kind", "block", "tx_hash", "qty", "proceeds", "cost", "realized", "price_source", "price_id")
    disp_rows = []
    for x in disposals:
        disp_rows.append([_text(x.get("disposal_id")), _text(x.get("lot_id")), _text(x.get("asset_id")), _text(x.get("kind")), _text(x.get("block")),
                          _tx(x.get("tx_hash"), x.get("basescan")), _formatted(x.get("qty"), fmt_qty),
                          _missing(_formatted(x.get("proceeds_usdc")) if x.get("proceeds_usdc") is not None else None, x.get("proceeds_status")),
                          _missing(_formatted(x.get("cost_usdc")) if x.get("cost_usdc") is not None else None, x.get("cost_status")),
                          _missing(pnl(x.get("realized_usdc")) if x.get("realized_usdc") is not None else None, x.get("realized_status")),
                          _text(x.get("price_source")), _text(x.get("price_id"))])
    content = "<h2>Lots</h2>" + _table([_e(x) for x in lot_headers], lot_rows)
    content += "<h2>Disposals</h2>" + _table([_e(x) for x in disp_headers], disp_rows)
    return _layout(d, info, "Lots and disposals", content)


def _sources(d, info):
    """Render marks, source counts, report checks, and provenance statements."""
    marks = []
    symbols = {str(a["asset_id"]): a["symbol"] for a in report_files.assets_from_report(d)}
    for aid in sorted(d.get("asset_marks", {}), key=int):
        x = d["asset_marks"][aid]
        marks.append([_text(aid), _text(symbols.get(str(aid))), _text(x.get("status")),
                      _formatted(x.get("price_usdc"), fmt_price), _text(x.get("source")),
                      _text(x.get("confidence_label")), _text(x.get("price_id")), _text(x.get("reason"))])
    counts = {}
    for item in list(d.get("lots", [])) + list(d.get("disposals", [])):
        key = item.get("price_source") or "(none)"
        counts[key] = counts.get(key, 0) + 1
    count_rows = [[_e(k), _formatted(counts[k], fmt_qty)] for k in sorted(counts)]
    checks = [[_e(k), _e(json.dumps(v, sort_keys=True, ensure_ascii=True))] for k, v in sorted(d.get("checks", {}).items())]
    rec = d.get("reconciliation", {})
    checks.extend([[_e("reconciliation.acceptance"), _e(rec.get("acceptance", "—"))],
                   [_e("reconciliation.total_residual"), _formatted(rec.get("total_residual"))]])
    content = ('<h2>p3_mark rows</h2>' + _table(["asset_id", "symbol", "status", "price_usdc", "source", "confidence_label", "price_id", "reason"], marks) +
               '<h2>Distinct price_source counts</h2>' + _table(["price_source", "lots and disposals"], count_rows) +
               '<p>Every number comes from report.json computed by cryptopnl/report.py (FIFO engine over the ledger; marks from p3_mark at the as-of block). '
               'The UI never reads pnl_snapshot.</p><h2>Checks and reconciliation</h2>' + _table(["Check", "Value"], checks) +
               '<h2>Report identity</h2>' + _table(["Field", "Value"], [["engine_md5", _e(d.get("engine", {}).get("engine_md5", "—"))],
                 ["report_md5", _e(d.get("report_md5", "—"))], ["ledger_rows", _e(d.get("ledger_rows", "—"))],
                 ["ledger_rows_at_or_before_as_of", _e(d.get("ledger_rows_at_or_before_as_of", "—"))]]))
    return _layout(d, info, "Sources", content)


def _error(d, info, message, status):
    """Render a normal shared page shell for invalid queries and unknown paths."""
    return _layout(d, info, "Request error", "<p>{}</p>".format(_e(message)), status)


def render(d, path, query, info):
    """Render one pure report page as (HTTP status, content type, UTF-8 body bytes)."""
    if path == "/":
        return _overview(d, info)
    if path == "/assets":
        return _assets(d, info, query)
    if path == "/lots":
        return _lots(d, info, query)
    if path == "/sources":
        return _sources(d, info)
    if path == "/report.json":
        return 200, "application/json", json.dumps(d, indent=1, sort_keys=True).encode("utf-8")
    return _error(d, info, "Page not found", 404)
