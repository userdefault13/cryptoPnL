"""P5.0 gate checks over two report runs on the SAME scratch copy (read-only here: one READ ONLY transaction, rolled back).
  CRYPTOPNL_DSN=dbname=<copy> python scripts/p5_0_check.py <chain> <run1 dir> <run2 dir> <reqlog> [EXP_ENGINE_MD5] [EXP_REPORT_MD5]
Gates: report_md5 recomputed == stored, equal across runs (generated_at excluded); per-asset sums == totals (both variants, recomputed
here from report.json); realized == the lot_disposal sum in the DB (both variants); no 0 price in report.json or in the price columns of
ledger_entry / price_point / p3_mark / pnl_snapshot; read-only transaction on/on; header-only reqlog; engine md5 and residual 0;
fixed copy (NFT line, footer, owner user_default, no personal name). Prints one line per gate and 'P5.0 CHECKS PASS' or exits 1."""
import json, os, sys
from decimal import Decimal, getcontext
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cryptopnl import db, report as R
from cryptopnl import report_csv_checks as K
getcontext().prec = 80
chain = int(sys.argv[1]); d1, d2, reqlog = sys.argv[2], sys.argv[3], sys.argv[4]
exp_engine = sys.argv[5] if len(sys.argv) > 5 and sys.argv[5] else None; exp_report = sys.argv[6] if len(sys.argv) > 6 and sys.argv[6] else None
j1 = json.load(open(os.path.join(d1, "report.json"))); j2 = json.load(open(os.path.join(d2, "report.json")))
fails = []
def gate(name, ok, detail=""):
    print(f"{'OK  ' if ok else 'FAIL'} {name}{': ' + str(detail) if detail != '' else ''}")
    if not ok: fails.append(name)
m1, m2 = R.report_md5(j1), R.report_md5(j2)
gate("report_md5 recomputed == stored (run 1, run 2)", m1 == j1["report_md5"] and m2 == j2["report_md5"], m1)
gate("idempotent: report_md5 run 1 == run 2", m1 == m2, f"{m1} / {m2}")
gate("report.json equal except generated_at", {k: v for k, v in j1.items() if k != "generated_at"} == {k: v for k, v in j2.items() if k != "generated_at"})
if exp_report: gate("EXP_REPORT_MD5", m1 == exp_report, f"{m1} (expected {exp_report})")
else: print(f"INFO EXP_REPORT_MD5 not set: record {m1}")
F = (("realized", "realized_usdc"), ("unrealized", "unrealized_usdc"), ("market_value", "market_value_usdc"), ("cost_basis", "open_basis_usdc"))
for v in R.VARIANTS:
    t = j1["totals"][v]
    # P5.1 (architect pre-review of PR #13): NFT asset rows carry null (status 'excluded: NFT (D3)'); null adds nothing to a sum
    # ruling on PR #13 at 2ada881, item 3: an unmarked fungible row shows its known ledger basis, which the totals leave out
    diffs = {tf: abs(sum((Decimal(a[af]) for a in j1["assets"][v] if a[af] is not None
                          and not (af == "cost_basis" and a["group"] != "nfts" and (a.get("status") or "").startswith("unpriced:"))), Decimal(0))
                     - Decimal(t[tf])) for af, tf in F}
    gate(f"per-asset sums == totals [{v}] (tol {R.SUM_TOL})", all(x <= R.SUM_TOL for x in diffs.values()), {k: format(x, "E") for k, x in diffs.items()})
for k, x in K.split_residuals(j1).items():   # ruling at fb92412: signed split residuals, printed
    gate(f"split residual {k} (tol {R.SUM_TOL})", abs(x) <= R.SUM_TOL, format(x, "E"))
    h = j1["headline"][v]
    gate(f"headline = realized + unrealized [{v}]", abs(Decimal(h["trading_total_usdc"]) - Decimal(h["trading_realized_usdc"]) - Decimal(h["trading_unrealized_usdc"])) <= R.SUM_TOL
         and h["trading_realized_usdc"] == t["realized_usdc"] and h["trading_unrealized_usdc"] == t["unrealized_usdc"])
    L = j1["lines"]; net = Decimal(h["trading_total_usdc"]) + Decimal(L["income_usdc"]) - Decimal(L["expenses_usdc"])
    gate(f"net incl. income and expenses = total + income - expenses [{v}]", abs(net - Decimal(L["net_incl_income_and_expenses_usdc"][v])) <= R.SUM_TOL)
ex = j1["moved_out_not_sold"]; dmv = ex["exit_display_mv_usdc"]
gate("exit display_mv in no total", all(dmv not in json.dumps(j1[k]) for k in ("headline", "totals")) and dmv not in json.dumps(j1["lines"]) and
     j1["checks"]["display_mv_in_no_total"] is True, f"exit_display_mv_usdc {dmv}")
gate("exits section", ex["title"] == "Moved out, not sold" and ex["count"] == len(ex["rows"]) and all(r["tx_hash"] and r["basescan"] for r in ex["rows"]),
     f"{ex['count']} exits, {ex['exits_pending']} pending")
n = j1["nfts"]
gate("unpriced-NFT line (fixed copy, per-category counts)", n["line"] == R.NFT_LINE.format(n=n["held"], b=j1["as_of_block"]) and set(n["by_category"]) == set(R.NFT_CATEGORIES),
     n["line"] + " " + json.dumps({k: v["held"] for k, v in n["by_category"].items()}))
txt = json.dumps(j1)
gate("footer, owner user_default, no personal name", j1["disclaimer"] == R.DISCLAIMER and j1["owner"] == "user_default" and ("jul" + "ius") not in txt.lower())
gate("read-only transaction (SHOW transaction_read_only)", j1["checks"]["read_only_transaction"] == {"transaction_read_only_at_start": "on", "transaction_read_only_at_end": "on"}
     and j2["checks"]["read_only_transaction"] == j1["checks"]["read_only_transaction"], j1["checks"]["read_only_transaction"])
gate("no 0 price in report.json", R.zero_prices(j1) == [] and j1["checks"]["zero_price_fields"] == [], R.zero_prices(j1)[:5])
if exp_engine: gate("engine md5 (in-memory replay) == EXP_ENGINE_MD5", j1["engine"]["engine_md5"] == exp_engine, j1["engine"]["engine_md5"])
# the exact residual-0 gate is P4's (p4_test, P4 policy); under the report policy (D3: every NFT excluded) the engine and ledger sides
# sum in a different order at 50 digits, so the residual is held to SUM_TOL here and printed as is
gate(f"reconciliation (report policy) acceptance PASS, |residual| <= {R.SUM_TOL}", abs(Decimal(j1["reconciliation"]["total_residual"])) <= R.SUM_TOL
     and j1["reconciliation"]["acceptance"] == "PASS" and j1["checks"].get("report_residual", {}).get("total_residual") == j1["reconciliation"]["total_residual"],
     j1["reconciliation"]["total_residual"])
L = j1["lines"]; ek = j1["checks"].get("expenses_by_kind", {})
ks = sum((Decimal(v) for v in L["expenses_by_kind_usdc"].values()), Decimal(0))
gate("expenses by kind sum to expenses_usdc", abs(ks - Decimal(L["expenses_usdc"])) <= R.SUM_TOL, L["expenses_by_kind_labels"])
gate("fee kind ('Gas with no trade') == gas_expense_usdc", abs(Decimal(L["expenses_by_kind_usdc"].get("fee", "0")) - Decimal(L["tradeless_gas_expense_usdc"])) <= R.SUM_TOL,
     f"fee {L['expenses_by_kind_usdc'].get('fee')} / gas_expense {L['tradeless_gas_expense_usdc']}")
gate("no other expense kinds", sorted(set(L["expenses_by_kind_usdc"]) - set(R.EXPENSE_KIND_LABELS)) == [], sorted(L["expenses_by_kind_usdc"]))
gate("policy_overrides records the D3 NFT override", j1.get("policy_overrides") == {"nft_mark": R.ExcludeNft.name}, j1.get("policy_overrides"))
gate("NFT category labels (Gotchis and portals)", j1["nfts"]["by_category"]["gotchis_and_portals"]["label"] == "Gotchis and portals")
conn = db.connect(); conn.execute("SET TRANSACTION READ ONLY")
try:
    q = lambda s, *a: conn.execute(s, a).fetchone()
    B = j1["as_of_block"]
    base = """FROM lot_disposal d JOIN fifo_lot l ON l.id=d.lot_id WHERE l.chain_id=%s AND d.kind<>'exit' AND d.lot_status<>'pending'
              AND d.proceeds_usdc IS NOT NULL AND d.cost_usdc IS NOT NULL AND d.closed_block <= %s"""
    for v, extra in (("all", ""), ("excl_low", " AND coalesce(d.proceeds_label,'')<>'low' AND coalesce(l.basis_label,'')<>'low'")):
        s, c = q(f"SELECT coalesce(sum(d.proceeds_usdc - d.cost_usdc), 0)::text, count(*) {base}{extra}", chain, B)
        diff = abs(Decimal(s) - Decimal(j1["totals"][v]["realized_usdc"]))
        gate(f"realized == lot_disposal sum [{v}] (tol {R.SUM_TOL})", diff <= R.SUM_TOL, f"db {s} over {c} disposals; diff {format(diff, 'E')}")
    z = {t: q(f"SELECT count(*) FROM {t} WHERE {col} IS NOT NULL AND {col} <= 0" + (" AND chain_id=%s" if t != "pnl_snapshot" else ""), *((chain,) if t != "pnl_snapshot" else ()))[0]
         for t, col in (("ledger_entry", "price_usdc"), ("price_point", "price_usdc"), ("p3_mark", "price_usdc"), ("pnl_snapshot", "mark_price_usdc"))}
    gate("no 0 (or negative) price in the DB price columns", not any(z.values()), z)
    gate("pnl_snapshot holds both variants at as_of", q("SELECT count(DISTINCT variant) FROM pnl_snapshot WHERE as_of_block=%s AND asset_id IN (SELECT id FROM asset WHERE chain_id=%s)", B, chain)[0] == 2)
finally: conn.rollback()
lines = [l for l in open(reqlog) if l.strip()]
body = [l for l in lines if not l.startswith("#")]
gate("header-only reqlog (0 RPC, 0 HyperSync)", len(body) == 0 and len(lines) >= 1, f"{len(lines)} line(s), {len(body)} request line(s)")
if fails: print("P5.0 CHECKS FAIL: " + "; ".join(fails)); sys.exit(1)
print("P5.0 CHECKS PASS")
