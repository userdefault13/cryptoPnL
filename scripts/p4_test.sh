#!/usr/bin/env bash
# P4 test (DESIGN §4 P4, §8 'P4 rulings (2026-10-28)', 'P4 rulings 2', 'P4 rulings 3'). ONE run, offline: no HyperSync, no RPC (marks come from
# stored P3 prices). Reads the source DB, writes only to a fresh COPY of it (never the template):
#   scripts/with_ledger_pg.sh scripts/p4_test.sh 8453 cryptopnl_p3_base cryptopnl_p4_base
# Steps: 1 ledger md5 v2 (structural) + v2_valued (valued) + rows of the source == the recorded baselines (v1 and v1 over the
#   pre-P4.1 rows are printed, not gated); 2 createdb -T source copy, migrate (013) on the copy, ledger md5 unchanged;
# 3 full rebuild; 4 incremental (rebuild to the median block, persist, reload from the DB, continue) -> md5s equal the rebuild's;
# 5 reconciliation against an INDEPENDENT ledger side (ledger rows only, its own FIFO and running balance) per asset and in total
# (tol 0.01 USDC) at as_of_block = the last ledger block unless --as-of (P4 rulings 4; marks at as_of); 6 snapshot twice -> byte-identical;
# 7 unit suites. Outcome: exit 0 'P4 PASS'; exit 3 'P4 FLAGGED' = identity and md5s hold but the ledger has an UNEXPLAINED GAP
# (balance with no recorded inflow; real-ledger acceptance deferred to P4.1); exit 1 'P4 FAIL'. Evidence: $P4_EVIDENCE_DIR/p4_*_<chain>.* (never docs/evidence)
set -euo pipefail
C=$1; SRC=$2; DST=$3; PY=${PY:-.venv/bin/python}; cd "$(dirname "$0")/.."
# v2 baseline: the canonical value is recorded in docs/P4_RESULTS.md §12 after the canonical P4.1 run (no default until then).
EXP_MD5=${EXP_LEDGER_MD5_V2:?set EXP_LEDGER_MD5_V2 (canonical ledger_md5_v2 baseline, docs/P4_RESULTS.md §12)}
# v2_valued (P4.2): v2 + the four price fields; the VALUED gate (canonical 9fb7f563a36e861f1246873abd5e4d7e over 1647 rows, P4_RESULTS §13 / §13c).
EXP_VAL=${EXP_LEDGER_MD5_V2_VALUED:?set EXP_LEDGER_MD5_V2_VALUED (canonical ledger_md5_v2_valued baseline, docs/P4_RESULTS.md §13)}
EXP_ROWS=${EXP_LEDGER_ROWS:?set EXP_LEDGER_ROWS (canonical ledger row count, docs/P4_RESULTS.md §12)}
PRE_V1=210a71d811fd872a970b1d11770ced05   # canonical pre-P4.1 v1 (1321 rows): informational only
case "$DST" in cryptopnl_p4_*) ;; *) echo "FAIL: target DB must be named cryptopnl_p4_* (a copy), got $DST"; exit 2;; esac
[ "$SRC" != "$DST" ] || { echo "FAIL: source == target"; exit 2; }
# Architect ruling on PR #13 at 2cd2daf, item 4: p4_test never writes into docs/evidence. Its outputs go to P4_EVIDENCE_DIR (a temp or
# scratch directory; the caller, e.g. p5_1_test.sh, passes the same path). Unset: a fresh temp directory, printed below.
E=${P4_EVIDENCE_DIR:-$(mktemp -d "${TMPDIR:-/tmp}/p4_evidence.XXXXXX")}; case "$E" in docs/evidence|docs/evidence/*|*/docs/evidence|*/docs/evidence/*) echo "FAIL: p4_test must not write into docs/evidence (P4_EVIDENCE_DIR=$E)"; exit 2;; esac
mkdir -p "$E" logs; echo "p4_test outputs: $E"
T0=$(date +%s); fail() { echo "P4 FAIL: $*"; exit 1; }
j() { $PY -c "import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2], {'d': d}))" "$@"; }
echo "== 1 source ledger md5 ($SRC)"
CRYPTOPNL_DSN="dbname=$SRC" $PY -m cryptopnl ledger-md5 --chain "$C" --out "$E/p4_ledger_md5_$C.txt" 2>/dev/null | tail -1
grep -q "^ledger_md5_v2=$EXP_MD5$" "$E/p4_ledger_md5_$C.txt" && grep -q "^ledger_rows=$EXP_ROWS$" "$E/p4_ledger_md5_$C.txt" \
  || fail "source ledger md5 v2/rows differ from $EXP_MD5/$EXP_ROWS (structural gate)"
grep -q "^ledger_md5_v2_valued=$EXP_VAL$" "$E/p4_ledger_md5_$C.txt" || fail "source ledger_md5_v2_valued differs from $EXP_VAL (valued gate)"
echo "v2 $EXP_MD5 (structural gate) and v2_valued $EXP_VAL (valued gate) over $EXP_ROWS rows: OK"
k() { grep "^$1=" "$E/p4_ledger_md5_$C.txt" | cut -d= -f2; }
echo "v1 $(k ledger_md5_v1); v1 over pre-P4.1 rows $(k ledger_md5_v1_pre_p4_1) ($(k ledger_rows_pre_p4_1) rows; moved by rule 2 by design; pre-P4.1 v1 was $PRE_V1)"
echo "v1 over untouched-tx rows (continuity) $(k ledger_md5_v1_untouched_txs) ($(k ledger_rows_untouched_txs) rows; excluded $(k untouched_excluded_txs) P4.1-touched txs = $(k internal_eth_txs) internal-ETH + $(k pocket_txs) pocket); not gated"
echo "== 2 copy $SRC -> $DST, migrate the copy"
dropdb --if-exists "$DST"; createdb -T "$SRC" "$DST"
CRYPTOPNL_DSN="dbname=$DST" $PY -m cryptopnl migrate 2>/dev/null | tail -1
CRYPTOPNL_DSN="dbname=$DST" $PY -m cryptopnl ledger-md5 --chain "$C" --out "$E/p4_ledger_md5_${C}_copy.txt" 2>/dev/null >/dev/null
diff <(grep -v '^#' "$E/p4_ledger_md5_$C.txt") <(grep -v '^#' "$E/p4_ledger_md5_${C}_copy.txt") || fail "copy ledger differs from source"
echo "== 3 full rebuild"
CRYPTOPNL_DSN="dbname=$DST" $PY -m cryptopnl.p4 rebuild --chain "$C" --out "$E/p4_rebuild_$C.json" > /dev/null
echo "rebuild $(j "$E/p4_rebuild_$C.json" "d['engine_md5'], d['fifo_lot_md5'], d['lot_disposal_md5'], d['lots'], d['disposals']")"
X=$(psql -Atq -d "$DST" -c "SELECT percentile_disc(0.5) WITHIN GROUP (ORDER BY block_number) FROM ledger_entry WHERE chain_id=$C")
echo "== 4 incremental from block $X"
CRYPTOPNL_DSN="dbname=$DST" $PY -m cryptopnl.p4 incremental --chain "$C" --split-block "$X" --out "$E/p4_incremental_$C.json" > /dev/null
for k in engine_md5 fifo_lot_md5 lot_disposal_md5 lots disposals; do
  a=$(j "$E/p4_rebuild_$C.json" "d['$k']"); b=$(j "$E/p4_incremental_$C.json" "d['$k']")
  [ "$a" = "$b" ] || fail "rebuild vs incremental $k: $a != $b"; done
[ "$(j "$E/p4_incremental_$C.json" "d['head_md5']==d['head_md5_reloaded_from_db']")" = True ] || fail "state round trip through the DB changed the md5"
echo "incremental == rebuild: OK"
echo "== 5 reconciliation"
rc=0; CRYPTOPNL_DSN="dbname=$DST" $PY -m cryptopnl.p4 reconcile --chain "$C" --out "$E/p4_reconcile_$C.json" > /dev/null || rc=$?
[ "$rc" = 0 ] || [ "$rc" = 3 ] || [ "$rc" = 1 ] || fail "reconcile crashed (rc $rc)"
j "$E/p4_reconcile_$C.json" "'as_of_block=%s set_by=%s acceptance=%s identity_pass=%s total_residual=%s exits=%s failures=%s' % (d['as_of_block'], d['as_of']['set_by'], d['reconciliation']['acceptance'], d['reconciliation']['identity_pass'], d['reconciliation']['total']['residual'], d['reconciliation']['exits'], d['reconciliation']['failures'])"
j "$E/p4_reconcile_$C.json" "'\\n'.join('UNEXPLAINED GAP asset %s: qty %s in %s events, blocks %s..%s' % (a, g['qty'], g['events'], g['first_block'], g['last_block']) for a, g in sorted(d['reconciliation']['unexplained_gap'].items())) or 'no unexplained gap'"
j "$E/p4_reconcile_$C.json" "'pockets (P4.1 rule 7): ghst_gate=%s owner_mismatch_legs=%s' % (d.get('pockets', {}).get('ghst_gate'), d.get('pockets', {}).get('pocket_owner_mismatch', {}).get('legs'))"
# GHST pocket gate (P4.1 rule 7; P4.2: a missing gate fails, in == out pinned to EXP_GHST_POCKET_WEI, default the canonical wei)
pg=$($PY -c "import json,sys; from cryptopnl.pockets import ghst_gate_error as e; print(e(json.load(open(sys.argv[1])), int(sys.argv[2])) or 'ok')" \
  "$E/p4_reconcile_$C.json" "${EXP_GHST_POCKET_WEI:-652629999999999997500}")
[ "$pg" = ok ] || fail "GHST pocket gate: $pg"
echo "== 6 snapshot x2"
# P5.0 guard (architect ruling, PR #11 at 8712ac8): the copy's stored engine is the rebuild of step 3, so it is fresh; the flag only
# lets the second run replace the first run's pnl_snapshot rows. A stale stored engine still refuses.
for n in 1 2; do CRYPTOPNL_DSN="dbname=$DST" $PY -m cryptopnl.p4 snapshot --chain "$C" --replace-existing-snapshot --out "$E/p4_snapshot_${C}_$n.json" 2>> logs/p4_snapshot_guard_$C.err | tail -1; done
cmp "$E/p4_snapshot_${C}_1.json" "$E/p4_snapshot_${C}_2.json" || fail "snapshots differ"
echo "snapshot byte-identical: OK ($(md5sum < "$E/p4_snapshot_${C}_1.json" | cut -c1-32))"
echo "== 7 unit suites (pure engine)"
u=$($PY -m unittest -q tests.test_fifo_golden tests.test_fifo_recompute tests.test_fifo_rulings tests.test_p4_rulings3 tests.test_p4_adapter tests.test_entry_key tests.test_p4_1_inflows tests.test_p4_1_pockets 2>&1 | tail -1); echo "$u"
[ "$u" = OK ] || fail "unit suites: $u"
[ "$rc" != 1 ] || fail "reconciliation residual above 0.01 USDC or qty mismatch (see $E/p4_reconcile_$C.json)"
if [ "$rc" = 3 ]; then
  echo "P4 FLAGGED chain $C: identity within 0.01 USDC, md5s equal; UNEXPLAINED GAP reported above (real-ledger acceptance deferred to P4.1) ($(( $(date +%s) - T0 )) s)"
  exit 3; fi
echo "P4 PASS chain $C ($(( $(date +%s) - T0 )) s)"
