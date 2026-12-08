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
        m[f"{v}_mark_price"] = "mark_price_status"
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
                if not (st and r[st].strip()): bad.append((c, "blank without status", r.get("lot_id") or r.get("asset_id")))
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
                counted = [r for r in assets if not unmarked_fungible(r, v)]
                out[f"assets.{v}_cost_basis (counted rows) vs totals.{v}.open_basis_usdc"] = abs(_sum(r[f"{v}_cost_basis"] for r in counted) - Decimal(d["totals"][v][t]))
                continue
            out[f"assets.{v}_{f} vs totals.{v}.{t}"] = abs(_sum(r[f"{v}_{f}"] for r in assets) - Decimal(d["totals"][v][t]))
    lots = d.get("lots", [])
    for v in report.VARIANTS:
        shown = _sum(r[f"{v}_cost_basis"] for r in assets if unmarked_fungible(r, v))
        ids = {r["asset_id"] for r in assets if unmarked_fungible(r, v)}
        ledger = _sum(l["basis_remaining_usdc"] for l in lots if str(l["asset_id"]) in ids and l["status"] != "pending"
                      and l["basis_remaining_usdc"] is not None and Decimal(l["qty_remaining"]) > 0)
        out[f"assets.{v}_cost_basis (unmarked fungibles) vs lots[] remaining basis"] = abs(shown - ledger)
    return out

def unmarked_fungible(r, v):
    return r["group"] != "nfts" and r.get(f"{v}_value_status", "").startswith("unpriced:")

def split_residuals(d, assets=None):
    """Architect ruling on PR #13 at fb92412: the split cost-basis check, with SIGNED residuals (sum - reference).
    assets: assets.csv rows (parsed dicts) -> CSV sums; None -> report.json assets[] sums.
    Per variant: counted rows - totals.open_basis_usdc; unmarked rows - totals.unmarked_open_basis_usdc;
    unmarked rows - sum of their lots' basis_remaining_usdc (open, resolved lots)."""
    out = {}
    lots = d.get("lots", [])
    for v in report.VARIANTS:
        t = d["totals"][v]
        if assets is None:
            rows = [{**a, "asset_id": str(a["asset_id"]), f"{v}_cost_basis": "" if a["cost_basis"] is None else a["cost_basis"],
                     f"{v}_value_status": a.get("status") or ""} for a in d["assets"][v]]
            src = "report.json assets"
        else:
            rows, src = assets, "assets.csv"
        unmarked = [r for r in rows if unmarked_fungible(r, v)]
        counted = [r for r in rows if not unmarked_fungible(r, v)]
        ids = {str(r["asset_id"]) for r in unmarked}
        c_sum, u_sum = _sum(r[f"{v}_cost_basis"] for r in counted), _sum(r[f"{v}_cost_basis"] for r in unmarked)
        ledger = _sum(l["basis_remaining_usdc"] for l in lots if str(l["asset_id"]) in ids and l["status"] != "pending"
                      and l["basis_remaining_usdc"] is not None and Decimal(l["qty_remaining"]) > 0)
        out[f"[{v}] {src} counted rows cost_basis - totals.{v}.open_basis_usdc"] = c_sum - Decimal(t["open_basis_usdc"])
        out[f"[{v}] {src} unmarked rows cost_basis - totals.{v}.unmarked_open_basis_usdc"] = u_sum - Decimal(t["unmarked_open_basis_usdc"])
        out[f"[{v}] {src} unmarked rows cost_basis - lots[] basis_remaining_usdc of those assets"] = u_sum - ledger
        listed = {str(x["asset_id"]) for x in t["unmarked_assets"]}
        out[f"[{v}] unmarked asset list == unmarked rows (0 = same set)"] = Decimal(0) if listed == ids and t["unmarked_count"] == len(unmarked) else Decimal(1)
    return out
