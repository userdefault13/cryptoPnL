#!/usr/bin/env bash
# P5.1 gated run (files and citations; architect's revised P5 plan). ONE run, offline: no RPC, no HyperSync. Writes only to a scratch COPY.
#   EXP_LEDGER_MD5_V2=... EXP_LEDGER_ROWS=1647 EXP_LEDGER_MD5_V2_VALUED=... EXP_ENGINE_MD5=... EXP_REPORT_MD5=... \
#   EXP_ASSETS_CSV_MD5=... EXP_ROWS_CSV_MD5=... EXP_REPORT_MD_MD5=... \
#   scripts/with_ledger_pg.sh scripts/p5_1_test.sh 8453 cryptopnl_p41_base cryptopnl_p4_5_1_run
# 1 P4 gates unchanged (scripts/p4_test.sh SRC -> fresh COPY DST, name cryptopnl_p4_*); ledger v2 / v2_valued / rows are printed by it.
# 2 `cryptopnl report --no-snapshot-upsert` twice on the copy at the P4 gate block (report.json + assets.csv + rows.csv + report.md).
# 3 scripts/p5_1_check.py over both runs. 4 header-only NET_REQLOG. 5 the copy is dropped by exact name (KEEP_DST=1 keeps it).
# Evidence: docs/evidence/p5_1_*.
set -euo pipefail
C=$1; SRC=$2; DST=$3; PY=${PY:-.venv/bin/python}; cd "$(dirname "$0")/.."
EXP_ENGINE=${EXP_ENGINE_MD5:?set EXP_ENGINE_MD5}
EXP_REPORT=${EXP_REPORT_MD5:?set EXP_REPORT_MD5}
EXP_ASSETS=${EXP_ASSETS_CSV_MD5:?set EXP_ASSETS_CSV_MD5}
EXP_ROWS=${EXP_ROWS_CSV_MD5:?set EXP_ROWS_CSV_MD5}
EXP_MD=${EXP_REPORT_MD_MD5:?set EXP_REPORT_MD_MD5}
: "${EXP_LEDGER_MD5_V2:?set EXP_LEDGER_MD5_V2}" "${EXP_LEDGER_MD5_V2_VALUED:?set EXP_LEDGER_MD5_V2_VALUED}" "${EXP_LEDGER_ROWS:?set EXP_LEDGER_ROWS}"
case "$DST" in cryptopnl_p4_5_1_*) ;; *) echo "FAIL: target DB must be named cryptopnl_p4_5_1_* (a scratch copy), got $DST"; exit 2;; esac
[ "$SRC" != "$DST" ] || { echo "FAIL: source == target"; exit 2; }
E=docs/evidence; OUT=logs/p5_1; mkdir -p "$E" "$OUT"; T0=$(date +%s)
# Architect ruling on PR #13 at 2cd2daf, item 5: a failed check is recorded, not fatal; p5_0_check, seed_rank and the evidence summary
# still run, and the script exits non-zero at the end if anything failed. One canonical run captures all 7 items.
FAILURES=(); fail() { echo "P5.1 FAIL: $*"; FAILURES+=("$*"); }
# item 4: p4_test outputs go to a scratch directory, never docs/evidence; the same path is used below.
P4E=${P4_EVIDENCE_DIR:-$(mktemp -d "${TMPDIR:-/tmp}/p5_1_p4_evidence.XXXXXX")}; export P4_EVIDENCE_DIR="$P4E"
RL=$E/p5_1_reqlog.txt
printf '# NET_REQLOG: P5.1 gated run (p4_test + report files x2); %s %s -> %s (%s). No request lines means 0 RPC and 0 HyperSync.\n' "$C" "$SRC" "$DST" "$(date -u +%Y-%m-%dT%H:%MZ)" > "$RL"
export NET_REQLOG="$PWD/$RL"
j() { $PY -c "import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2], {'d': d}))" "$@"; }
h() { $PY -c "import hashlib,sys;print(hashlib.md5(open(sys.argv[1],'rb').read()).hexdigest())" "$1"; }
echo "== 1 P4 gates (scripts/p4_test.sh $C $SRC $DST)"
# The dirty check counts only what p4_test changes: snapshot docs/evidence (git status + content md5s) just before p4_test and compare
# after it. Files p5_1_test.sh itself wrote before this point (e.g. the reqlog header) are part of the 'before' snapshot.
source scripts/p5_1_evidence_dirty_check.sh
ev_before=$(ev_snapshot)
rc=0; scripts/p4_test.sh "$C" "$SRC" "$DST" || rc=$?
ev_after=$(ev_snapshot)
if [ "$ev_before" != "$ev_after" ]; then fail "p4_test changed docs/evidence: $(diff <(echo "$ev_before") <(echo "$ev_after") | grep '^[<>]' | tr '\n' ' ')"
else echo "docs/evidence unchanged by p4_test (snapshot before == after; p4_test outputs: $P4E)"; fi
[ "$rc" = 0 ] || fail "p4_test rc $rc"
m=$(j "$P4E/p4_rebuild_$C.json" "d['engine_md5']" 2>/dev/null || echo missing); [ "$m" = "$EXP_ENGINE" ] || fail "engine md5 $m != EXP_ENGINE_MD5 $EXP_ENGINE"
r=$(j "$P4E/p4_reconcile_$C.json" "d['reconciliation']['total']['residual']" 2>/dev/null || echo missing); [ "$r" = 0 ] || fail "P4 residual $r (must be exactly 0)"
B=${GATE_BLOCK:-$(j "$P4E/p4_reconcile_$C.json" "d['as_of_block']" 2>/dev/null || echo "")}
[ -n "$B" ] || fail "no gate block (p4_test wrote no p4_reconcile json in $P4E, and GATE_BLOCK is unset)"
grep -E "^ledger_rows=|^ledger_md5_v2" "$P4E/p4_ledger_md5_$C.txt" || true
echo "engine md5 $m == EXP_ENGINE_MD5; P4 residual $r; gate block $B"
echo "== 2 report files x2 at block $B on $DST (--no-snapshot-upsert)"
SNAPQ="SELECT count(*), md5(coalesce(string_agg(concat_ws('|', wallet_group, asset_id, as_of_block, variant, qty, cost_basis_usdc, mark_price_usdc, mark_source, market_value_usdc, realized_pnl_usdc, unrealized_pnl_usdc, pending_lots, pending_disposals), ',' ORDER BY asset_id, variant), '')) FROM pnl_snapshot"
snap_before=$(psql -Atq -d "$DST" -c "$SNAPQ" 2>/dev/null || echo "unavailable")
for n in 1 2; do
  rm -rf "$OUT/run$n"
  CRYPTOPNL_DSN="dbname=$DST" $PY -m cryptopnl report --chain "$C" --as-of "$B" --expect-engine-md5 "$EXP_ENGINE" --no-snapshot-upsert --out "$OUT/run$n" > "$OUT/run$n.txt" 2> "$OUT/run$n.err" || fail "report run $n (see $OUT/run$n.err)"
  tail -1 "$OUT/run$n.txt" 2>/dev/null || true; grep '^STATS ' "$OUT/run$n.err" || true
done
snap_after=$(psql -Atq -d "$DST" -c "$SNAPQ" 2>/dev/null || echo "unavailable")
[ "$snap_before" = "$snap_after" ] || fail "pnl_snapshot changed on the copy ($snap_before -> $snap_after)"
echo "pnl_snapshot on the copy unchanged by --no-snapshot-upsert: $snap_after"
echo "== 3 checks"
CRYPTOPNL_DSN="dbname=$DST" $PY scripts/p5_1_check.py "$C" "$OUT/run1" "$OUT/run2" "$RL" "$EXP_ASSETS" "$EXP_ROWS" "$EXP_MD" "$EXP_REPORT" | tee "$E/p5_1_checks_$C.txt" || fail "p5_1_check"
for f in report.json assets.csv rows.csv report.md; do [ -f "$OUT/run1/$f" ] && cp "$OUT/run1/$f" "$E/p5_1_${f%.*}_$C.${f##*.}" || fail "missing $OUT/run1/$f"; done
for n in 1 2; do [ -f "$OUT/run$n.txt" ] && cp "$OUT/run$n.txt" "$E/p5_1_report_run${n}_$C.txt" || true; done
echo "== 3b p5_0_check and seed_rank on the copy (read-only)"
rc50=0; CRYPTOPNL_DSN="dbname=$DST" $PY scripts/p5_0_check.py "$C" "$OUT/run1" "$OUT/run2" "$RL" > "$E/p5_1_p5_0_checks_$C.txt" 2>&1 || rc50=$?
[ "$rc50" = 0 ] || fail "p5_0_check exit code $rc50"
echo "p5_0_check exit code $rc50: $(grep -E 'CHECKS (PASS|FAIL)' "$E/p5_1_p5_0_checks_$C.txt" | tail -1)"
src=0; CRYPTOPNL_DSN="dbname=$DST" $PY scripts/p4_2_seed_rank_check.py "$C" --out "$E/p5_1_seed_rank_check_$C.json" > "$OUT/seed_rank.txt" 2>&1 || src=$?
[ "$src" = 0 ] || fail "seed_rank exit code $src"
echo "seed_rank exit code $src"
echo "== 3c evidence summary"
P5_1_GATED_RUN=1 $PY scripts/p5_1_evidence.py "$C" "$DST" "$OUT/run1" "$OUT/run2" "$P4E/p4_ledger_md5_${C}_copy.txt" "$P4E/p4_rebuild_$C.json" "$P4E/p4_reconcile_$C.json" \
  "$snap_before" "$snap_after" "$E/p5_1_seed_rank_check_$C.json" "$src" "$E/p5_1_p5_0_checks_$C.txt" "$E/p5_1_checks_$C.txt" "${OLD_EXP_REPORT_MD5:-ea6ce938}" \
  | tee "$E/p5_1_evidence_summary_$C.txt" || fail "evidence summary"
echo "== 4 cleanup"
if [ "${KEEP_DST:-0}" = 1 ]; then echo "kept $DST (KEEP_DST=1)"; else dropdb --if-exists "$DST"; echo "dropped $DST (if it existed)"; fi
if [ "${#FAILURES[@]}" -gt 0 ]; then
  echo "P5.1 FAIL chain $C: ${#FAILURES[@]} failed check(s) (all steps ran; see above):"; for f in "${FAILURES[@]}"; do echo "  - $f"; done
  exit 1
fi
echo "P5.1 PASS chain $C report_md5 $(j "$E/p5_1_report_$C.json" "d['report_md5']") assets $(h "$E/p5_1_assets_$C.csv") rows $(h "$E/p5_1_rows_$C.csv") md $(h "$E/p5_1_report_$C.md") ($(( $(date +%s) - T0 )) s)"
