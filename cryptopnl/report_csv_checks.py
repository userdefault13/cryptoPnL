"""P5.1 pure checks on the rendered CSV text (shared by scripts/p5_1_check.py and tests/test_p5_1_files.py). No database access.
Rule B (architect pre-review of PR #13): a numeric column is numeric or EMPTY, and an empty value is allowed only when its row's *_status
column is set. Rule C: the CSV value columns sum to the report.json totals within report.SUM_TOL."""
import csv
import io
from decimal import Decimal

from . import report

ROWS_STATUS = {"qty_opened": "qty_status", "qty_remaining": "qty_status", "value_usdc": "value_status", "cost_usdc": "cost_status",
               "realized_usdc": "realized_status", "display_mv_usdc": "display_mv_status", "price_usdc": "price_status"}
ROWS_ALWAYS_NUMERIC = ("chain_id", "block", "ledger_entry_id", "lot_id", "qty")
ASSETS_ALWAYS_NUMERIC = ("asset_id", "chain_id", "block")

def assets_status():
    m = {"mark_price_usdc": "mark_price_status"}
    for v in report.VARIANTS:
        for f in ("cost_basis", "market_value", "unrealized"): m[f"{v}_{f}"] = f"{v}_value_status"
        m[f"{v}_mark_price"] = ("mark_price_status", f"{v}_value_status")   # a blank variant mark is covered by the mark status or the variant's value status
    return m

def parse(text):
    """-> (header, [dict rows without the '#' footer line], last line)."""
    lines = text.splitlines()
    rows = list(csv.reader(io.StringIO(text)))
    header = rows[0]
    return header, [dict(zip(header, r)) for r in rows[1:] if not (r and r[0].startswith("#"))], lines[-1]

def _num(s):
    try: Decimal(s); return True
    except Exception: return False

def blank_violations(header, rows, status_map, always_numeric):
    """Cells that break rule B: blank with no status, blank outside a mapped numeric column, or non-numeric text in a numeric column."""
    bad = []
    for r in rows:
        for c in header:
            v = r[c]
            if v.strip() == "":
                if c == "status" or c.endswith("_status"): continue
                st = status_map.get(c)
                sts = (st,) if isinstance(st, str) else tuple(st or ())
                if not any(r.get(x, "").strip() for x in sts): bad.append((c, "blank without status", r.get("lot_id") or r.get("asset_id")))
            elif (c in status_map or c in always_numeric) and not _num(v):
                bad.append((c, f"non-numeric {v[:30]!r}", r.get("lot_id") or r.get("asset_id")))
    return bad

def _sum(vals):
    return sum((Decimal(x) for x in vals if x != ""), Decimal(0))

def sum_diffs(d, rows, assets):
    """{name: |CSV sum - report.json total|} for the value columns (Decimal). rows/assets = parsed row dicts."""
    out = {}
    disp = [r for r in rows if r["row_type"] == "disposal"]
    out["rows.realized_usdc vs totals.all.realized_usdc"] = abs(_sum(r["realized_usdc"] for r in disp) - Decimal(d["totals"]["all"]["realized_usdc"]))
    out["rows.display_mv_usdc vs moved_out.exit_display_mv_usdc"] = abs(_sum(r["display_mv_usdc"] for r in disp) - Decimal(d["moved_out_not_sold"]["exit_display_mv_usdc"]))
    out["rows.cost_usdc(exits) vs moved_out.exit_basis_usdc"] = abs(_sum(r["cost_usdc"] for r in disp if r["kind"] == "exit") - Decimal(d["moved_out_not_sold"]["exit_basis_usdc"]))
    for v in report.VARIANTS:
        for f, t in (("realized", "realized_usdc"), ("unrealized", "unrealized_usdc"), ("market_value", "market_value_usdc"), ("cost_basis", "open_basis_usdc")):
            if f == "cost_basis":
                # architect ruling on PR #13 at 2ada881, item 3: an unmarked fungible row shows its known ledger basis, which the
                # totals leave out (unmarked lots are counted, never summed). Compared apart, below.
                counted = [r for r in assets if not excluded_fungible(r, v)]
                out[f"assets.{v}_cost_basis (counted rows) vs totals.{v}.open_basis_usdc"] = abs(_sum(r[f"{v}_cost_basis"] for r in counted) - Decimal(d["totals"][v][t]))
                continue
            out[f"assets.{v}_{f} vs totals.{v}.{t}"] = abs(_sum(r[f"{v}_{f}"] for r in assets) - Decimal(d["totals"][v][t]))
    lots = d.get("lots", [])
    for v in report.VARIANTS:
        for reason in report.EXCL_REASONS:
            rs = [r for r in assets if r["group"] != "nfts" and excluded_reason(r, v) == reason]
            shown = _sum(r[f"{v}_cost_basis"] for r in rs)
            ids = {r["asset_id"] for r in rs}
            ledger = _sum(l["basis_remaining_usdc"] for l in lots if str(l["asset_id"]) in ids and l["status"] != "pending"
                          and l["basis_remaining_usdc"] is not None and Decimal(l["qty_remaining"]) > 0)
            out[f"assets.{v}_cost_basis ({reason} fungibles) vs lots[] remaining basis"] = abs(shown - ledger)
    return out

def excluded_reason(r, v):
    """'unmarked' | 'low_confidence' | None for an assets.csv row's variant value status (report.excluded_reason)."""
    return report.excluded_reason(r.get(f"{v}_value_status", ""))

def unmarked_fungible(r, v):
    return r["group"] != "nfts" and excluded_reason(r, v) == "unmarked"

def excluded_fungible(r, v):
    return r["group"] != "nfts" and excluded_reason(r, v) is not None

def split_residuals(d, assets=None):
    """The split cost-basis check, with SIGNED residuals (sum - reference). Architect ruling on PR #13 at 2cd2daf, item 3: it uses the
    excluded_open_basis_usdc breakdown by reason (unmarked, low_confidence), and counted rows leave out every excluded row.
    assets: assets.csv rows (parsed dicts) -> CSV sums; None -> report.json assets[] sums.
    Per variant: counted rows - totals.open_basis_usdc; per reason: excluded rows - totals.excluded_open_basis_usdc.<reason>.basis_usdc;
    excluded rows - sum of their lots' basis_remaining_usdc (open, resolved lots); listed assets == excluded rows (count and set)."""
    out = {}
    lots = d.get("lots", [])
    for v in report.VARIANTS:
        t = d["totals"][v]
        ex = t["excluded_open_basis_usdc"]
        if assets is None:
            rows = [{**a, "asset_id": str(a["asset_id"]), f"{v}_cost_basis": "" if a["cost_basis"] is None else a["cost_basis"],
                     f"{v}_value_status": a.get("status") or ""} for a in d["assets"][v]]
            src = "report.json assets"
        else:
            rows, src = assets, "assets.csv"
        counted = [r for r in rows if not excluded_fungible(r, v)]
        out[f"[{v}] {src} counted rows cost_basis - totals.{v}.open_basis_usdc"] = _sum(r[f"{v}_cost_basis"] for r in counted) - Decimal(t["open_basis_usdc"])
        for reason in report.EXCL_REASONS:
            rs = [r for r in rows if r["group"] != "nfts" and excluded_reason(r, v) == reason]
            ids = {str(r["asset_id"]) for r in rs}
            r_sum = _sum(r[f"{v}_cost_basis"] for r in rs)
            ledger = _sum(l["basis_remaining_usdc"] for l in lots if str(l["asset_id"]) in ids and l["status"] != "pending"
                          and l["basis_remaining_usdc"] is not None and Decimal(l["qty_remaining"]) > 0)
            out[f"[{v}] {src} {reason} rows cost_basis - totals.{v}.excluded_open_basis_usdc.{reason}.basis_usdc"] = r_sum - Decimal(ex[reason]["basis_usdc"])
            out[f"[{v}] {src} {reason} rows cost_basis - lots[] basis_remaining_usdc of those assets"] = r_sum - ledger
            listed = {str(x["asset_id"]) for x in ex[reason]["assets"]}
            out[f"[{v}] {src} {reason} asset list == {reason} rows (0 = same set)"] = Decimal(0) if listed == ids and ex[reason]["count"] == len(rs) else Decimal(1)
    return out

PER_ASSET_FIELDS = (("realized", "realized_usdc"), ("unrealized", "unrealized_usdc"), ("market_value", "market_value_usdc"),
                    ("cost_basis", "open_basis_usdc"))

def per_asset_sum_diffs(d):
    """p5_0_check 'per-asset sums == totals [v]': {variant: {total: |sum of counted asset rows - totals[v][total]|}}.
    NFT rows carry null and add nothing. For cost_basis, every excluded fungible row (unmarked and low_confidence, ruling on PR #13 at
    2cd2daf item 3) shows its known ledger basis, which open_basis_usdc leaves out, so counted rows only are summed."""
    out = {}
    for v in report.VARIANTS:
        t = d["totals"][v]
        out[v] = {tf: abs(sum((Decimal(a[af]) for a in d["assets"][v] if a[af] is not None
                               and not (af == "cost_basis" and a["group"] != "nfts" and report.excluded_reason(a.get("status")) is not None)),
                              Decimal(0)) - Decimal(t[tf])) for af, tf in PER_ASSET_FIELDS}
    return out
