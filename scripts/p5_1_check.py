"""P5.1 file and citation checks (architect's revised P5 plan, P5.1 'files and citations') over two report outputs (run1, run2).
  python scripts/p5_1_check.py CHAIN RUN1_DIR RUN2_DIR REQLOG EXP_ASSETS_CSV_MD5 EXP_ROWS_CSV_MD5 EXP_REPORT_MD_MD5 EXP_REPORT_MD5
Checks: report.json report_md5 == EXP_REPORT_MD5 (P5.0 value, unchanged); the three new files deterministic across runs and == expected;
no personal name (the personal name) in any output; footer last in md and as the last comment line of each csv; the unpriced-NFT line in md (even
at 0); 'Gas with no trade' / 'Spends' / 'Gotchis and portals' copy; rows.csv data rows == engine lots + disposals; every citation cell
filled; numeric columns are numeric or EMPTY and an empty value needs its *_status set ('unpriced: <reason>', 'excluded: NFT (D3)',
'exit: no cost basis by rule'); no price field is 0; priced rows cite tx_hash, block, price_source and a basescan link; NFT asset rows are null;
the CSV value columns sum to report.json's totals within SUM_TOL; header-only reqlog."""
import csv, hashlib, json, os, sys
from decimal import Decimal
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from cryptopnl import report as R
from cryptopnl import report_csv_checks as K

chain, d1, d2, reqlog = int(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
expected = {"assets.csv": sys.argv[5], "rows.csv": sys.argv[6], "report.md": sys.argv[7]}
expected_report = sys.argv[8]
personal = "jul" + "ius"
fails = []
def gate(name, ok, details=""):
    print(f"{'OK  ' if ok else 'FAIL'} {name}" + (f": {details}" if details != "" else ""))
    if not ok: fails.append(name)
def digest(path):
    with open(path, "rb") as f: return hashlib.md5(f.read()).hexdigest()
def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f: rows = list(csv.reader(f))
    return rows[0], [r for r in rows[1:] if not (r and r[0].startswith("#"))], rows[-1]
def text(path):
    with open(path, encoding="utf-8") as f: return f.read()
def is_num(s):
    try: Decimal(s); return True
    except Exception: return False

j1 = json.load(open(os.path.join(d1, "report.json"))); j2 = json.load(open(os.path.join(d2, "report.json")))
gate("report.json report_md5 == EXP_REPORT_MD5 (both runs)", j1["report_md5"] == expected_report and j2["report_md5"] == expected_report,
     f"{j1['report_md5']} / {j2['report_md5']}")
gate("report.json content stable except generated_at", {k: v for k, v in j1.items() if k != "generated_at"} == {k: v for k, v in j2.items() if k != "generated_at"})
gate("report engine md5 / lots / disposals stable", j1["engine"] == j2["engine"], j1["engine"]["engine_md5"])
for v in R.VARIANTS:
    gate(f"per-asset sums equal totals [{v}]", j1["checks"][f"per_asset_sums_equal_totals_{v}"]["ok"])
gate("report residual within SUM_TOL", abs(Decimal(j1["reconciliation"]["total_residual"])) <= R.SUM_TOL, j1["reconciliation"]["total_residual"])
gate("no 0 price in report.json", not j1["checks"]["zero_price_fields"])

for filename, exp in expected.items():
    h1, h2 = digest(os.path.join(d1, filename)), digest(os.path.join(d2, filename))
    gate(f"{filename} md5 == expected (both runs)", h1 == h2 == exp, f"{h1} / {h2} expected {exp}")

for n, directory in enumerate((d1, d2), start=1):
    for fn in ("assets.csv", "rows.csv", "report.md", "report.json"):
        gate(f"run {n} {fn} has no personal name", personal not in text(os.path.join(directory, fn)).lower())
    md = text(os.path.join(directory, "report.md"))
    gate(f"run {n} md footer is the last line", md.endswith(R.DISCLAIMER + "\n"))
    gate(f"run {n} md has the unpriced-NFT line", j1["nfts"]["line"] in md, j1["nfts"]["line"])
    gate(f"run {n} md copy: Gas with no trade / Spends / Gotchis and portals / user_default",
         all(s in md for s in ("Gas with no trade", "Spends", "Gotchis and portals", "user_default")))
    for fn in ("assets.csv", "rows.csv"):
        lines = text(os.path.join(directory, fn)).splitlines()
        gate(f"run {n} {fn} footer is the last comment line", lines[-1] == "# " + R.DISCLAIMER)
    # rows.csv citations
    header, rows, _ = read_csv(os.path.join(directory, "rows.csv"))
    lots = sum(r[0] == "lot" for r in rows); disps = sum(r[0] == "disposal" for r in rows)
    gate(f"run {n} rows.csv count == engine lots + disposals", lots == j1["engine"]["lots"] and disps == j1["engine"]["disposals"]
         and len(rows) == lots + disps, f"{lots} lots + {disps} disposals = {len(rows)}")
    # item B: numeric columns stay numeric; a blank is allowed only when its *_status is set
    hdr_r, rrows, _ = K.parse(text(os.path.join(directory, "rows.csv")))
    bad = K.blank_violations(hdr_r, rrows, K.ROWS_STATUS, K.ROWS_ALWAYS_NUMERIC)
    unpriced_bad = [r for r in rrows if r["price_status"].startswith("unpriced:") and len(r["price_status"].split(":", 1)[1].strip()) == 0]
    zero = [r for r in rrows if r["price_usdc"] != "" and Decimal(r["price_usdc"]) == 0]
    missing = [r for r in rrows if r["price_usdc"] != "" and not (
        r["tx_hash"].startswith("0x") and r["block"].isdigit() and r["price_source"] and r["price_id"] and r["basescan"].startswith("https://basescan.org/tx/"))]
    no_status = [r for r in rrows if r["price_usdc"] == "" and not r["price_status"].startswith("unpriced:")]
    gate(f"run {n} rows.csv: blank only with status, unpriced has a reason, no 0 price, priced rows cited",
         not bad and not unpriced_bad and not zero and not missing and not no_status,
         f"blank-rule violations {len(bad)}, unpriced w/o reason {len(unpriced_bad)}, zero price {len(zero)}, priced w/o citation {len(missing)}, unpriced w/o status {len(no_status)}")
    allowed = ("unpriced:", "excluded: NFT (D3)", "exit: no cost basis by rule", "n/a:")
    odd = sorted({r[c] for r in rrows for c in hdr_r if c.endswith("_status") and c != "status" and r[c] and not r[c].startswith(allowed)})
    gate(f"run {n} rows.csv status wording is one of the allowed forms", not odd, odd[:5])
    ah, arows, _ = read_csv(os.path.join(directory, "assets.csv"))
    ai = {c: i for i, c in enumerate(ah)}
    _, adicts, _ = K.parse(text(os.path.join(directory, "assets.csv")))
    bad = K.blank_violations(ah, adicts, K.assets_status(), K.ASSETS_ALWAYS_NUMERIC)
    m = ai["mark_price_usdc"]
    zero = [r for r in arows if is_num(r[m]) and Decimal(r[m]) == 0]
    priced_bad = [r for r in arows if is_num(r[m]) and not (r[ai["mark_price_source"]].startswith("p3_mark:") and r[ai["block"]].isdigit())]
    nft_bad = [r for r in adicts if r["group"] == "nfts" and (r["all_cost_basis"] or r["all_market_value"] or r["all_unrealized"]
                                                              or r["excl_low_cost_basis"] or r["excl_low_market_value"] or r["excl_low_unrealized"]
                                                              or r["status"] != "excluded: NFT (D3)" or r["all_value_status"] != "excluded: NFT (D3)")]
    ids = [int(r[ai["asset_id"]]) for r in arows]
    rep_ids = sorted({int(x["asset_id"]) for v in R.VARIANTS for x in j1["assets"][v]})
    gate(f"run {n} assets.csv: one row per report asset, blank only with status, NFT rows null + 'excluded: NFT (D3)', no 0 mark, priced marks cite p3_mark source@block",
         ids == rep_ids and not bad and not zero and not priced_bad and not nft_bad,
         f"{len(ids)} asset rows (report {len(rep_ids)}), blank-rule violations {len(bad)}, zero mark {len(zero)}, priced w/o source {len(priced_bad)}, NFT rows not null {len(nft_bad)}")
    # item C: CSV value columns sum to report.json totals within SUM_TOL
    diffs = K.sum_diffs(j1, rrows, adicts)
    gate(f"run {n} CSV column sums == report.json totals (tol {R.SUM_TOL})", all(x <= R.SUM_TOL for x in diffs.values()),
         f"{len(diffs)} sums, max diff {format(max(diffs.values()), 'E')}")
    for k, x in K.split_residuals(j1, adicts).items():   # ruling at fb92412: signed split residuals, printed
        gate(f"run {n} split residual {k} (tol {R.SUM_TOL})", abs(x) <= R.SUM_TOL, format(x, "E"))
lines = [x for x in open(reqlog, encoding="utf-8") if x.strip()]
gate("header-only reqlog (0 RPC, 0 HyperSync)", bool(lines) and all(x.startswith("#") for x in lines), f"{len(lines)} line(s)")
if fails: print("P5.1 CHECKS FAIL: " + "; ".join(fails)); sys.exit(1)
print("P5.1 CHECKS PASS")
