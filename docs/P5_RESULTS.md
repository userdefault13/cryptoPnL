# P5.0 results: core report + seed_rank_check verdicts (branch p5.0-report)

Plan: the architect's revised P5 plan (2026-11-22; D1 UI now, D2 yes, D3 no, D4 later, D5 no), approved by user_default on
2026-12-07. This branch is **P5.0 only**. Base: main `ac071fd` (PR #10).

**Status: code + unit tests done; the canonical gated run on omarchywin (`cryptopnl_p41_base`, :5442) is BLOCKED on the abra
unlock** (checked 2026-12-07 1:29 PM and 1:39 PM PT: `abra unlock-status` -> locked). Nothing ran on the ledger PG (5442) yet; no RPC,
no HyperSync. Unlock (user_default): `ssh -t user_default@omarchywin 'XDG_RUNTIME_DIR=/run/user/$(id -u) ~/.local/bin/abra unlock'`.

## What changed
- `scripts/p4_2_seed_rank_check.py`: verdicts `no change` (exit 0), `change, no ledger impact` (choices differ,
  `ledger_rows_on_a_changed_choice == 0`, exit 0), `CHANGE` (> 0, exit 1). Tests: `SeedRankVerdict` (pure, all three + exit codes)
  and `SeedRankCheckScript` (unit DB: no change, no ledger impact, CHANGE with a ledger row on the moved point).
- `cryptopnl/report.py` + `python -m cryptopnl report --as-of <gate block> [--chain 8453] [--out DIR]`:
  - All reads in ONE `SET TRANSACTION READ ONLY` transaction (`SHOW transaction_read_only` = on at start and end, recorded in
    `checks.read_only_transaction`), rolled back. The engine replays the ledger rows in memory (no fifo_lot / lot_disposal reads).
  - `DIR/report.json`: sorted keys, Decimal values as strings (no floats, checked), `report_md5` = md5 of the compact canonical JSON
    without `generated_at` and `report_md5`.
  - Headline (D2): trading realized + unrealized per variant (`all`, `excl_low`). Separate lines: income (DAO claim at FMV, rarity
    farming, general; `income_lines`), tradeless-gas expense (`gas_expense_usdc`), all expenses by disposal kind, and
    `net incl. income and expenses` = trading total + income - expenses (shown, never merged).
  - NFTs (D3): ALL excluded from unrealized and counted. The report overrides the P4 Q8 switch with `ExcludeNft` (report only;
    `p4_policy.json` is unchanged, so every P4 gate is unchanged). The fixed line is always present, even at 0:
    `N NFTs held have no market price at block B and are left out of unrealized PnL (not valued at 0 or at cost).` plus per-category
    counts (gotchis_and_portals, wearables, parcels, installations, tiles, forge_items, other_nfts).
  - Exits: `Moved out, not sold` (count, pending, basis, display value, one row per exit with tx hash + basescan link), note
    `Shown for reference only; not in realized or unrealized PnL.` display_mv is in no total (test pins it).
  - Footer (`disclaimer`): `Not financial or tax advice. Values use on-chain prices at each block; items without a price are excluded
    and counted, never set to 0. FIFO cost basis.` Owner is `user_default`; a test fails on the personal name.
  - pnl_snapshot: idempotent upsert (ON CONFLICT on the PK, unchanged rows left alone, stale rows of the same chain / block / variant
    deleted) for both variants, in a separate write transaction. No schema change (pnl_snapshot is migration 013), so no new migration.
- `scripts/p5_0_test.sh` (gated run) + `scripts/p5_0_check.py` (gates). See below.
- `tests/test_p4_2_followups.py`: `test_committed_reqlogs_hold_real_sources_only` now reads only NET_REQLOG files (`*reqlog*`) and
  skips `#` header lines. On main it failed on two files PR #10 committed (`p4_2_canon_p4_test_netreq.log`, a console log, and the
  `# NET_REQLOG` header of `p4_2_canon_p4_test_reqlog.txt`).

## Gates (scripts/p5_0_test.sh, once abra is unlocked)
```
EXP_LEDGER_MD5_V2=eaead37d4a6b3e7e678f5b375cc8b6fd EXP_LEDGER_ROWS=1647 EXP_LEDGER_MD5_V2_VALUED=9fb7f563a36e861f1246873abd5e4d7e \
EXP_ENGINE_MD5=a029e30979832d6024ee06824f2af5b9 scripts/with_ledger_pg.sh scripts/p5_0_test.sh 8453 cryptopnl_p41_base cryptopnl_p4_5_0_run
```
1. P4 gates unchanged via `scripts/p4_test.sh` on a fresh copy: v2 `eaead37d…` (1647 rows), v2_valued `9fb7f563…`, rebuild ==
   incremental, engine md5 == `EXP_ENGINE_MD5`, reconciliation residual exactly 0, snapshot x2, pure-engine suites.
2. `report` twice at the P4 gate block (as_of of `p4_reconcile_8453.json`) on the copy; pnl_snapshot rows dumped and compared;
   the second upsert must insert / update / delete 0 rows.
3. `p5_0_check.py`: report_md5 recomputed == stored and equal across runs (= the new EXP_REPORT_MD5, recorded here after the run);
   per-asset sums == totals (both variants); headline = realized + unrealized; net line; realized == the `lot_disposal` sum in the
   DB (both variants); no 0 price in report.json or in ledger_entry / price_point / p3_mark / pnl_snapshot; read-only on/on; engine
   md5 of the in-memory replay; report-policy reconciliation PASS; fixed copy; header-only NET_REQLOG (0 RPC, 0 HyperSync).
4. The copy is dropped by exact name.

Engine md5 gate: `EXP_ENGINE_MD5=a029e30979832d6024ee06824f2af5b9` (architect, 2026-12-07; the value of the canonical p4_test after
the 2026-11-13 reprice of entry 40626, P4_RESULTS §13c). No P5.0 gate or script references the older pre-reprice value.

## Architect answers on PR #11 (2026-12-07), applied
1. Engine md5 gate = `a029e30979832d6024ee06824f2af5b9`.
2. `p4_policy.json` unchanged. The report-level `ExcludeNft` override is kept and recorded in report.json `policy_overrides`
   (`{"nft_mark": "exclude_all_nfts_d3"}`; test). report.json prints the report-policy residual under `checks.report_residual`
   (`total_residual`, `abs_total_residual`, `tolerance` 1E-30, `ok`); a test asserts |report residual| <= SUM_TOL and that a larger
   residual is flagged. `p5_0_test.sh` still requires P4's reconciliation residual to be exactly 0 (from `p4_reconcile`).
3. The NFT category key `gotchis_and_portals` stays; each category carries a `label` for user-facing / md copy
   ('Gotchis and portals', 'Wearables', 'Parcels', 'Installations', 'Tiles', 'Forge items', 'Other NFTs'); the printed copy uses labels.
4. Net uses all expenses (`expenses_usdc`). `expenses_by_kind_usdc` is kept, plus `expenses_by_kind_labels`: kind `fee` =
   'Gas with no trade', kind `spend` = 'Spends'. `checks.expenses_by_kind` records the sum of kinds, expenses_usdc, the fee kind,
   gas_expense_usdc and three booleans. Tests (synthetic: fee 0.75 + spend 0.25) and `p5_0_check.py` assert the kinds sum to
   expenses_usdc and the fee kind equals gas_expense_usdc, with no other kinds. From the code (`fifo.py`): only kinds `fee`
   (gas with no trade leg) and `spend` (DESIGN §9 r9) set `expense`; `expenses_usdc` sums every disposal's expense and
   `gas_expense_usdc` sums kind `fee`. On the MBP's local P4.1 DB (non-canonical, 1639 rows, no spend rows): 'Gas with no trade'
   6.2287…, 'Spends' 0, all expenses 6.2287…. The committed canonical P4 evidence has expenses_usdc 6.3870… and gas_expense_usdc
   6.3653…, a difference of 0.0216… that is presumably the spend kind; the canonical split is not verified until the canonical run.

## Q5 (user_default, via the CoS, 2026-12-07): canonical pnl_snapshot upsert, LAST step
`scripts/p5_0_canonical_snapshot.sh <chain> cryptopnl_p41_base <gate block>`: after all canonical P5.0 gates pass (it refuses unless
`docs/evidence/p5_0_checks_<chain>.txt` ends with `P5.0 CHECKS PASS` and `ALLOW_CANONICAL_SNAPSHOT=user_default_q5` is set), it
records the before state (v2, v2_valued, rows, fifo_lot / lot_disposal table md5s, fifo_run engine md5, pnl_snapshot row counts and
md5), runs `cryptopnl report` twice on the canonical DB (idempotent upsert, both variants; writes only pnl_snapshot, the reads are
in a READ ONLY transaction), records the counts after each run, re-checks the hashes (must be identical to before), checks
report_md5 equal across runs (= EXP_REPORT_MD5 if set), and requires the second upsert to be inserted 0 / updated 0 / deleted 0.
Evidence: `docs/evidence/p5_0_canonical_snapshot_<chain>.txt`. **Not run on the canonical DB** (waits for the CoS unlock ping).
Dry run on the MBP scratch copy `cryptopnl_p4_5_0_mbp` (non-canonical): PASS; hashes unchanged; pnl_snapshot 192 rows before and
after; both upserts 0/0/0 (the rehearsal had already written them); reqlog header-only.

## Evidence so far (MBP, local PG, not canonical)
- Full unit suite on MBP scratch DB `cryptopnl_unit_p50` (created and dropped): **Ran 345 tests, OK (skipped=11)**
  (`docs/evidence/p5_0_unit_suite_mbp.log`).
- Rehearsal of report x2 + `p5_0_check.py` on a scratch copy of the MBP's local P4.1 DB (1639 rows; NOT the canonical ledger, numbers
  not cited): CHECKS PASS, report_md5 equal across runs, second upsert 0/0/0, STATS {} (no network), reqlog header-only. Copy dropped.

## Not run yet (blocked on abra)
- Canonical `p5_0_test.sh` (all gates above, EXP_REPORT_MD5).
- `p4_2_seed_rank_check.py 8453` re-run on `cryptopnl_p41_base`.
- Read-only role check on :5442 (`\du`, role grants); no role is created in P5.0.

## Free TCP ports on omarchywin (ss -ltn, 2026-12-07 1:39 PM PT, read-only)
Free: 5441, 5443, 8443, 8795, 8796, 8800, 8880. In use nearby: 5439, 5440 (Envio), 5442 (ledger PG), 5444, 8085-8087, 8091, 8790-8794,
8797-8799, 9901, 9911, 9912. No stopped container claims them.
