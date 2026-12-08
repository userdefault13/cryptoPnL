"""P5.1 canonical-run evidence summary (ruling on PR #13 at fb92412, item 4). Reads files and runs read-only DB queries on a scratch
COPY; prints the actual values, and compares an expected value only where the caller passes one (the existing EXP_* gates).
  python scripts/p5_1_evidence.py CHAIN COPY_DB RUN1_DIR RUN2_DIR P4_LEDGER_MD5_TXT P4_REBUILD_JSON P4_RECONCILE_JSON \
      SNAP_BEFORE SNAP_AFTER SEED_JSON SEED_RC P5_0_CHECK_TXT P5_1_CHECK_TXT [OLD_EXP_REPORT_MD5]
COPY_DB is read with a READ ONLY transaction."""
import json, os, sys
from decimal import Decimal
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cryptopnl import report as R
from cryptopnl import report_csv_checks as K

a = sys.argv[1:]
chain, copy_db, run1, run2, ledger_txt, reb_json, rec_json, snap_before, snap_after, seed_json, seed_rc, p50_txt, p51_txt = a[:13]
old_report = a[13] if len(a) > 13 else None
J = lambda p: json.load(open(p))
d1, d2 = J(os.path.join(run1, "report.json")), J(os.path.join(run2, "report.json"))
kv = {}
for line in open(ledger_txt):
    if "=" in line and not line.startswith("#"):
        k, v = line.strip().split("=", 1); kv[k] = v
def exp(name):
    """Only when the gated script itself exports P5_1_GATED_RUN=1 (so a stray EXP_* in the shell is not shown as an expectation)."""
    v = os.environ.get(name)
    return f" (this run's {name}={v})" if v and os.environ.get("P5_1_GATED_RUN") == "1" else ""
es = d1.get("engine_state", {})

print("== P5.1 evidence summary (actual values)")
print(f"engine md5: P4 rebuild evidence file {J(reb_json).get('engine_md5')}; report run 1 replay {d1['engine']['engine_md5']}; run 2 replay "
      f"{d2['engine']['engine_md5']}; stored in the DB {es.get('stored_engine_md5')}; stored differs from replay: {es.get('stored_differs_from_replay')}{exp('EXP_ENGINE_MD5')}")
print(f"ledger v2 md5: {kv.get('ledger_md5_v2')} over ledger_rows={kv.get('ledger_rows')}{exp('EXP_LEDGER_MD5_V2')}")
print(f"ledger v2_valued md5: {kv.get('ledger_md5_v2_valued')}{exp('EXP_LEDGER_MD5_V2_VALUED')}")
rec = J(rec_json)["reconciliation"]
print(f"P4 residual: {rec['total']['residual']} (acceptance {rec.get('acceptance')}, identity_pass {rec.get('identity_pass')})")
print(f"report residual (report policy): run 1 {d1['reconciliation']['total_residual']}; run 2 {d2['reconciliation']['total_residual']}")
print(f"report_md5: old EXP_REPORT_MD5 {old_report or 'not given'}; new run 1 {d1['report_md5']}; run 2 {d2['report_md5']}; "
      f"stable across the two runs: {d1['report_md5'] == d2['report_md5']}")
print("split residuals (signed, sum - reference; SUM_TOL " + str(R.SUM_TOL) + "):")
_, assets_csv, _ = K.parse(open(os.path.join(run1, "assets.csv"), encoding="utf-8").read())
for src, assets in (("report.json assets", None), ("assets.csv", assets_csv)):
    for k, x in K.split_residuals(d1, assets).items():
        if src.split()[0] in k: print(f"  {k}: {format(x, 'E')}")
R_ = d1["lots"] + d1["disposals"]
is_trade = lambda r: isinstance(r["price_id"], str) and r["price_id"].startswith("n/a: trade price, see ledger_entry_id ")
tl, td = [r for r in d1["lots"] if is_trade(r)], [r for r in d1["disposals"] if is_trade(r)]
print(f"trade-price rows (rows.csv = lots + disposals): {len(tl) + len(td)} = {len(tl)} lots + {len(td)} disposals; "
      f"distinct ledger entries {len({r['ledger_entry_id'] for r in tl + td})}")
for v in R.VARIANTS:
    nft = [x for x in d1["assets"][v] if x["group"] == "nfts"]
    print(f"NFT exclusions [{v}]: {len(nft)} NFT asset rows, status 'excluded: NFT (D3)' on "
          f"{sum(1 for x in nft if x.get('status') == 'excluded: NFT (D3)')}, null cost_basis/market_value/unrealized on "
          f"{sum(1 for x in nft if x['cost_basis'] is None and x['market_value'] is None and x['unrealized'] is None)}")
print(f"NFT line: {d1['nfts']['line']}")
for v in R.VARIANTS:
    t = d1["totals"][v]
    for reason in R.EXCL_REASONS:   # ruling on PR #13 at 2cd2daf, item 3
        x = t["excluded_open_basis_usdc"][reason]
        names = ", ".join(f"{y['asset_id']} {y['symbol']}" for y in x["assets"]) or "none"
        print(f"excluded open basis [{v}] {reason}: basis_usdc {x['basis_usdc']}, count {x['count']}, assets: {names}")
    rows_by_id = {str(a["asset_id"]): a for a in d1["assets"][v]}
    for reason in R.EXCL_REASONS:
        x = t["excluded_open_basis_usdc"][reason]
        for y in x["assets"]:
            a = rows_by_id[str(y["asset_id"])]
            print(f"  [{v}] {reason} asset {y['asset_id']} {y['symbol']}: cost_basis {a['cost_basis']}, market_value {a['market_value']}, "
                  f"unrealized {a['unrealized']}, mark_price {a['mark_price']}, mark_source {a['mark_source']}, status {a['status']}")
pe = [x for x in d1["disposals"] if x["kind"] == "exit" and x["lot_status"] == "pending"]
lots = {l["lot_id"]: l for l in d1["lots"]}
print(f"pending exits: {len(pe)} of {sum(1 for x in d1['disposals'] if x['kind'] == 'exit')} exits; lot_id cites a pending lot on "
      f"{sum(1 for x in pe if lots[x['lot_id']]['status'] == 'pending')}")
try:
    sv = J(seed_json).get("verdict")
except Exception as e:
    sv = f"unavailable ({e})"
print(f"seed_rank: verdict '{sv}', exit code {seed_rc}")
print(f"pnl_snapshot on the copy before report runs: {snap_before}")
print(f"pnl_snapshot on the copy after report runs:  {snap_after}")
print(f"pnl_snapshot unchanged: {snap_before == snap_after}")
print("note: the snapshot values above are the scratch COPY's. p4_test step 6 rewrote the copy's pnl_snapshot (P4 writer; on the canonical "
      "copy 190|d6831484d717297034323e300833bc08 vs p41_base 190|0fef83522f21882414c2c7eadc88bc86). That copy snapshot (d6831484) is never "
      "checked against anything: the before/after comparison only shows that the --no-snapshot-upsert report runs did not change it.")
for name, p in (("p5_0_check", p50_txt), ("p5_1_check", p51_txt)):
    lines = open(p, encoding="utf-8").read().splitlines()
    res = [l for l in lines if " CHECKS PASS" in l or " CHECKS FAIL" in l]
    print(f"{name}: {res[-1] if res else 'no result line'} ({sum(l.startswith('OK') for l in lines)} OK, {sum(l.startswith('FAIL') for l in lines)} FAIL)")
