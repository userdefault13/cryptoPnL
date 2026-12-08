"""Pure HTML pages for the canonical P5 report dict; this module never reads a database."""
import datetime as dt
import html
import json
from urllib.parse import parse_qs, quote
from zoneinfo import ZoneInfo

from . import report, report_files


def _e(value):
    """Escape every report- or request-derived string for an HTML text or attribute context."""
    return html.escape("" if value is None else str(value), quote=True)


def _num(value):
    """Show a report number verbatim; the exact string remains visible in the cell."""
    if value is None or value == "":
        return ""
    exact = str(value)
    return '<span class="num" title="exact: {}">{}</span>'.format(_e(exact), _e(exact))


def _num_status(value, status):
    """Keep exact numeric text and its report status together when a row supplies both."""
    number = _num(value)
    ruling = _e(status)
    if number and ruling:
        return number + "<br>" + ruling
    return number or ruling


def _pt(value):
    """Return the report's UTC timestamp in Pacific Time, or a stable unavailable label."""
    try:
        return dt.datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=dt.timezone.utc).astimezone(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d %H:%M:%S %Z")
    except (TypeError, ValueError):
        return "unavailable"


def _table(headers, rows):
    """Render already-escaped cells in a compact accessible table."""
    head = "".join("<th scope=\"col\">{}</th>".format(x) for x in headers)
    body = "".join("<tr>{}</tr>".format("".join("<td>{}</td>".format(c) for c in row)) for row in rows)
    return "<div class=\"table-wrap\"><table><thead><tr>{}</tr></thead><tbody>{}</tbody></table></div>".format(head, body)


def _layout(d, info, title, content, status=200, content_type="text/html; charset=utf-8"):
    """Wrap a page with shared navigation, source identity, warning, style, and disclaimer."""
    disclaimer = d.get("disclaimer") or report.DISCLAIMER
    engine = d.get("engine", {}).get("engine_md5", "")
    asof = d.get("as_of_block", info.get("as_of_block", ""))
    stamp = d.get("as_of_block_time_utc")
    role_warning = ('<p class="warning">Warning: the database role used by this UI can write; it should be SELECT-only (read-only).</p>'
                    if info.get("role_can_write") else "")
    nav = (('<a href="/">Overview</a><a href="/assets">Assets</a>'
            '<a href="/lots">Lots and disposals</a><a href="/sources">Sources</a>'
            '<a href="/report.json">report.json</a>'))
    banner = ('<aside class="source">Source: {} | report md5: {} | engine md5: {} | as-of block {} | {} UTC / {} PT | Owner: user_default</aside>'
              .format(_e(info.get("mode", "unknown")), _e(info.get("report_md5", d.get("report_md5", ""))),
                      _e(info.get("engine_md5", engine)), _e(asof), _e(stamp or "unavailable"), _e(_pt(stamp))))
    page = ('<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            '<title>{}</title><style>body{{font:15px system-ui,sans-serif;max-width:1440px;margin:1.5rem auto;padding:0 1rem;color:#20242a}}'
            'nav{{display:flex;gap:1rem;flex-wrap:wrap;margin:1rem 0}}a{{color:#0645ad}}.source{{padding:.8rem;background:#eef3f8;overflow-wrap:anywhere}}'
            '.warning{{padding:.8rem;background:#fee;color:#900;font-weight:bold}}table{{border-collapse:collapse;width:100%;margin:.5rem 0 1.5rem}}'
            'th,td{{border:1px solid #ccd2d8;padding:.4rem;text-align:left;vertical-align:top}}th{{background:#f3f5f7}}'
            '.table-wrap{{overflow-x:auto}}.num{{font-variant-numeric:tabular-nums}}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}'
            'footer{{border-top:1px solid #ccd2d8;margin-top:2rem;padding-top:1rem}}.asset-list li{{margin:.65rem 0}}</style></head>'
            '<body><header><h1>{}</h1><nav>{}</nav>{}{}</header><main>{}</main><footer>{}</footer></body></html>')
    return status, content_type, page.format(_e(title), _e(title), nav, banner, role_warning, content, _e(disclaimer)).encode("utf-8")


def _overview(d, info):
    """Render report totals, excluded-basis evidence, and report.md's shared human lines."""
    out = []
    ledger_rows = d.get("ledger_rows_at_or_before_as_of", d.get("ledger_rows", ""))
    block = d.get("as_of_block", "")
    engine = d.get("engine", {}).get("engine_md5", "")
    for variant in report.VARIANTS:
        t = d["totals"][variant]
        out.append("<h2>{}</h2>".format(_e(variant)))
        rows = []
        for key in ("realized_usdc", "unrealized_usdc", "total_usdc", "market_value_usdc", "open_basis_usdc"):
            source = "FIFO engine {} over {} ledger rows up to block {}; marks p3_mark@{} (see Sources)".format(engine, ledger_rows, block, block)
            if key in ("market_value_usdc", "unrealized_usdc"):
                source += "; mark_source per asset: see Assets"
            rows.append([_e(key), _num(t.get(key)), _e(source)])
        out.append(_table(["Total", "USDC", "SOURCE"], rows))
        count_rows = [[_e(k), _e(t.get(k, ""))] for k in ("unmarked_lots", "low_excluded", "pending_lots_open", "pending_disposals")]
        out.append(_table(["Count", "Value"], count_rows))
    out.append('<details><summary>Complete totals from report.json</summary><pre>{}</pre></details>'.format(
        _e(json.dumps(d["totals"], indent=1, sort_keys=True))))

    asset_rows = {str(x["asset_id"]): x for x in report_files.assets_from_report(d)}
    out.append("<h2>EXCLUDED OPEN BASIS</h2>")
    for variant in report.VARIANTS:
        for reason in report.EXCL_REASONS:
            x = d["totals"][variant]["excluded_open_basis_usdc"][reason]
            out.append("<h3>[{}] excluded open basis, {}: {} USDC, {} assets</h3>".format(
                _e(variant), _e(reason), _e(x["basis_usdc"]), _e(x["count"])))
            items = []
            for item in x["assets"]:
                aid = str(item["asset_id"])
                a = asset_rows.get(aid, {})
                link = '<a href="/assets#asset-{}">{} ({})</a>'.format(_e(aid), _e(aid), _e(item.get("symbol", "")))
                cost = a.get(variant + "_cost_basis", "")
                mark = a.get("mark_price_source", "")
                status = a.get(variant + "_value_status", "")
                items.append("<li>{} — cost_basis {}, mark_source {}, status {}</li>".format(
                    link, _num(cost), _e(mark), _e(status)))
            out.append('<ul class="asset-list">{}</ul>'.format("".join(items) if items else "<li>none</li>"))
            out.append("<p>Not in open basis; excluded from market value and unrealized.</p>")
    out.append("<h2>NFTs</h2><p>{}</p>".format(_e(d["nfts"]["line"])))
    out.append("<h2>Report lines</h2><pre>{}</pre>".format(_e("\n".join(report.human_lines(d)))))
    return _layout(d, info, "Overview", "".join(out))


def _assets(d, info, query):
    """Render sidecar-equivalent asset rows, preserving blank values and their ruling status."""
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
        base = [asset, _e(a["group_label"]), _num(a.get("qty_held"))]
        for v in variants:
            price = a.get(v + "_mark_price", "")
            mv = a.get(v + "_market_value", "")
            unreal = a.get(v + "_unrealized", "")
            realized = a.get(v + "_realized", "")
            status = a.get(v + "_value_status", "")
            cost = a.get(v + "_cost_basis", "")
            base.extend([_num(cost) if cost != "" else _e(status), _num(price) if price != "" else _e(status), _e(a.get("mark_price_source", "")),
                         _num(mv) if mv != "" else _e(status), _num(unreal) if unreal != "" else _e(status),
                         _num(realized), _e(status)])
        rows.append(base)
    headers = ["Asset", "Group", "qty_held"]
    for v in variants:
        headers.extend([v + " cost_basis", v + " mark_price", v + " MARK SOURCE", v + " market_value",
                        v + " unrealized", v + " realized", v + " value status"])
    content = '<p>Variant: {} | Group: {}</p>'.format(_e(variant), _e(group)) + _table([_e(x) for x in headers], rows)
    return _layout(d, info, "Assets", content)


def _tx(value, url):
    """Render a transaction hash only as escaped text and an escaped report-provided URL."""
    if not url:
        return _e(value)
    return '<a href="{}">{}</a>'.format(_e(url), _e(value))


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
        lot_rows.append([_e(x.get("lot_id")), _e(x.get("asset_id")), _e(x.get("kind")), _e(x.get("status")), _e(x.get("block")),
                         _e(x.get("block_time_utc")), _tx(x.get("tx_hash"), x.get("basescan")), _e(x.get("log_index")),
                         _num(x.get("qty_opened")), _num(x.get("qty_remaining")), _num_status(x.get("basis_usdc"), x.get("basis_status")),
                         _num(x.get("basis_remaining_usdc")), _num_status(x.get("price_usdc"), x.get("price_status")),
                         _e(x.get("price_source")), _e(x.get("price_id")), _e(x.get("confidence_label"))])
    disp_headers = ("disposal_id", "lot_id", "asset_id", "kind", "block", "tx_hash", "qty", "proceeds", "cost", "realized", "price_source", "price_id")
    disp_rows = []
    for x in disposals:
        disp_rows.append([_e(x.get("disposal_id")), _e(x.get("lot_id")), _e(x.get("asset_id")), _e(x.get("kind")), _e(x.get("block")),
                          _tx(x.get("tx_hash"), x.get("basescan")), _num(x.get("qty")),
                          _num_status(x.get("proceeds_usdc"), x.get("proceeds_status")),
                          _num_status(x.get("cost_usdc"), x.get("cost_status")),
                          _num_status(x.get("realized_usdc"), x.get("realized_status")), _e(x.get("price_source")), _e(x.get("price_id"))])
    content = "<h2>Lots</h2>" + _table([_e(x) for x in lot_headers], lot_rows)
    content += "<h2>Disposals</h2>" + _table([_e(x) for x in disp_headers], disp_rows)
    return _layout(d, info, "Lots and disposals", content)


def _sources(d, info):
    """Render marks, price-source counts, report checks, and provenance statements."""
    marks = []
    symbols = {str(a["asset_id"]): a["symbol"] for a in report_files.assets_from_report(d)}
    for aid in sorted(d.get("asset_marks", {}), key=int):
        x = d["asset_marks"][aid]
        marks.append([_e(aid), _e(symbols.get(str(aid), "")), _e(x.get("status")), _num(x.get("price_usdc")),
                      _e(x.get("source")), _e(x.get("confidence_label")), _e(x.get("price_id")), _e(x.get("reason"))])
    counts = {}
    for item in list(d.get("lots", [])) + list(d.get("disposals", [])):
        key = item.get("price_source") or "(none)"
        counts[key] = counts.get(key, 0) + 1
    count_rows = [[_e(k), _e(counts[k])] for k in sorted(counts)]
    checks = [[_e(k), _e(json.dumps(v, sort_keys=True, ensure_ascii=True))] for k, v in sorted(d.get("checks", {}).items())]
    rec = d.get("reconciliation", {})
    checks.extend([[_e("reconciliation.acceptance"), _e(rec.get("acceptance", ""))],
                   [_e("reconciliation.total_residual"), _e(rec.get("total_residual", ""))]])
    content = ('<h2>p3_mark rows</h2>' + _table(["asset_id", "symbol", "status", "price_usdc", "source", "confidence_label", "price_id", "reason"], marks) +
               '<h2>Distinct price_source counts</h2>' + _table(["price_source", "lots and disposals"], count_rows) +
               '<p>Every number comes from report.json computed by cryptopnl/report.py (FIFO engine over the ledger; marks from p3_mark at the as-of block). '
               'The UI never reads pnl_snapshot.</p><h2>Checks and reconciliation</h2>' + _table(["Check", "Value"], checks) +
               '<h2>Report identity</h2>' + _table(["Field", "Value"], [["engine_md5", _e(d.get("engine", {}).get("engine_md5", ""))],
                 ["report_md5", _e(d.get("report_md5", ""))], ["ledger_rows", _e(d.get("ledger_rows", ""))],
                 ["ledger_rows_at_or_before_as_of", _e(d.get("ledger_rows_at_or_before_as_of", ""))]]))
    return _layout(d, info, "Sources", content)


def _error(d, info, message, status):
    """Render a normal page shell for invalid queries and unknown paths."""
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
