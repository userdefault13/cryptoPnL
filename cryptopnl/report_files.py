"""P5.1 report sidecars (assets.csv, rows.csv, report.md): PURE renders of the report dict, i.e. of report.json (architect pre-review of
PR #13, 2026-12-07, item A). No database access here: every citation (tx, log_index, block time, price, price_id, ...) is already in
report.json under lots[], disposals[], asset_marks{} and assets{}.
Numeric (value) columns stay numeric: a missing number is an EMPTY cell and the row's *_status column says why ('unpriced: <reason>',
'excluded: NFT (D3)', 'exit: no cost basis by rule'). Deterministic: stable sorts, fixed formats, LF endings."""
import csv
import datetime as dt
import hashlib
import io
import os
from zoneinfo import ZoneInfo

from . import report

NA_MARK = "n/a: mark at as_of block"      # a mark is a p3_mark row at as_of_block: there is no transaction to cite
NA_LOT_ROW = "n/a: lot row"
NA_DISPOSAL_ROW = "n/a: disposal row"
NA_NOT_NFT = "n/a: not an NFT"
ST_EXCLUDED_NFT = "excluded: NFT (D3)"

ROW_COLUMNS = ("row_type", "chain_id", "tx_hash", "log_index", "block", "block_time_utc", "ledger_entry_id", "lot_id", "disposal_id",
               "asset_id", "symbol", "standard", "asset_group", "kind", "status",
               "qty_opened", "qty_remaining", "qty", "qty_status", "value_usdc", "value_status", "cost_usdc", "cost_status",
               "realized_usdc", "realized_status", "display_mv_usdc", "display_mv_status",
               "price_usdc", "price_status", "price_source", "price_id", "confidence_label", "flag", "basescan")
ROW_TEXT_NA = ("price_source", "price_id", "confidence_label", "flag")   # text citation cells: 'n/a: unpriced' when there is no price
ASSET_FIELDS = ("qty", "qty_held", "cost_basis", "mark_price", "mark_source", "market_value", "realized", "unrealized",
                "pending_lots", "pending_disposals", "unmarked_lots", "unpriced_disposals", "exits")
ASSET_COLUMNS = ("asset_id", "symbol", "standard", "contract", "token_id", "group", "group_label", "category", "status",
                 *(f"{v}_{f}" for v in ("all", "excl_low") for f in ASSET_FIELDS),
                 "all_value_status", "excl_low_value_status", "mark_price_status",
                 "chain_id", "block", "block_time_utc", "tx_hash", "log_index", "ledger_entry_id", "lot_id", "disposal_id", "basescan",
                 "mark_price_usdc", "mark_price_source", "mark_price_id", "mark_confidence_label", "flag")

def _s(x): return "" if x is None else str(x)

def _cite_text(r, k):
    """Text citation cell: the value, or 'n/a: unpriced' when the row has no price."""
    v = r.get(k)
    if v is None or v == "": return "n/a: unpriced" if r.get("price_status") else "n/a: not recorded"
    return str(v)

def rows_from_report(d):
    """rows.csv records from report.json: lots (by lot id) then disposals (by disposal id)."""
    out = []
    for l in sorted(d["lots"], key=lambda x: x["lot_id"]):
        out.append({"row_type": "lot", "chain_id": l["chain_id"], "tx_hash": l["tx_hash"], "log_index": l["log_index"], "block": l["block"],
                    "block_time_utc": l["block_time_utc"], "ledger_entry_id": l["ledger_entry_id"], "lot_id": l["lot_id"], "disposal_id": NA_LOT_ROW,
                    "asset_id": l["asset_id"], "symbol": l["symbol"], "standard": l["standard"], "asset_group": l["group"],
                    "kind": l["kind"], "status": l["status"],
                    "qty_opened": l["qty_opened"], "qty_remaining": l["qty_remaining"], "qty": l["qty_opened"], "qty_status": "",
                    "value_usdc": _s(l["basis_usdc"]), "value_status": _s(l["basis_status"]),
                    "cost_usdc": "", "cost_status": NA_LOT_ROW, "realized_usdc": "", "realized_status": NA_LOT_ROW,
                    "display_mv_usdc": "", "display_mv_status": NA_LOT_ROW,
                    "price_usdc": _s(l["price_usdc"]), "price_status": _s(l["price_status"]),
                    **{k: _cite_text(l, k) for k in ROW_TEXT_NA}, "basescan": l["basescan"]})
    for x in sorted(d["disposals"], key=lambda x: x["disposal_id"]):
        out.append({"row_type": "disposal", "chain_id": x["chain_id"], "tx_hash": x["tx_hash"], "log_index": x["log_index"], "block": x["block"],
                    "block_time_utc": x["block_time_utc"], "ledger_entry_id": x["ledger_entry_id"], "lot_id": x["lot_id"], "disposal_id": x["disposal_id"],
                    "asset_id": x["asset_id"], "symbol": x["symbol"], "standard": x["standard"], "asset_group": x["group"],
                    "kind": x["kind"], "status": x["lot_status"],
                    "qty_opened": "", "qty_remaining": "", "qty": x["qty"], "qty_status": NA_DISPOSAL_ROW,
                    "value_usdc": _s(x["proceeds_usdc"]), "value_status": _s(x["proceeds_status"]),
                    "cost_usdc": _s(x["cost_usdc"]), "cost_status": _s(x["cost_status"]),
                    "realized_usdc": _s(x["realized_usdc"]), "realized_status": _s(x["realized_status"]),
                    "display_mv_usdc": _s(x["display_mv_usdc"]), "display_mv_status": _s(x["display_mv_status"]),
                    "price_usdc": _s(x["price_usdc"]), "price_status": _s(x["price_status"]),
                    **{k: _cite_text(x, k) for k in ROW_TEXT_NA}, "basescan": x["basescan"]})
    return [{k: _s(v) for k, v in r.items()} for r in out]

def _mark_status(a, mark):
    if a["group"] == "nfts": return ST_EXCLUDED_NFT
    if mark is None: return "unpriced: no p3_mark row"
    if mark["status"] != "priced": return "unpriced: " + (mark.get("reason") or "no valid mark")
    return None

def assets_from_report(d):
    all_rows = {str(x["asset_id"]): x for x in d["assets"]["all"]}
    low_rows = {str(x["asset_id"]): x for x in d["assets"]["excl_low"]}
    out = []
    for aid in sorted(set(all_rows) | set(low_rows), key=int):
        base = all_rows.get(aid) or low_rows[aid]
        mark = d["asset_marks"].get(aid)
        mstat = _mark_status(base, mark)
        priced = mstat is None
        nft = base["group"] == "nfts"
        cat = base.get("category")
        rec = {"asset_id": base["asset_id"], "symbol": report.asset_symbol(d["chain_id"], base.get("symbol"), base.get("standard"), base.get("contract"),
                                                                          base.get("token_id"), aid),
               "standard": base.get("standard"), "contract": base.get("contract") or ("n/a: native ETH" if base.get("standard") == "native" else "n/a: no contract"),
               "token_id": base.get("token_id") if base.get("token_id") is not None else "n/a: not an NFT token id",
               "group": base["group"], "group_label": report.GROUP_LABELS[base["group"]],
               "category": report.NFT_CATEGORY_LABELS.get(cat, cat) if cat else NA_NOT_NFT,
               "status": _s(base.get("status")),
               "chain_id": d["chain_id"], "block": d["as_of_block"], "block_time_utc": d.get("as_of_block_time_utc") or "",
               "tx_hash": NA_MARK, "log_index": NA_MARK, "ledger_entry_id": NA_MARK, "lot_id": NA_MARK, "disposal_id": NA_MARK, "basescan": NA_MARK,
               "mark_price_usdc": mark["price_usdc"] if priced else "", "mark_price_status": _s(mstat),
               "mark_price_source": f"p3_mark:{mark['source']}@{d['as_of_block']}" if priced else "n/a: unpriced",
               "mark_price_id": (mark["price_id"] if mark.get("price_id") is not None else "n/a: no price_point id recorded") if priced else "n/a: unpriced",
               "mark_confidence_label": (mark.get("confidence_label") or "n/a: no confidence label recorded") if priced else "n/a: unpriced",
               "flag": "none"}
        for variant, src in (("all", all_rows.get(aid)), ("excl_low", low_rows.get(aid))):
            vst = ""
            for f in ASSET_FIELDS:
                v = src.get(f) if src else None
                if f == "mark_source" and v is None and mstat: v = "n/a: unpriced"
                rec[f"{variant}_{f}"] = _s(v)
            if nft: vst = ST_EXCLUDED_NFT
            elif mstat and src is not None and src.get("market_value") in (None, "0") and int(src.get("unmarked_lots") or 0) > 0: vst = mstat
            # ruling on PR #13 at 2cd2daf: the variant row's own status (e.g. 'excluded: low_confidence (<p3_mark source>)')
            if not vst and src is not None and src.get("status"): vst = src["status"]
            rec[f"{variant}_value_status"] = vst
        out.append({k: _s(v) for k, v in rec.items()})
    return out

def _md_escape(s): return _s(s).replace("|", "\\|").replace("\n", " ")

def _pt(utc):
    if not utc or not str(utc)[:4].isdigit(): return "unavailable"
    return dt.datetime.strptime(utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).astimezone(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d %H:%M:%S %Z")

def _table(cols, rows):
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    out += ["| " + " | ".join(_md_escape(v) for v in r) + " |" for r in rows]
    return out

def _cell(value, status):
    """MD cell: the number, or the status text when the number is missing."""
    return value if value not in (None, "") else (status or "")

def build_markdown(d):
    rows = rows_from_report(d); asset_rows = assets_from_report(d)
    lines = ["# cryptoPnL report for user_default", "",
             f"Chain {d['chain_id']}, as of block {d['as_of_block']} ({_pt(d.get('as_of_block_time_utc'))}). Times in this file are Pacific Time (PT).", ""]
    lines += report.human_lines(d)[1:-1]
    lines += ["", "## Assets", ""]
    cols = ["Asset", "Variant", "Qty", "Qty held", "Cost basis", "Mark", "Mark source", "Market value", "Realized", "Unrealized",
            "Pending lots", "Pending disposals", "Unmarked lots", "Unpriced disposals", "Exits", "Status"]
    body = []
    for grp in ("tokens", "nfts", "other"):
        body.append([f"**{report.GROUP_LABELS[grp]}**"] + [""] * (len(cols) - 1))
        for a in asset_rows:
            if a["group"] != grp: continue
            name = str(a["symbol"]) + (f" (asset {a['asset_id']})" if f"(asset {a['asset_id']})" not in str(a["symbol"]) and not str(a["symbol"]).startswith(f"asset {a['asset_id']}") else "")
            if a["category"] != NA_NOT_NFT: name += f", {a['category']}"
            for v in ("all", "excl_low"):
                vals = [a.get(f"{v}_{f}", "") for f in ASSET_FIELDS]
                if a[f"{v}_value_status"]:
                    for i, f in enumerate(ASSET_FIELDS):
                        if f in ("cost_basis", "market_value", "unrealized", "mark_price") and vals[i] == "": vals[i] = a[f"{v}_value_status"]
                body.append([name, v] + vals + [a[f"{v}_value_status"]])
    lines += _table(cols, body)
    m = d["moved_out_not_sold"]
    lines += ["", f"## {m['title']}", "", f"{m['count']} exits ({m['exits_pending']} pending), basis {m['exit_basis_usdc']} USDC, "
              f"display value {m['exit_display_mv_usdc']} USDC. {m['note']}", ""]
    by_disp = {r["disposal_id"]: r for r in rows if r["row_type"] == "disposal"}
    ex = []
    for x in m["rows"]:
        r = by_disp.get(str(x["disposal_id"]), {})
        ex.append([x["disposal_id"], x["lot_id"], x["ledger_entry_id"], x["block"], _pt(r.get("block_time_utc")), x["asset_id"], x["qty"],
                   _cell(x["basis_usdc"], r.get("cost_status")), _cell(x["display_mv_usdc"], r.get("display_mv_status")),
                   f"[{x['tx_hash']}]({x['basescan']})"])
    lines += _table(["Disposal", "Lot", "Ledger entry", "Block", "Block time (PT)", "Asset", "Qty", "Basis USDC", "Display value USDC", "Transaction"], ex) \
        if ex else ["No exits."]
    lines += ["", "## Lots and disposals by asset", ""]
    cols = ["Row", "Lot", "Disposal", "Ledger entry", "Block", "Block time (PT)", "Kind", "Status", "Qty opened", "Qty remaining", "Qty",
            "Value USDC", "Cost USDC", "Realized USDC", "Price USDC", "Price source", "Price id", "Confidence", "Flag", "Transaction"]
    order = {}
    for r in rows: order.setdefault(int(r["asset_id"]), []).append(r)
    for aid in sorted(order):
        rs = order[aid]
        lines += [f"### {rs[0]['symbol']} (asset {aid}, {report.GROUP_LABELS[rs[0]['asset_group']]})", ""]
        body = []
        for r in rs:
            tx = f"[{r['tx_hash']}]({r['basescan']})" if str(r["basescan"]).startswith("https://") else r["basescan"]
            body.append([r["row_type"], r["lot_id"], r["disposal_id"], r["ledger_entry_id"], r["block"], _pt(r["block_time_utc"]), r["kind"],
                         r["status"], _cell(r["qty_opened"], r["qty_status"]), _cell(r["qty_remaining"], r["qty_status"]), r["qty"],
                         _cell(r["value_usdc"], r["value_status"]), _cell(r["cost_usdc"], r["cost_status"]), _cell(r["realized_usdc"], r["realized_status"]),
                         _cell(r["price_usdc"], r["price_status"]), r["price_source"], r["price_id"], r["confidence_label"], r["flag"], tx])
        lines += _table(cols, body) + [""]
    lines += [report.DISCLAIMER]
    return "\n".join(lines) + "\n"

def unmarked_footer_lines(d):
    """Comment lines (before the disclaimer footer), one per variant and exclusion reason, with the excluded open basis breakdown
    excluded_open_basis_usdc (ruling on PR #13 at 2cd2daf)."""
    out = []
    for v in report.VARIANTS:
        if "excluded_open_basis_usdc" not in d["totals"][v]: continue
        for reason in report.EXCL_REASONS:   # fixed order, independent of JSON key order
            x = d["totals"][v]["excluded_open_basis_usdc"][reason]
            names = "; ".join(f"{y['asset_id']} {y['symbol']}" for y in x["assets"]) or "none"
            out.append(f"# [{v}] excluded_open_basis_usdc.{reason} basis_usdc {x['basis_usdc']} count {x['count']} assets: {names}")
    return out

def _csv_text(columns, rows, footer=()):
    buf = io.StringIO(); w = csv.writer(buf, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    w.writerow(columns)
    for r in rows: w.writerow([_s(r.get(c)) for c in columns])
    return buf.getvalue() + "".join(x + "\n" for x in footer) + "# " + report.DISCLAIMER + "\n"

def render(d):
    """Pure: report dict -> {"assets.csv": text, "rows.csv": text, "report.md": text}."""
    return {"rows.csv": _csv_text(ROW_COLUMNS, rows_from_report(d)),
            "assets.csv": _csv_text(ASSET_COLUMNS, assets_from_report(d), unmarked_footer_lines(d)),
            "report.md": build_markdown(d)}

def write_files(out_dir, d):
    texts = render(d)
    os.makedirs(out_dir, exist_ok=True)
    result = {}
    for name, t in texts.items():
        b = t.encode("utf-8")
        with open(os.path.join(out_dir, name), "wb") as f: f.write(b)
        result[name] = hashlib.md5(b).hexdigest()
    return result
