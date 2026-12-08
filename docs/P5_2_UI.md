# P5.2 read-only report UI

The UI serves the canonical P5.1 report for `user_default`. It can read a saved report file or recompute a report from PostgreSQL when launched. It is on demand only; there is no daemon or launchd job.

## Launch

File mode uses no database and no abra:

```sh
scripts/p5_2_ui.sh --report-json docs/evidence/p5_1_report_8453.json
```

For DB mode, the read-only role is `cryptopnl_ledger_ro` (SELECT-only), and the launcher uses it by default. Set `CRYPTOPNL_LEDGER_PG_RO_USER` only to override that role name. The password secret is `CRYPTOPNL_LEDGER_PG_RO_PASSWORD` in the `cryptoPnL` abra project. Optional connection overrides are `CRYPTOPNL_UI_PG_HOST`, `CRYPTOPNL_UI_PG_PORT`, and `CRYPTOPNL_UI_PG_DB`. The launcher checks that abra is unlocked and that the key exists; it never unlocks abra.

```sh
scripts/p5_2_ui.sh
scripts/p5_2_ui.sh --host <this machine's tailscale IPv4>
```

The launcher uses `100.72.80.69:5442` and database `cryptopnl_p41_base` by default for DB mode. File mode and DB mode both default to port `8452` on loopback. The server prints its local URL when it starts; stop it with Ctrl-C.

## What it shows

Overview totals and excluded open basis by reason; asset rows from `assets_from_report` (the same values as `assets.csv`); lots and disposals; p3 mark sources and report checks; and the report JSON. Numbers are taken from the report, including the exact decimal strings and status rulings.

## Read-only guarantees

- `report.compute` runs in a PostgreSQL `READ ONLY` transaction. Its returned snapshot rows are discarded.
- The DB role must be SELECT-only, and the launcher sets `default_transaction_read_only=on` in the connection options.
- HTTP serves `GET` and `HEAD`; it does not expose write routes or issue database writes.
- The UI never queries `pnl_snapshot` and never displays snapshot values.
- The server binds only to `127.0.0.1` or an explicitly supplied Tailscale IPv4 address in `100.64.0.0/10`.
- It runs on demand only; there is no daemon or launchd service.

## Verified so far

File mode was run on the MBP from `docs/evidence/p5_1_report_8453.json`. DB mode was exercised on an MBP-local scratch copy (NONCANONICAL MBP data, not `cryptopnl_p41_base`) with a SELECT-only local role and `default_transaction_read_only=on`. DB mode against omarchywin `cryptopnl_p41_base` over Tailscale is NOT yet verified; Home Infra is still opening TCP 5442 from the MBP. The production connection and abra secret on the MBP have not been verified.

## Tests and unverified items

Run the UI tests with the existing unit database:

```sh
CRYPTOPNL_DSN=postgresql:///cryptopnl_unit_p52 ENVIO_API_TOKEN=x .venv/bin/python -W ignore -m unittest tests.test_p5_2_ui -v
```

The test covers the local file server and DB source using the P4 unit fixture. The production role name is `cryptopnl_ledger_ro` and the password secret name is `CRYPTOPNL_LEDGER_PG_RO_PASSWORD`; production access and secret availability have not been verified. The Tailscale route to `omarchywin:5442` has not been verified. The UI has not been run against the production ledger.
