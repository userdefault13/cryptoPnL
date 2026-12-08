# P5.0 results: core report + seed_rank_check verdicts (branch p5.0-report)

Plan: the architect's revised P5 plan (2026-11-22; D1 UI now, D2 yes, D3 no, D4 later, D5 no), approved by user_default on
2026-12-07. This branch is **P5.0 only**. Base: main `ac071fd` (PR #10).

**Status: canonical P5.0 run PASS** (omarchywin, 2026-12-07 2:48 PM PT, after user_default unlocked abra at 2:46 PM PT; code
`f25b10c`). **EXP_REPORT_MD5 = `ea6ce938b256a4667b0a1ede46c77948`** (report.json at gate block 52911467, generated_at excluded).
Q5 canonical pnl_snapshot upsert (LAST step) PASS at 2:50 PM PT. No RPC, no HyperSync.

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
   6.3653…. The canonical P5.0 run (2:48 PM PT) confirmed the split by kind: 'Gas with no trade' (fee) 6.36538058… = gas_expense_usdc,
   'Spends' 0.02164370…, sum = expenses_usdc 6.38702428… (`docs/evidence/p5_0_checks_8453.txt`).

## Q5 (user_default, via the CoS, 2026-12-07): canonical pnl_snapshot upsert, LAST step
`scripts/p5_0_canonical_snapshot.sh <chain> cryptopnl_p41_base <gate block>`: after all canonical P5.0 gates pass (it refuses unless
`docs/evidence/p5_0_checks_<chain>.txt` ends with `P5.0 CHECKS PASS` and `ALLOW_CANONICAL_SNAPSHOT=user_default_q5` is set), it
records the before state (v2, v2_valued, rows, fifo_lot / lot_disposal table md5s, fifo_run engine md5, pnl_snapshot row counts and
md5), runs `cryptopnl report` twice on the canonical DB (idempotent upsert, both variants; writes only pnl_snapshot, the reads are
in a READ ONLY transaction), records the counts after each run, re-checks the hashes (must be identical to before), checks
report_md5 equal across runs (= EXP_REPORT_MD5 if set), and requires the second upsert to be inserted 0 / updated 0 / deleted 0.
Evidence: `docs/evidence/p5_0_canonical_snapshot_<chain>.txt`. **Run on the canonical DB `cryptopnl_p41_base` on 2026-12-07, 2:50 PM PT:
P5.0 CANONICAL SNAPSHOT PASS** (see 'Canonical run' below).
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

## Canonical run (omarchywin :5442, 2026-12-07 2:48–2:50 PM PT)
Command: `EXP_LEDGER_MD5_V2=eaead37d4a6b3e7e678f5b375cc8b6fd EXP_LEDGER_ROWS=1647 EXP_LEDGER_MD5_V2_VALUED=9fb7f563a36e861f1246873abd5e4d7e
EXP_ENGINE_MD5=a029e30979832d6024ee06824f2af5b9 scripts/with_ledger_pg.sh scripts/p5_0_test.sh 8453 cryptopnl_p41_base cryptopnl_p4_5_0_run`
Full log: `docs/evidence/p5_0_canon_run.log`. Result: **P5.0 PASS chain 8453 report_md5 ea6ce938b256a4667b0a1ede46c77948 (18 s)**.

| Gate | Result | Evidence |
|---|---|---|
| v2 (structural), 1647 rows | `eaead37d4a6b3e7e678f5b375cc8b6fd` OK | p5_0_canon_run.log |
| v2_valued | `9fb7f563a36e861f1246873abd5e4d7e` OK | p5_0_canon_run.log |
| engine (rebuild = incremental on the copy) | `a029e30979832d6024ee06824f2af5b9` == EXP_ENGINE_MD5 | p5_0_canon_run.log |
| P4 reconciliation residual | `total_residual=0` (exactly 0), acceptance PASS | p5_0_canon_run.log |
| P4 snapshot x2 | byte-identical `073c7309092403d31f6887d2bd2d3e2f` | p5_0_canon_run.log |
| EXP_REPORT_MD5 | `ea6ce938b256a4667b0a1ede46c77948`, recomputed == stored, run 1 == run 2 | docs/evidence/p5_0_checks_8453.txt, p5_0_report_8453.json |
| per-asset sums == totals | all and excl_low OK (max diff 3.6E-47) | p5_0_checks_8453.txt |
| realized == lot_disposal sum | all (394 disposals) and excl_low (380) OK (diff <= 3.4E-47) | p5_0_checks_8453.txt |
| no 0 price | report.json 0 fields; DB price columns 0 rows | p5_0_checks_8453.txt |
| read-only transaction | on / on | p5_0_checks_8453.txt |
| header-only reqlog | 1 header line, 0 request lines | docs/evidence/p5_0_reqlog.txt |
| idempotent re-run | same report_md5; pnl_snapshot 190 rows identical (md5 `bf06e7311e6590b8cba3ca560f170885`); second upsert 0/0/0 | p5_0_snapshot_rows_8453.txt, p5_0_report_run2_8453.txt |
| report residual (report policy) | 0 | p5_0_report_8453.json checks.report_residual |
| expense kinds | Gas with no trade (fee) 6.36538058… == gas_expense_usdc; Spends 0.02164370…; sum = expenses_usdc 6.38702428…; no other kinds | p5_0_checks_8453.txt |

Report at block 52911467: trading PnL all -118.65456707…, excl_low -122.36578917…; income 3375.89908670…; net incl. income and
expenses all 3250.85749534…, excl_low 3247.14627323…; 318 NFTs held, no market price (forge_items 189, installations 47, parcels 31,
gotchis_and_portals 23, other_nfts 10, tiles 9, wearables 9); 78 exits (16 pending).

**Seed-rank check on `cryptopnl_p41_base`** (read-only): main `ac071fd` script -> `verdict=CHANGE`, exit 0 (main has no non-zero
exit). P5.0 script -> `verdict=change, no ledger impact`, exit 0. Both: `choice_changed=1`, `ledger_rows_on_a_changed_choice=0`,
`fallthrough_points=1`, `seed_misses=1`, `stored_points=692`. Evidence: `docs/evidence/p5_0_seed_rank_check_8453.json`.

**Roles on :5442** (read-only, `\du` and grants via the container's local socket): one role, `cryptopnl` (Superuser, Create role,
Create DB, Replication, Bypass RLS). No SELECT-only / read-only role exists. Table grants in `cryptopnl_p41_base` are all to
`cryptopnl`; database ACLs are default. Nothing was created.

**Q5 canonical pnl_snapshot upsert, LAST step** (`docs/evidence/p5_0_canonical_snapshot_8453.txt`):
- First attempt (2:49 PM PT) stopped at its pre-check: it compared the stored `fifo_run.lots_md5` on `cryptopnl_p41_base`
  (`7a6a6b3e…`, from before the 2026-11-13 reprice of entry 40626; the base was not rebuilt after it) with EXP_ENGINE_MD5. Nothing was
  written. Fix `f25b10c`: the engine gate is the report's in-memory replay; the stored hashes are still compared before/after.
- Second attempt, 2:50 PM PT: **P5.0 CANONICAL SNAPSHOT PASS**. Before: pnl_snapshot 0 rows. Run 1: inserted 190 -> 190 rows
  (all, excl_low; md5 `0fef83522f21882414c2c7eadc88bc86`). Run 2: inserted 0 / updated 0 / deleted 0; 190 rows, same md5.
- Before == after: v2 `eaead37d…`, v2_valued `9fb7f563…`, fifo_lot `be396f7a…`, lot_disposal `da188e20…`, stored fifo_run
  `7a6a6b3e…`. Report engine md5 (in-memory) `a029e309…` == EXP_ENGINE_MD5. report_md5 `ea6ce938…` both runs. Reqlog header-only.

Scratch: `cryptopnl_p4_5_0_run` dropped by p5_0_test.sh; no `*5_0*` database remains on :5442. Worktree `~/dev/cryptoPnL-main-seed`
(detached at main `ac071fd`, for the seed-rank comparison) left on omarchywin.

## Architect review of PR #11 at 7f2bf72 (2026-12-07): changes
1. **Engine gate in `report.py`**: `report.run` compares the replay engine md5 with EXP_ENGINE_MD5 before the first write
   (report.json and pnl_snapshot). Default baseline for the gated chain and block (8453, 52911467): `a029e30979832d6024ee06824f2af5b9`;
   `--expect-engine-md5` overrides it, and both gate scripts pass their `EXP_ENGINE_MD5`. On mismatch: `EngineMismatch`, exit 1,
   "nothing written". Tests: `EngineGateAndState`, `ReportEngineGateDb`.
2. **`engine_state` in report.json**: `replay_engine_md5`, `stored_engine_md5` (last fifo_run.lots_md5), `stored_differs_from_replay`,
   `warning` (text when they differ; also printed to stderr). **Outside the hash**: `engine_state` is in `HASH_EXCLUDED` with
   generated_at and report_md5, because the stored fifo_run on p41_base is stale (pre-reprice) and a later rebuild of those tables
   would otherwise change EXP_REPORT_MD5 without any change in the report itself. Test: changing stored_engine_md5 leaves report_md5 equal.
3. **P4 `snapshot` guard**: `python -m cryptopnl.p4 snapshot` refuses (exit 1) when the stored fifo_run engine md5 differs from the
   replay of the ledger, or when pnl_snapshot already holds rows for the chain and as_of block. `--replace-existing-snapshot` is the
   explicit override (prints WARNING). Test: `P4SnapshotGuard`. Consequence: `scripts/p4_test.sh` step 6 runs `p4 snapshot` twice on
   its copy, and the second run now refuses because rows exist. The P4 gate script was not changed (out of this review's scope).
Nice to have: the two stale lines in this file are fixed; `EXP_REPORT_MD5` is required in `p5_0_test.sh` and `p5_0_canonical_snapshot.sh`.

Scratch confirmation (omarchywin :5442, copy `cryptopnl_p4_5_0_scratch` of p41_base, code 01b1990; `docs/evidence/p5_0_review_scratch_md5.txt`):
report with `--no-snapshot-upsert`: report_md5 `ea6ce938b256a4667b0a1ede46c77948` = EXP_REPORT_MD5; engine_state shows stored
`7a6a6b3e…` vs replay `a029e309…` with the warning. Wrong `--expect-engine-md5`: refused, nothing written. `p4 snapshot` on the copy:
refused on both reasons, 190 rows before and after. p41_base pnl_snapshot 190 rows (read-only count). Copy dropped by exact name.
Unit suite, MBP scratch DB: 355 tests OK (11 skipped).

## Architect ruling on PR #11 at 8712ac8 (option a, modified), 2026-12-07
1. `--replace-existing-snapshot` overrides only the "pnl_snapshot rows exist" refusal. A stale stored engine (stored fifo_run md5 !=
   replay) always refuses, with or without the flag. The flag is off by default; when used, stderr gets `WARNING: --replace-existing-snapshot used ...`.
2. `scripts/p4_test.sh` step 6 passes the flag on both `p4 snapshot` runs (guard stderr appended to `logs/p4_snapshot_guard_<chain>.err`).
   On the scratch copy the stored engine by step 6 is the step-3 rebuild, `a029e309…` (last fifo_run row), so the stale-engine refusal
   does not fire. The copy inherits the 190 P5 rows of p41_base, so both runs log the rows-exist WARNING and replace them.
Nice to have: `p5_0_canonical_snapshot.sh` now appends the report's stderr (the engine_state warning) to its log instead of /dev/null. Not run.

Scratch runs on omarchywin :5442 (copies of cryptopnl_p41_base, code 2827c09, ~3:18 PM PT):
- `p4_test.sh 8453 cryptopnl_p41_base cryptopnl_p4_5_0_p4t`: **P4 PASS chain 8453** (`docs/evidence/p5_0_scratch_p4_test.log`). v2
  `eaead37d…`, v2_valued `9fb7f563…` over 1647 rows; rebuild engine `a029e309…`; incremental == rebuild; residual 0; snapshot x2
  byte-identical `073c7309…`. Guard stderr: `docs/evidence/p5_0_scratch_p4_snapshot_guard_stderr.txt`. Without the flag, `p4 snapshot`
  on the copy refused: "pnl_snapshot holds 190 rows ..." (`docs/evidence/p5_0_scratch_p4_snapshot_noflag.txt`).
- `p5_0_test.sh 8453 cryptopnl_p41_base cryptopnl_p4_5_0_run` with EXP_REPORT_MD5 set: **P5.0 PASS**, all checks OK including
  EXP_REPORT_MD5 `ea6ce938b256a4667b0a1ede46c77948` (`docs/evidence/p5_0_scratch_p5_0_test.log`, `p5_0_scratch_rerun_checks_8453.txt`,
  `p5_0_scratch_rerun_report_8453.json`, `p5_0_scratch_rerun_reqlog.txt`). On this copy engine_state: stored = replay = `a029e309…`.
- Both scratch DBs dropped by exact name; no `*5_0*` database remains. cryptopnl_p41_base pnl_snapshot 190 rows (read-only count).

## p41_base P4 rebuild (approved by user_default 3:38 PM PT 2026-12-07), 3:41-3:45 PM PT
Evidence: `docs/evidence/p41_base_p4_rebuild_8453.txt`, reqlog `docs/evidence/p41_base_p4_rebuild_reqlog_8453.txt` (header only).
Helpers: `scripts/p41_rebuild/tablehashes.sh` (per-table rows + md5 + sequences, read-only), `scripts/p41_rebuild/idem2.py` (read-only
upsert prediction using upsert_snapshot's own IS DISTINCT FROM predicate, evaluated by PG via a VALUES CTE).
1. Dump: `~/backups/cryptopnl_p41_base_20261207_154158.dump` on omarchywin, 5,077,581 bytes, pg_restore -l readable (163 TOC lines, 26
   TABLE DATA), kept. Before: stored fifo_run `7a6a6b3e…`, fifo_lot `be396f7a…`, lot_disposal `da188e20…`, v2 `eaead37d…` / 1647 rows,
   v2_valued `9fb7f563…`, pnl_snapshot 190 rows `0fef8352…`.
2. Scratch copy `cryptopnl_p4_5_0_rb` (== p41_base, all tables): rebuild gave engine `a029e309…`, fifo_lot `be396f7a…`, lot_disposal
   `d680e028…`, as expected.
3. Canonical `cryptopnl_p41_base` rebuilt with `p4 rebuild` (write_state). Only fifo_run (new row 3), lot_disposal and the fifo_run
   sequence changed; the other 24 tables and all other sequences are identical before/after.
4. Canonical == scratch copy after rebuild, except fifo_run row 3 timestamps (started/finished differ by 16 s); all fifo_run contents
   (lots_md5, policy, state, last_key) match. Ledger v2/v2_valued unchanged; pnl_snapshot still 190 rows `0fef8352…`.
5. No snapshot upsert. `report --no-snapshot-upsert`: report_md5 `ea6ce938…` = EXP_REPORT_MD5, engine_state stored = replay =
   `a029e309…`, no warning. Read-only upsert prediction: inserted 0, updated 0, deleted 0. Scratch copy dropped by exact name.

## Architect ruling on PR #13 at 2ada881 (2026-12-07)

1. **pnl_snapshot keeps 0 in P5.1.** `snapshot_rows()` and the canonical pnl_snapshot rows are unchanged. In report.json (and assets.csv) the same
   NFT asset rows carry null for cost_basis, market_value and unrealized with status `excluded: NFT (D3)`, and the unmarked fungible rows carry null
   market_value and unrealized with status `unpriced: <p3_mark reason>`. So where report.json is null, pnl_snapshot is 0. A test checks that every
   such asset is an excluded NFT (D3) or an unpriced asset, and nothing else. On the MBP dev copy (as_of 52112861, not canonical) the produced
   snapshot rows are identical to origin/main's: per variant, 89 NFT rows (null vs 0 on all three fields) and 4 unmarked fungible rows (null vs 0 on
   market_value and unrealized). The dev copy stores no pnl_snapshot rows, so the 190 stored canonical rows were not compared. **The switch of
   pnl_snapshot to null comes later, as its own step.**
2. **Pending exits stay as they are** (cost blank, `unpriced: pending lot`; realized `exit: no cost basis by rule`). Each pending exit's lot_id cites
   its pending lot; tested. Dev copy: 26 of 26.
3. **Unmarked fungibles** (status `unpriced: swap_scan_gap`): report.json and assets.csv carry null market_value and unrealized. cost_basis is the
   remaining basis of the open resolved lots when they have a ledger basis, and null only when no open lot has a known basis. Pending lots stay
   counted, not summed. Dev copy (not canonical), all 4 keep a basis:

   | asset | symbol | cost_basis kept (USDC) | open resolved lots |
   |---|---|---|---|
   | 28 | KEK | 3.0108778640639814726688893774609350742603715046443 | 336 |
   | 39 | FUD | 3.0094284724010427287823491545582070151928651607029 | 332 |
   | 96 | FOMO | 3.012354027257942682753051565698224014168708714816 | 331 |
   | 97 | ALPHA | 3.2844593743166047068805887120113235146571117078266 | 333, 334, 335 |

   The totals (`open_basis_usdc`) still leave unmarked lots out, so the per-asset cost-basis sum check compares the counted rows with the totals and
   compares the unmarked-fungible basis separately with the lots' remaining basis (lots[] now carries `basis_remaining_usdc`).

## P5.1 canonical gate run (PR #13 at 8f4572a, omarchywin :5442, 2026-12-07 9:43 PM PT): FAILED at p5_1_check, no re-baseline

abra unlock-status: `unlock: abra-agent holds the key`. Scratch copy `cryptopnl_p4_5_1_canon` of `cryptopnl_p41_base`; secrets via `scripts/with_ledger_pg.sh` (abra by name).
Evidence: `docs/evidence/p5_1_*_8453.*` and `docs/evidence/p5_1_evidence_summary_8453.txt`.

| item | canonical value |
|---|---|
| engine md5 | a029e30979832d6024ee06824f2af5b9 (stored = replay = P4 rebuild) |
| ledger v2 / rows / v2_valued | eaead37d4a6b3e7e678f5b375cc8b6fd / 1647 / 9fb7f563a36e861f1246873abd5e4d7e |
| P4 residual | 0 |
| report_md5 | old EXP_REPORT_MD5 ea6ce938b256a4667b0a1ede46c77948; new 25b3bd2dc46ee4104d1cead39b65649f (run 1 = run 2) |
| split residuals | counted vs open_basis 0E-48; unmarked vs unmarked_open_basis_usdc 0E+0; unmarked vs lots[] basis_remaining 0E+0 (both variants, json and csv) |
| trade-price rows | 203 = 42 lots + 161 disposals (43 ledger entries); dev copy had 184 |
| NFT exclusions | 88 NFT asset rows per variant, all null + `excluded: NFT (D3)` |
| unmarked assets | unmarked_count 0, unmarked_open_basis_usdc 0 in both variants; dev copy had 4 |
| pending exits | 16 of 78 exits, all citing a pending lot; dev copy had 26 |
| seed_rank | `change, no ledger impact`, exit 0 |
| pnl_snapshot p41_base | before 190 rows 0fef83522f21882414c2c7eadc88bc86, after the same |
| p5_0_check | PASS (46 OK, 0 FAIL), split residuals included |

**p5_1_check FAILED** (p5_1_test.sh exit 1):
1. report_md5 25b3bd2d… != old EXP_REPORT_MD5 ea6ce938… (the expected re-baseline; **EXP_REPORT_MD5 is NOT updated**, pending the architect).
2. assets.csv: 8 blank-rule violations. In [excl_low], assets 28 KEK, 39 FUD, 96 FOMO and 97 ALPHA have blank `excl_low_mark_price` and
   `excl_low_mark_source` with no status. On canonical their p3_mark is LOW confidence (`dex_reserves_thin`): priced in [all], excluded from [excl_low].
   Their excl_low cost_basis, market_value and unrealized are "0" with no status. On the MBP dev copy these four were `unpriced: swap_scan_gap`.
   **Decision for the architect**: how a low-confidence mark excluded from [excl_low] should be shown (status wording, and whether the "0" values become null).

## P5.1 architect ruling on PR #13 at 2cd2daf (2026-12-07): built on MBP scratch only

1. **[excl_low] low-confidence rows.** A fungible row whose mark was dropped for low confidence (p3_mark priced, `confidence_label` low; [all] shows
   the mark, [excl_low] does not) carries null `market_value`, `unrealized` and `mark_price`, status
   `excluded: low_confidence (<source of the p3_mark row>)`; `mark_source` stays filled and cites the p3_mark row (`p3_mark:<source>@<as_of>`).
   The variant's value status (`excl_low_value_status`) covers the blank `excl_low_mark_price` cell in the blank-rule check, and report.md shows the
   status in the Mark, Market value and Unrealized cells. [all] is unchanged.
2. **cost_basis** on those rows is the real ledger basis (remaining basis of the open resolved lots), as for unmarked fungibles.
3. **excluded_open_basis_usdc** replaces `unmarked_open_basis_usdc` / `unmarked_count` / `unmarked_assets`:
   `totals[v].excluded_open_basis_usdc = {"unmarked": {basis_usdc, count, assets[{asset_id, symbol}]}, "low_confidence": {...}}`.
   One line per variant and reason in the md totals and in the assets.csv footer (fixed order unmarked, low_confidence). The split sum check in
   p5_0_check and p5_1_check uses the same breakdown; counted rows leave out every excluded row.
   Simulated on the committed canonical report.json (`docs/evidence/p5_1_report_8453.json`, re-rendered with the new code): [excl_low] unmarked 0,
   low_confidence 4 (28 KEK, 39 FUD, 96 FOMO, 97 ALPHA); [all] 0 / 0; assets.csv blank-rule violations 0; split residuals within SUM_TOL.
4. **p4_test** writes its outputs to `$P4_EVIDENCE_DIR` (a temp or scratch directory; unset = a fresh temp directory), never docs/evidence, and
   refuses a P4_EVIDENCE_DIR under docs/evidence. p5_1_test.sh creates or reuses that directory, passes it on, and fails (recorded) if
   `git status --porcelain docs/evidence` is not empty after p4_test. p5_0_test.sh reads the p4_test outputs from the same directory.
   The scratch copy's pnl_snapshot after p4_test step 6 (on the canonical copy 190|d6831484d717297034323e300833bc08 vs p41_base
   190|0fef83522f21882414c2c7eadc88bc86) is **never checked against anything**: the evidence summary's before/after comparison only shows that
   the `--no-snapshot-upsert` report runs did not change the copy.
5. **p5_1_test.sh** records failed checks and keeps going: p5_0_check, seed_rank and the evidence summary run even after an earlier failure; the
   script exits 1 at the end if anything failed, listing the failures.
6. EXP_REPORT_MD5 is unchanged; the new value comes from the canonical re-run.

## P5.1 canonical re-run at 12745ac (omarchywin :5442, 2026-12-07 9:53 PM PT): FAILED, no re-baseline

Step 0: `abra unlock-status` = `unlock: abra-agent holds the key` (unlocked). Scratch copy `cryptopnl_p4_5_1_rerun` of `cryptopnl_p41_base`, run via
`scripts/with_ledger_pg.sh` (abra by name); p4_test outputs in `/tmp/p51_p4e.JblhfZ` (P4_EVIDENCE_DIR). p41_base was only read.

| # | item | value |
|---|---|---|
| 1 | engine / ledger v2 / rows / v2_valued / P4 residual | a029e30979832d6024ee06824f2af5b9 (stored = replay = rebuild) / eaead37d4a6b3e7e678f5b375cc8b6fd / 1647 / 9fb7f563a36e861f1246873abd5e4d7e / 0 |
| 2 | report_md5 | old EXP ea6ce938…; new f14fb636d260bc849959a28a99badda5, run 1 = run 2 (stable) |
| 3 | split residuals by reason | all within SUM_TOL (largest 1E-48); [excl_low] unmarked 0, low_confidence 4; [all] 0 / 0 |
| 4 | counts | trade-price rows 203 = 42 lots + 161 disposals (43 ledger entries); NFT exclusions 88 per variant; excl_low low_confidence 4: 28 KEK 3.013870…, 39 FUD 3.011348…, 96 FOMO 3.016337…, 97 ALPHA 3.288530… (sum 12.330085…), all null MV/unrealized/mark_price, status `excluded: low_confidence (dex_reserves_thin)`, mark_source `p3_mark:dex_reserves_thin@52911467`; pending exits 16 of 78 |
| 5 | seed_rank | `change, no ledger impact`, exit 0 |
| 6 | p41_base pnl_snapshot | before 190 rows 0fef83522f21882414c2c7eadc88bc86, after the same |
| 7 | checks | p5_0_check FAIL: `per-asset sums == totals [excl_low]`, open_basis_usdc off by 12.330085… (the low_confidence basis). p5_1_check FAIL: report_md5 (expected), plus assets.csv 98d03c4b… vs expected 938e3201… and report.md 2cfec3c7… vs expected d6ee235b… (rows.csv unchanged 756796af…). Blank-rule violations 0. |

Failures:
1. **p5_0_check** `per-asset sums == totals [excl_low]`: that check still leaves out only rows whose status starts with `unpriced:` (unmarked),
   not the new `excluded: low_confidence (…)` rows. The split residuals by reason pass. Code gap from the ruling at 2cd2daf, item 3.
2. **Dirty docs/evidence check**: fired on ` M docs/evidence/p5_1_reqlog.txt`, which p5_1_test.sh itself writes (header line, DST name and time)
   before it calls p4_test. p4_test wrote nothing into docs/evidence (its outputs are in P4_EVIDENCE_DIR; no p4_* evidence file changed).
3. **assets.csv and report.md md5** changed with the new rendering (expected from the ruling, but not named as expected in the brief). rows.csv did not change.
4. Continue-after-failure worked: after the dirty check, p4 rc and p5_1_check failures, steps 3b (p5_0_check, seed_rank) and 3c (evidence summary) ran,
   and the script exited 1 at the end listing 3 failed checks.

EXP_REPORT_MD5 is **not** updated (not everything else passed).

## P5.1 canonical re-run at bcaebda (omarchywin :5442, 2026-12-07 9:56 PM PT): PASS apart from the three expected md5 mismatches

Fixes since a41d6b1: p5_0_check per-asset sums now use counted rows only (excluded unmarked and low_confidence rows left out, via
`report_csv_checks.per_asset_sum_diffs`); p5_1_test.sh's dirty-docs/evidence check compares a snapshot (git status + content md5s) taken just
before p4_test with one after it.
Step 0: `abra unlock-status` = `unlock: abra-agent holds the key` (unlocked). Scratch copy `cryptopnl_p4_5_1_rerun2` of `cryptopnl_p41_base`
(read only), via `scripts/with_ledger_pg.sh`. Full log: `docs/evidence/p5_1_canon_rerun2_8453.log`.

| # | item | value |
|---|---|---|
| 1 | engine / ledger v2 / rows / v2_valued / P4 residual | a029e30979832d6024ee06824f2af5b9 (stored = replay = rebuild) / eaead37d4a6b3e7e678f5b375cc8b6fd / 1647 / 9fb7f563a36e861f1246873abd5e4d7e / 0 |
| 2 | report_md5 | old EXP ea6ce938…; new f14fb636d260bc849959a28a99badda5, run 1 = run 2 |
| 3 | split residuals by reason | all within SUM_TOL (largest 1E-48); [excl_low] unmarked 0, low_confidence 4; [all] 0 / 0 |
| 4 | counts | trade-price rows 203 = 42 lots + 161 disposals; NFT exclusions 88 per variant; excl_low low_confidence 4 (28 KEK, 39 FUD, 96 FOMO, 97 ALPHA; basis 12.330085…); pending exits 16 of 78 |
| 5 | seed_rank | `change, no ledger impact`, exit 0 |
| 6 | p41_base pnl_snapshot | before and after 190 rows 0fef83522f21882414c2c7eadc88bc86 |
| 7 | checks | `p5_0_check: P5.0 CHECKS PASS (64 OK, 0 FAIL)`; p5_1_check FAIL only on the three expected md5s (64 OK, 3 FAIL) |
| 8 | dirty docs/evidence check | `docs/evidence unchanged by p4_test (snapshot before == after)`; no p4_* evidence file changed |

File md5s, stable over the 2 runs: assets.csv 98d03c4ba22637763cac22a009a50379, report.md 2cfec3c74d6479c0918f459ff51b5ab4,
rows.csv 756796af6045723612e56c407298f898 (unchanged).

### New P5.1 expected md5s (proposed baseline)

| expected value | old | new |
|---|---|---|
| EXP_REPORT_MD5 | ea6ce938b256a4667b0a1ede46c77948 | f14fb636d260bc849959a28a99badda5 |
| EXP_ASSETS_CSV_MD5 | 938e3201c4a146a08e7f557489d5619b | 98d03c4ba22637763cac22a009a50379 |
| EXP_REPORT_MD_MD5 | d6ee235b431b19ea8d7813a992725124 | 2cfec3c74d6479c0918f459ff51b5ab4 |
| EXP_ROWS_CSV_MD5 | 756796af6045723612e56c407298f898 | unchanged |

Reason: the ruling on PR #13 at 2cd2daf changed the rendering. In [excl_low] the 4 low-confidence fungibles (28 KEK, 39 FUD, 96 FOMO, 97 ALPHA)
now carry null market_value, unrealized and mark_price with status `excluded: low_confidence (dex_reserves_thin)` and a filled mark_source, and
the totals carry the `excluded_open_basis_usdc` breakdown by reason (unmarked, low_confidence) with one line per reason in the md totals and the
csv footer. rows.csv is not affected.

**These values become the baseline only when user_default approves the merge of PR #13.**

p5_1_check re-run on the same two runs with the new values: **P5.1 CHECKS PASS** (67 OK, exit 0),
`docs/evidence/p5_1_checks_new_exp_8453.txt`.
