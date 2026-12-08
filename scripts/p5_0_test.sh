#!/usr/bin/env bash
# P5.0 gated run (architect's revised P5 plan; approved by user_default 2026-12-07). ONE run, offline: no RPC, no HyperSync.
#   EXP_LEDGER_MD5_V2=eaead37d4a6b3e7e678f5b375cc8b6fd EXP_LEDGER_ROWS=1647 EXP_LEDGER_MD5_V2_VALUED=9fb7f563a36e861f1246873abd5e4d7e \
#   EXP_ENGINE_MD5=<canonical engine md5> EXP_REPORT_MD5=<md5> scripts/with_ledger_pg.sh scripts/p5_0_test.sh 8453 cryptopnl_p41_base cryptopnl_p4_5_0_run
# 1 the P4 gates, unchanged: scripts/p4_test.sh SRC -> a fresh COPY (v2 / v2_valued / rows, rebuild == incremental, engine md5,
#   reconciliation residual 0, snapshot x2, pure-engine unit suites); 2 `cryptopnl report` twice on the copy at the P4 gate block;
# 3 scripts/p5_0_check.py over both runs; 4 header-only NET_REQLOG; 5 the copy is dropped by exact name (KEEP_DST=1 keeps it).
# Writes only to the copy. The source DB is read (createdb -T) and never written. Evidence: docs/evidence/p5_0_*.
set -euo pipefail
C=$1; SRC=$2; DST=$3; PY=${PY:-.venv/bin/python}; cd "$(dirname "$0")/.."
EXP_ENGINE=${EXP_ENGINE_MD5:?set EXP_ENGINE_MD5 (canonical engine md5, docs/P4_RESULTS.md §13c)}
EXP_REPORT=${EXP_REPORT_MD5:?set EXP_REPORT_MD5 (canonical report_md5, docs/P5_RESULTS.md)}
case "$DST" in cryptopnl_p4_5_0_*) ;; *) echo "FAIL: target DB must be named cryptopnl_p4_5_0_* (a scratch copy), got $DST"; exit 2;; esac
E=docs/evidence; OUT=logs/p5_0; mkdir -p "$E" "$OUT"; T0=$(date +%s); fail() { echo "P5.0 FAIL: $*"; exit 1; }
RL=$E/p5_0_reqlog.txt
printf '# NET_REQLOG: P5.0 gated run (p4_test + report x2); %s %s -> %s (%s). No request lines means 0 RPC and 0 HyperSync.\n' "$C" "$SRC" "$DST" "$(date -u +%Y-%m-%dT%H:%MZ)" > "$RL"
export NET_REQLOG="$PWD/$RL"
j() { $PY -c "import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2], {'d': d}))" "$@"; }
echo "== 1 P4 gates (scripts/p4_test.sh $C $SRC $DST)"
P4E=${P4_EVIDENCE_DIR:-$(mktemp -d "${TMPDIR:-/tmp}/p5_0_p4_evidence.XXXXXX")}; export P4_EVIDENCE_DIR="$P4E"   # p4_test outputs, never docs/evidence
rc=0; scripts/p4_test.sh "$C" "$SRC" "$DST" || rc=$?
[ "$rc" = 0 ] || fail "p4_test rc $rc"
m=$(j "$P4E/p4_rebuild_$C.json" "d['engine_md5']"); [ "$m" = "$EXP_ENGINE" ] || fail "engine md5 $m != EXP_ENGINE_MD5 $EXP_ENGINE"
r=$(j "$P4E/p4_reconcile_$C.json" "d['reconciliation']['total']['residual']"); [ "$r" = 0 ] || fail "residual $r"
B=${GATE_BLOCK:-$(j "$P4E/p4_reconcile_$C.json" "d['as_of_block']")}
echo "engine md5 $m == EXP_ENGINE_MD5; residual $r; gate block $B"
echo "== 2 report x2 at block $B on $DST"
for n in 1 2; do
  CRYPTOPNL_DSN="dbname=$DST" $PY -m cryptopnl report --chain "$C" --as-of "$B" --expect-engine-md5 "$EXP_ENGINE" --out "$OUT/run$n" > "$OUT/run$n.txt" 2> "$OUT/run$n.err" || fail "report run $n (see $OUT/run$n.err)"
  tail -1 "$OUT/run$n.txt"; grep '^STATS ' "$OUT/run$n.err" || true
  psql -Atq -d "$DST" -c "SELECT concat_ws('|', wallet_group, asset_id, as_of_block, variant, qty, cost_basis_usdc, mark_price_usdc, mark_source, market_value_usdc,
    realized_pnl_usdc, unrealized_pnl_usdc, pending_lots, pending_disposals) FROM pnl_snapshot WHERE as_of_block=$B AND asset_id IN (SELECT id FROM asset WHERE chain_id=$C)
    ORDER BY asset_id, variant" > "$OUT/snapshot_rows_$n.txt"
done
cmp "$OUT/snapshot_rows_1.txt" "$OUT/snapshot_rows_2.txt" || fail "pnl_snapshot rows differ between runs"
echo "pnl_snapshot rows identical across runs: $(wc -l < "$OUT/snapshot_rows_1.txt") rows, md5 $(md5sum < "$OUT/snapshot_rows_1.txt" | cut -c1-32)"
u2=$($PY -c "import json,sys; s=json.loads(open(sys.argv[1]).read().strip().splitlines()[-1]); u=s['upsert']; print(u['inserted'], u['updated'], u['deleted'])" "$OUT/run2.txt")
[ "$u2" = "0 0 0" ] || fail "second upsert changed rows (inserted updated deleted: $u2)"
echo "second upsert: inserted 0, updated 0, deleted 0"
cp "$OUT/run1/report.json" "$E/p5_0_report_$C.json"; cp "$OUT/run1.txt" "$E/p5_0_report_run1_$C.txt"; cp "$OUT/run2.txt" "$E/p5_0_report_run2_$C.txt"
cp "$OUT/snapshot_rows_1.txt" "$E/p5_0_snapshot_rows_$C.txt"
echo "== 3 checks"
CRYPTOPNL_DSN="dbname=$DST" $PY scripts/p5_0_check.py "$C" "$OUT/run1" "$OUT/run2" "$RL" "$EXP_ENGINE" "$EXP_REPORT" | tee "$E/p5_0_checks_$C.txt" || fail "checks"
echo "== 4 cleanup"
if [ "${KEEP_DST:-0}" = 1 ]; then echo "kept $DST (KEEP_DST=1)"; else dropdb "$DST"; echo "dropped $DST"; fi
echo "P5.0 PASS chain $C report_md5 $(j "$E/p5_0_report_$C.json" "d['report_md5']") ($(( $(date +%s) - T0 )) s)"
echo "NEXT (LAST step, not run here): user_default's Q5 canonical pnl_snapshot upsert on $SRC:"
echo "  ALLOW_CANONICAL_SNAPSHOT=user_default_q5 EXP_LEDGER_MD5_V2=... EXP_LEDGER_ROWS=... EXP_LEDGER_MD5_V2_VALUED=... EXP_ENGINE_MD5=... scripts/with_ledger_pg.sh scripts/p5_0_canonical_snapshot.sh $C $SRC $B"
