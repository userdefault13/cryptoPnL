"""Deterministic P5.1 report sidecars. This module never changes the canonical report dict."""
import csv
import datetime as dt
import hashlib
import os
from decimal import Decimal
from zoneinfo import ZoneInfo

from . import fifo, report
from .config import TOKENS

NA_MARK = "n/a: mark at as_of block"          # a mark is a p3_mark row at as_of_block: there is no transaction to cite
NA_TRADE = "n/a: trade price (no price_point row)"   # price_source 'trade': the price is the trade's own execution price
NA_UNPRICED = "n/a: unpriced"
NA_NOT_NFT = "n/a: not an NFT"
NA_NOT_EXIT = "n/a: not an exit"
NA_LOT_ROW = "n/a: lot row"
NA_DISPOSAL_ROW = "n/a: disposal row"
NA_NO_REALIZED = "n/a: no realized PnL"
ROW_COLUMNS = ("row_type", "chain_id", "tx_hash", "block", "block_time_utc", "ledger_entry_id", "lot_id", "disposal_id",
               "asset_id", "symbol", "standard", "asset_group", "kind", "status", "qty_opened", "qty_remaining", "qty", "value_usdc", "cost_usdc",
               "realized_usdc", "display_mv_usdc", "price_usdc", "price_source", "price_id", "confidence_label", "flag", "basescan")
ASSET_FIELDS = ("qty", "qty_held", "cost_basis", "mark_price", "mark_source", "market_value", "realized", "unrealized",
                "pending_lots", "pending_disposals", "unmarked_lots", "unpriced_disposals", "exits")
ASSET_COLUMNS = ("asset_id", "symbol", "standard", "contract", "token_id", "group", "group_label", "category",
                 *(f"{v}_{f}" for v in ("all", "excl_low") for f in ASSET_FIELDS), "chain_id", "block", "block_time_utc",
                 "tx_hash", "ledger_entry_id", "lot_id", "disposal_id", "basescan", "mark_price_usdc", "mark_price_source",
                 "mark_price_id", "mark_confidence_label", "flag")

def _str(x):
    if x is None: return ""
    if isinstance(x, Decimal): return fifo._s(x)
    return str(x)

def group_label(std):
    g = report.asset_group(std)
    return {"tokens": "Tokens", "nfts": "NFTs"}.get(g, "Other (ETH for gas)")

def _utc(ts):
    if ts is None: return ""
    if ts.tzinfo is None: ts = ts.replace(tzinfo=dt.timezone.utc)
    return ts.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def _mark_reason(asset, mark):
    if asset.get("group") == "nfts": return "NFT excluded (D3)"
    if mark:
        if mark["status"] != "priced": return mark.get("reason") or "no valid mark"
        return "no valid mark"
    return "no p3_mark row"

def _row(chain_id, row_type, asset_id, tx, block, entry_id, lot_id, disposal_id, asset, kind, status, qty_opened, qty_remaining, qty,
         value, cost, realized, display, cit, basis_source=None, pending_reason=None):
    """One rows.csv record. Price citation = the price recorded on the row's own ledger entry. Every citation cell is filled: a
    missing value gets an explicit 'unpriced: <reason>' or 'n/a: <why>' text, never a blank and never 0."""
    meta = cit["entries"].get(entry_id, {})
    price = tx.price if tx is not None else None
    source = tx.price_source if tx is not None else None
    label = tx.label if tx is not None else None
    flag = meta.get("flag") or (tx.flag if tx is not None else None)
    pid = meta.get("price_id")
    if price is None:
        reason = flag or pending_reason or meta.get("category") or (tx.category if tx is not None else None) or "no price recorded"
        price_cell = "unpriced: " + str(reason)
        price_id = NA_UNPRICED
        source = basis_source or NA_UNPRICED
        label = label or NA_UNPRICED
    else:
        price_cell = _str(price)
        price_id = pid if pid is not None else (NA_TRADE if source == "trade" else "n/a: no price_point id recorded")
        source = source or "n/a: no price source recorded"
        label = label or "n/a: no confidence label recorded"
    txhash = tx.tx if tx is not None else ""
    std, contract, token_id, symbol = asset
    symbol = _sym(chain_id, symbol, std, contract, token_id, asset_id)
    lot_row = row_type == "lot"
    return {"row_type": row_type, "chain_id": chain_id, "tx_hash": txhash or "n/a: ledger entry not found", "block": block,
            "block_time_utc": _utc(meta.get("ts")) or "n/a: no block time stored", "ledger_entry_id": entry_id,
            "lot_id": lot_id, "disposal_id": NA_LOT_ROW if lot_row else disposal_id,
            "asset_id": int(asset_id), "symbol": symbol or std or "n/a", "standard": std, "asset_group": report.asset_group(std),
            "kind": kind, "status": status,
            "qty_opened": qty_opened if lot_row else NA_DISPOSAL_ROW, "qty_remaining": qty_remaining if lot_row else NA_DISPOSAL_ROW,
            "qty": qty_opened if lot_row else qty,
            "value_usdc": value if value not in (None, "") else ("unpriced: no basis" if lot_row else "unpriced: no proceeds"),
            "cost_usdc": NA_LOT_ROW if lot_row else (cost if cost not in (None, "") else "unpriced: no cost basis"),
            "realized_usdc": NA_LOT_ROW if lot_row else (realized if realized is not None else NA_NO_REALIZED),
            "display_mv_usdc": display if display not in (None, "") else (NA_LOT_ROW if lot_row else NA_NOT_EXIT if kind != "exit" else "unpriced: no display value"),
            "price_usdc": price_cell, "price_source": source, "price_id": price_id,
            "confidence_label": label, "flag": flag or "none", "basescan": report.basescan_tx(txhash) if txhash else "n/a: ledger entry not found"}

def build_rows(chain_id, d, st, entries, assets, citation):
    """rows.csv: one row per lot (lots before disposals, by lot id) then one row per disposal (by disposal id)."""
    ent = {e.id: e for e in entries}; lots, disps = [], []
    none4 = (None, None, None, None)
    for lot in sorted(st.lots, key=lambda l: l.id):
        e = ent.get(lot.open_entry)
        lots.append(_row(chain_id, "lot", lot.asset, e, lot.open_block, lot.open_entry, lot.id, "", assets.get(lot.asset, none4), lot.kind,
                         lot.status, lot.qty_open, lot.qty, "", lot.basis, "", None, "", citation, lot.source, lot.pending_reason))
    for disp in sorted(st.disposals, key=lambda x: x.id):
        lot = st.lot(disp.lot); e = ent.get(disp.entry)
        disps.append(_row(chain_id, "disposal", lot.asset, e, disp.block, disp.entry, lot.id, disp.id, assets.get(lot.asset, none4), disp.kind,
                          disp.lot_status, "", "", disp.qty, disp.proceeds, disp.cost, disp.realized,
                          disp.display_mv if disp.kind == "exit" else "", citation))
    return lots + disps

def _sym(chain_id, symbol, std, contract, token_id, aid):
    """Display symbol: asset.symbol, else the configured token symbol by contract (config.TOKENS), else ETH for native; NFT token ids
    are appended. Falls back to 'asset <id>'."""
    if not symbol and std == "erc20": symbol = TOKENS.get(chain_id, {}).get((contract or "").lower(), (None,))[0]
    if not symbol and std == "native": symbol = "ETH"
    if not symbol: symbol = f"asset {aid}"
    if std in ("erc721", "erc1155") and token_id is not None: symbol = f"{symbol} #{token_id}"
    return symbol

def build_assets(chain_id, d, assets, citation):
    all_rows = {str(x["asset_id"]): x for x in d["assets"]["all"]}
    low_rows = {str(x["asset_id"]): x for x in d["assets"]["excl_low"]}
    ids = sorted(set(all_rows) | set(low_rows), key=int); result = []
    for aid in ids:
        base = all_rows.get(aid) or low_rows[aid]
        std, contract, token_id, symbol = assets.get(aid, (None, None, None, None))
        grp = report.asset_group(std); category = base.get("category", "")
        mark = citation["marks"].get(aid)
        if grp == "nfts": mark = None   # D3: every NFT is excluded from unrealized and counted
        priced = bool(mark) and mark["status"] == "priced"
        unp = "unpriced: " + _mark_reason(base, mark)
        rec = {"asset_id": int(aid), "symbol": _sym(chain_id, symbol, std, contract, token_id, aid), "standard": std,
               "contract": contract or ("n/a: native ETH" if std == "native" else "n/a: no contract"),
               "token_id": str(token_id) if token_id is not None else "n/a: not an NFT token id",
               "group": grp, "group_label": group_label(std),
               "category": report.NFT_CATEGORY_LABELS.get(category, category) if category else NA_NOT_NFT,
               "chain_id": chain_id, "block": d["as_of_block"], "block_time_utc": _utc(citation.get("block_time")) or "n/a: no block time stored",
               "tx_hash": NA_MARK, "ledger_entry_id": NA_MARK, "lot_id": NA_MARK, "disposal_id": NA_MARK, "basescan": NA_MARK,
               "mark_price_usdc": _str(mark["price"]) if priced else unp,
               "mark_price_source": f"p3_mark:{mark['source']}@{d['as_of_block']}" if priced else unp,
               "mark_price_id": (mark.get("price_id") if mark.get("price_id") is not None else "n/a: no price_point id recorded") if priced else unp,
               "mark_confidence_label": (mark.get("confidence_label") or "n/a: no confidence label recorded") if priced else unp,
               "flag": "none"}
        for variant, source in (("all", all_rows.get(aid)), ("excl_low", low_rows.get(aid))):
            for field in ASSET_FIELDS:
                v = source.get(field) if source else None
                rec[f"{variant}_{field}"] = _str(v) if v is not None else (unp if field in ("mark_price", "mark_source") else "n/a: not in this variant")
        result.append(rec)
    return result

def _md_escape(s): return _str(s).replace("|", "\\|").replace("\n", " ")

def _pt(utc):
    if not utc or not str(utc)[:4].isdigit(): return "unavailable"
    return dt.datetime.strptime(utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).astimezone(ZoneInfo("America/Los_Angeles")).strftime("%Y-%m-%d %H:%M:%S %Z")

def _table(cols, rows):
    out = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    out += ["| " + " | ".join(_md_escape(v) for v in r) + " |" for r in rows]
    return out

def build_markdown(d, asset_rows, rows):
    lines = ["# cryptoPnL report for user_default", "",
             f"Chain {d['chain_id']}, as of block {d['as_of_block']} ({_pt(d.get('as_of_block_time_utc'))}). Times in this file are Pacific Time (PT).", ""]
    lines += report.human_lines(d)[1:-1]
    lines += ["", "## Assets", ""]
    cols = ["Asset", "Variant", "Qty", "Qty held", "Cost basis", "Mark", "Mark source", "Market value", "Realized", "Unrealized",
            "Pending lots", "Pending disposals", "Unmarked lots", "Unpriced disposals", "Exits"]
    body = []
    for grp, title in (("tokens", "Tokens"), ("nfts", "NFTs"), ("other", "Other (ETH for gas)")):
        sel = [a for a in asset_rows if a["group"] == grp]
        body.append([f"**{title}**"] + [""] * (len(cols) - 1))
        for a in sel:
            name = str(a["symbol"]) + (f" (asset {a['asset_id']})" if not str(a["symbol"]).endswith(str(a["asset_id"])) else "")
            if a["category"] != NA_NOT_NFT: name += f", {a['category']}"
            for variant in ("all", "excl_low"):
                body.append([name, variant] + [a.get(f"{variant}_{f}", "") for f in ASSET_FIELDS])
    lines += _table(cols, body)
    m = d["moved_out_not_sold"]
    lines += ["", f"## {m['title']}", "", f"{m['count']} exits ({m['exits_pending']} pending), basis {m['exit_basis_usdc']} USDC, "
              f"display value {m['exit_display_mv_usdc']} USDC. {m['note']}", ""]
    by_disp = {r["disposal_id"]: r for r in rows if r["row_type"] == "disposal"}
    ex = []
    for x in m["rows"]:
        r = by_disp.get(x["disposal_id"], {})
        ex.append([x["disposal_id"], x["lot_id"], x["ledger_entry_id"], x["block"], _pt(r.get("block_time_utc")), x["asset_id"], x["qty"],
                   x["basis_usdc"] if x["basis_usdc"] is not None else "unpriced: pending basis",
                   x["display_mv_usdc"] if x["display_mv_usdc"] is not None else "unpriced: no display value",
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
        lines += [f"### {rs[0]['symbol']} (asset {aid}, {group_label(rs[0]['standard'])})", ""]
        body = []
        for r in rs:
            tx = f"[{r['tx_hash']}]({r['basescan']})" if str(r["basescan"]).startswith("https://") else r["basescan"]
            body.append([r["row_type"], r["lot_id"], r["disposal_id"], r["ledger_entry_id"], r["block"], _pt(r["block_time_utc"]), r["kind"],
                         r["status"], r["qty_opened"], r["qty_remaining"], r["qty"], r["value_usdc"], r["cost_usdc"], r["realized_usdc"],
                         r["price_usdc"], r["price_source"], r["price_id"], r["confidence_label"], r["flag"], tx])
        lines += _table(cols, body) + [""]
    lines += [report.DISCLAIMER]
    return "\n".join(lines) + "\n"

def write_files(out_dir, d, st, entries, assets, citation):
    """Build all three sidecars in memory first, then write them, so a failure leaves no partial file."""
    chain = d["chain_id"]
    rows = build_rows(chain, d, st, entries, assets, citation)
    asset_rows = build_assets(chain, d, assets, citation)
    md = build_markdown(d, asset_rows, rows)
    import io
    buf = io.StringIO(); w = csv.writer(buf, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    texts = {}
    for name, cols, data in (("rows.csv", ROW_COLUMNS, rows), ("assets.csv", ASSET_COLUMNS, asset_rows)):
        buf = io.StringIO(); w = csv.writer(buf, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
        w.writerow(cols)
        for row in data: w.writerow([_str(row.get(c)) for c in cols])
        texts[name] = buf.getvalue() + "# " + report.DISCLAIMER + "\n"
    texts["report.md"] = md
    os.makedirs(out_dir, exist_ok=True)
    result = {}
    for name, t in texts.items():
        b = t.encode("utf-8")
        with open(os.path.join(out_dir, name), "wb") as f: f.write(b)
        result[name] = hashlib.md5(b).hexdigest()
    return result
