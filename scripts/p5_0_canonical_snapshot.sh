#!/usr/bin/env bash
# P5.0 LAST step (user_default's Q5 answer, relayed by the CoS 2026-12-07): after ALL canonical P5.0 gates pass, upsert pnl_snapshot
# into the canonical DB itself (cryptopnl_p41_base) at the P4 gate block, for both variants (all, excl_low), idempotently. Writes ONLY
# pnl_snapshot (the report's reads run in a READ ONLY transaction and the engine is replayed in memory). Then re-checks that the v2,
# v2_valued and engine md5s are unchanged, and re-runs the upsert to show inserted 0 / updated 0 / deleted 0.
#   EXP_LEDGER_MD5_V2=... EXP_LEDGER_ROWS=... EXP_LEDGER_MD5_V2_VALUED=... EXP_ENGINE_MD5=... \
#   scripts/with_ledger_pg.sh scripts/p5_0_canonical_snapshot.sh 8453 cryptopnl_p41_base <gate block>
# Refuses to run unless docs/evidence/p5_0_checks_<chain>.txt ends with 'P5.0 CHECKS PASS' and ALLOW_CANONICAL_SNAPSHOT=user_default_q5.
# Evidence: docs/evidence/p5_0_canonical_snapshot_<chain>.txt (+ the ledger md5 files p5_0_canonical_ledger_md5_<chain>_{before,after}.txt).
set -euo pipefail
C=$1; DB=$2; B=$3; PY=${PY:-.venv/bin/python}; cd "$(dirname "$0")/.."
EXP_V2=${EXP_LEDGER_MD5_V2:?set EXP_LEDGER_MD5_V2}; EXP_VAL=${EXP_LEDGER_MD5_V2_VALUED:?set EXP_LEDGER_MD5_V2_VALUED}
EXP_ROWS=${EXP_LEDGER_ROWS:?set EXP_LEDGER_ROWS}; EXP_ENGINE=${EXP_ENGINE_MD5:?set EXP_ENGINE_MD5}
EXP_REPORT=${EXP_REPORT_MD5:?set EXP_REPORT_MD5 (canonical report_md5, docs/P5_RESULTS.md)}
[ "${ALLOW_CANONICAL_SNAPSHOT:-}" = user_default_q5 ] || { echo "refusing: set ALLOW_CANONICAL_SNAPSHOT=user_default_q5 (the Q5 go) to write pnl_snapshot on $DB"; exit 2; }
E=docs/evidence; mkdir -p "$E" logs; LOG=$E/p5_0_canonical_snapshot_$C.txt; : > "$LOG"
fail() { echo "P5.0 CANONICAL SNAPSHOT FAIL: $*" | tee -a "$LOG"; exit 1; }
say() { echo "$*" | tee -a "$LOG"; }
tail -1 "$E/p5_0_checks_$C.txt" 2>/dev/null | grep -qx "P5.0 CHECKS PASS" || fail "canonical P5.0 checks did not pass ($E/p5_0_checks_$C.txt); this is the LAST step"
RL=logs/p5_0_canonical_snapshot_reqlog.txt; printf '# NET_REQLOG: P5.0 canonical pnl_snapshot upsert on %s (%s). No request lines means 0 RPC and 0 HyperSync.\n' "$DB" "$(date -u +%Y-%m-%dT%H:%MZ)" > "$RL"
export NET_REQLOG="$PWD/$RL" CRYPTOPNL_DSN="dbname=$DB"
Q() { psql -Atq -d "$DB" -c "$1"; }
hashes() {   # v2, v2_valued, rows (ledger md5, read-only) + engine: fifo_lot / lot_disposal table md5s and the last fifo_run md5
  $PY -m cryptopnl ledger-md5 --chain "$C" --out "$1" >/dev/null 2>&1
  grep -E "^ledger_md5_v2=|^ledger_md5_v2_valued=|^ledger_rows=" "$1" | tr '\n' ' '
  $PY -c "import json; from cryptopnl import db, p4; c = db.connect(); c.execute('SET TRANSACTION READ ONLY'); m = p4.table_md5(c, int('$C')); c.rollback()
r = c.execute('SELECT lots_md5 FROM fifo_run WHERE chain_id=%s ORDER BY id DESC LIMIT 1', (int('$C'),)).fetchone(); c.rollback()
print(' '.join(f'{k}={v}' for k, v in m.items()) + ' fifo_run_lots_md5=' + str(r[0] if r else None))"
}
snap_counts() { Q "SELECT 'pnl_snapshot rows (chain $C)='||count(*) FILTER (WHERE asset_id IN (SELECT id FROM asset WHERE chain_id=$C))||' (all chains)='||count(*)
  ||' at block $B: '||coalesce(string_agg(DISTINCT variant, ','), '-')||' md5='||coalesce(md5(string_agg(concat_ws('|', wallet_group, asset_id, as_of_block, variant, qty::text,
  cost_basis_usdc::text, mark_price_usdc::text, mark_source, market_value_usdc::text, realized_pnl_usdc::text, unrealized_pnl_usdc::text, pending_lots, pending_disposals),
  ',' ORDER BY asset_id, variant) FILTER (WHERE as_of_block=$B AND asset_id IN (SELECT id FROM asset WHERE chain_id=$C))), '-') FROM pnl_snapshot"; }
say "== P5.0 canonical pnl_snapshot upsert, LAST step: $DB, chain $C, block $B, $(date '+%Y-%m-%d %H:%M %Z')"
say "== before"; HB=$(hashes $E/p5_0_canonical_ledger_md5_${C}_before.txt); say "$HB"; say "$(snap_counts)"
echo "$HB" | grep -q "ledger_md5_v2=$EXP_V2 " && echo "$HB" | grep -q "ledger_md5_v2_valued=$EXP_VAL " && echo "$HB" | grep -q "ledger_rows=$EXP_ROWS " \
  || fail "before: v2 / v2_valued / rows differ from the baselines"
# The stored fifo_run on the canonical DB is informational: it predates the 2026-11-13 reprice of entry 40626 (p41_base was not
# rebuilt after it). The engine gate uses the report's in-memory replay (report.json engine_md5), checked below after run 1.
for n in 1 2; do
  say "== upsert run $n"
  $PY -m cryptopnl report --chain "$C" --as-of "$B" --expect-engine-md5 "$EXP_ENGINE" --out "logs/p5_0_canonical_run$n" > "logs/p5_0_canonical_run$n.txt" 2> >(grep -v '^STATS ' >> "$LOG") || fail "report run $n"   # stderr (engine_state warning) to the log
  S=$(tail -1 "logs/p5_0_canonical_run$n.txt"); say "$S"
  say "$(snap_counts)"
done
say "== after"; HA=$(hashes $E/p5_0_canonical_ledger_md5_${C}_after.txt); say "$HA"
[ "$HA" = "$HB" ] || fail "v2 / v2_valued / engine md5s changed across the upsert"
say "v2, v2_valued, fifo_lot / lot_disposal tables and stored fifo_run unchanged: OK"
E1=$($PY -c "import json;print(json.load(open('logs/p5_0_canonical_run1/report.json'))['engine']['engine_md5'])"); E2=$($PY -c "import json;print(json.load(open('logs/p5_0_canonical_run2/report.json'))['engine']['engine_md5'])")
[ "$E1" = "$EXP_ENGINE" ] && [ "$E2" = "$EXP_ENGINE" ] || fail "report engine md5 (in-memory replay) $E1 / $E2 != EXP_ENGINE_MD5 $EXP_ENGINE"
say "report engine md5 (in-memory replay) $E1 == EXP_ENGINE_MD5: OK"
M1=$($PY -c "import json;print(json.load(open('logs/p5_0_canonical_run1/report.json'))['report_md5'])"); M2=$($PY -c "import json;print(json.load(open('logs/p5_0_canonical_run2/report.json'))['report_md5'])")
[ "$M1" = "$M2" ] || fail "report_md5 differs between the two upsert runs: $M1 / $M2"
[ "$M1" = "$EXP_REPORT" ] || fail "report_md5 $M1 != EXP_REPORT_MD5 $EXP_REPORT_MD5"
say "report_md5 $M1 (both runs)"
U2=$($PY -c "import json,sys; u=json.loads(open(sys.argv[1]).read().strip().splitlines()[-1])['upsert']; print(u['inserted'], u['updated'], u['deleted'])" logs/p5_0_canonical_run2.txt)
[ "$U2" = "0 0 0" ] || fail "second upsert changed rows (inserted updated deleted: $U2)"
say "second upsert: inserted 0, updated 0, deleted 0"
[ "$(grep -vc '^#' "$RL")" = 0 ] || fail "reqlog has request lines"
say "reqlog header-only: 0 RPC, 0 HyperSync"
say "P5.0 CANONICAL SNAPSHOT PASS"
