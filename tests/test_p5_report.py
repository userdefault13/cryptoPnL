"""P5.0 report (cryptopnl/report.py). Pure tests on a SYNTHETIC hand-built engine state, and a unit-DB test on the SYNTHETIC P4 fixture
chain of tests/test_p4_db.py (report twice: same md5, same pnl_snapshot rows; reads in a read-only transaction). No network.
Run: CRYPTOPNL_DSN=postgresql:///cryptopnl_unit_p5 ENVIO_API_TOKEN=x .venv/bin/python -m unittest -v tests.test_p5_report"""
import io, json, os, tempfile, unittest
from contextlib import redirect_stdout, redirect_stderr
from decimal import Decimal as D
os.environ.setdefault("ENVIO_API_TOKEN", "test")
from cryptopnl import fifo, p4, report as R
from cryptopnl.config import GV

NAME = "jul" + "ius"   # the personal name that must never appear (kept split so this file does not match itself)
TOKEN, NFT = "1", "2"
ASSETS = {TOKEN: ("erc20", "0x" + "a1" * 20, None, "TKN"), NFT: ("erc721", GV[8453]["aavegotchi"], 7, "GOTCHI")}

def state(display_mv="900", nft=True):
    """SYNTHETIC: 2 TKN bought at 10 each; 1 sold for 15 (realized +5); 1 moved out (exit, display value display_mv); one gotchi held."""
    L = lambda i, a, q, basis, nft=False: fifo.Lot(id=i, group="chain:1", asset=a, wallet="1", location="wallet", open_entry=i, open_block=1,
                                                  order=(1, 0, "0x01", i, i), qty_open=D(q), qty=D(q), basis=D(basis), source="fixture",
                                                  label="high", status="resolved", kind="buy", nft=nft)
    st = fifo.State(); t = L(1, TOKEN, 3, 30); st.lots.append(t)
    if nft: st.lots.append(L(2, NFT, 1, 50, nft=True))
    t.qty = D(1); t.basis_out = D(20)
    st.disposals.append(fifo.Disposal(id=1, lot=1, entry=11, block=2, qty=D(1), kind="sale", proceeds=D(15), proceeds_source="fixture",
                                      proceeds_label="high", cost=D(10)))
    st.disposals.append(fifo.Disposal(id=2, lot=1, entry=12, block=3, qty=D(1), kind="exit", proceeds=None, proceeds_source=None,
                                      proceeds_label=None, cost=D(10), display_mv=D(display_mv)))
    return st

def rows():
    E = lambda i, b: fifo.Entry(id=i, block=b, tx="0x" + f"{i:064x}", log_index=0, asset=TOKEN, qty=D(-1), category="swap")
    return [E(11, 2), E(12, 3)]

def build(st):
    pol = fifo.Policy(nft_mark=R.ExcludeNft(), mark=lambda a, b, lot=None: fifo.Mark(D(12), "p3_mark:fixture@5", "high"))
    rep = fifo.report(st, pol, 5); g = fifo.gas(st)
    chk = {"acceptance": "PASS", "identity_pass": True, "total": {"residual": D(0)}, "failures": [], "tolerance_usdc": D("0.01")}
    return R.build(8453, 5, st, pol, rows(), ASSETS, rep, g, fifo.identity(st), chk, {"wallet_group": "chain:1", "as_of_block_time_utc": None})

class ReportPure(unittest.TestCase):
    def test_headline_lines_and_totals(self):
        d = build(state())
        self.assertEqual(d["headline"]["all"], {"trading_realized_usdc": "5", "trading_unrealized_usdc": "2", "trading_total_usdc": "7"})
        self.assertEqual(d["lines"]["net_incl_income_and_expenses_usdc"]["all"], "7")   # no income, no expense in the fixture
        self.assertEqual(d["totals"]["all"]["market_value_usdc"], "12")   # the token only; the gotchi is excluded (D3)
        for v in R.VARIANTS: self.assertTrue(d["checks"][f"per_asset_sums_equal_totals_{v}"]["ok"])
    def test_display_mv_in_no_total(self):
        a, b = build(state("900")), build(state("1"))
        for k in ("headline", "totals", "lines", "assets"): self.assertEqual(a[k], b[k], k)
        self.assertEqual((a["moved_out_not_sold"]["exit_display_mv_usdc"], b["moved_out_not_sold"]["exit_display_mv_usdc"]), ("900", "1"))
        self.assertNotIn("900", json.dumps({k: a[k] for k in ("headline", "totals", "lines")}))
        m = a["moved_out_not_sold"]
        self.assertEqual((m["title"], m["note"], m["count"], m["rows"][0]["basescan"]), (R.EXITS_TITLE, R.EXITS_NOTE, 1, "https://basescan.org/tx/0x" + f"{12:064x}"))
    def test_all_nfts_excluded_and_counted(self):
        d = build(state())
        self.assertEqual(d["nfts"]["line"], "1 NFTs held have no market price at block 5 and are left out of unrealized PnL (not valued at 0 or at cost).")
        self.assertEqual(d["nfts"]["by_category"]["gotchis_and_portals"], {"label": "Gotchis and portals", "held": "1", "lots": 1, "pending_basis_lots": 0})
        self.assertEqual(set(d["nfts"]["by_category"]), set(R.NFT_CATEGORIES))
        self.assertEqual(d["totals"]["all"]["unmarked_nft_lots"], 1)
    def test_unpriced_nft_line_printed_at_zero(self):
        d = build(state(nft=False))
        self.assertTrue(d["nfts"]["line"].startswith("0 NFTs held have no market price at block 5"))
        self.assertTrue(all(c["held"] == "0" for c in d["nfts"]["by_category"].values()))
        self.assertIn("  Gotchis and portals: 0", "\n".join(R.human_lines(d)))
    def test_policy_override_recorded_and_p4_policy_unchanged(self):
        d = build(state())
        self.assertEqual(d["policy_overrides"], {"nft_mark": R.ExcludeNft.name})
        self.assertEqual(json.load(open(os.path.join(os.path.dirname(R.__file__), "p4_policy.json")))["nft_mark"], "p3_price_else_exclude")
    def test_report_residual_printed_and_within_tol(self):   # architect 2026-12-07
        r = build(state())["checks"]["report_residual"]
        self.assertEqual(D(r["tolerance"]), D("1e-30")); self.assertTrue(r["ok"], r); self.assertLessEqual(abs(D(r["total_residual"])), D("1e-30"))
        chk = {"acceptance": "PASS", "identity_pass": True, "total": {"residual": D("-1e-20")}, "failures": [], "tolerance_usdc": D("0.01")}
        st = state(); pol = fifo.Policy(nft_mark=R.ExcludeNft(), mark=lambda a, b, lot=None: fifo.Mark(D(12), "p3_mark:fixture@5", "high"))
        d = R.build(8453, 5, st, pol, rows(), ASSETS, fifo.report(st, pol, 5), fifo.gas(st), fifo.identity(st), chk, {})
        self.assertEqual((D(d["checks"]["report_residual"]["total_residual"]), d["checks"]["report_residual"]["ok"]), (D("-1e-20"), False))
    def test_expense_kinds_sum_to_expenses_and_fee_kind_is_gas_expense(self):   # architect 2026-12-07: 'Gas with no trade' (fee), 'Spends'
        st = state()
        st.disposals.append(fifo.Disposal(id=3, lot=1, entry=11, block=2, qty=D(0), kind="fee", proceeds=D(1), proceeds_source="fixture",
                                          proceeds_label="high", cost=D(1), expense=D("0.75")))
        st.disposals.append(fifo.Disposal(id=4, lot=1, entry=11, block=2, qty=D(0), kind="spend", proceeds=D(2), proceeds_source="fixture",
                                          proceeds_label="high", cost=D(2), expense=D("0.25")))
        d = build(st); L = d["lines"]; k = d["checks"]["expenses_by_kind"]
        self.assertEqual(L["expenses_by_kind_usdc"], {"fee": "0.75", "spend": "0.25"})
        self.assertEqual(L["expenses_by_kind_labels"], {"Gas with no trade": "0.75", "Spends": "0.25"})
        self.assertEqual(L["expenses_usdc"], "1")
        self.assertTrue(k["kinds_sum_equals_expenses"], k); self.assertTrue(k["fee_kind_equals_gas_expense"], k); self.assertEqual(k["other_kinds"], [])
        self.assertEqual(k["fee_kind_usdc"], L["tradeless_gas_expense_usdc"])
        txt = "\n".join(R.human_lines(d))
        self.assertIn("Gas with no trade: 0.75 USDC", txt); self.assertIn("Spends: 0.25 USDC", txt); self.assertIn("All expenses: 1 USDC", txt)
        self.assertNotIn("Tradeless-gas", txt)
        self.assertIn(d["nfts"]["line"], R.human_lines({**d, "chain_id": 1, "as_of_block": 5}))
    def test_footer_owner_and_no_personal_name(self):
        d = build(state()); txt = json.dumps(d) + "\n".join(R.human_lines(d))
        self.assertEqual(d["disclaimer"], R.DISCLAIMER); self.assertTrue(R.DISCLAIMER.startswith("Not financial or tax advice."))
        self.assertEqual(d["owner"], "user_default"); self.assertIn(R.DISCLAIMER, R.human_lines(d))
        self.assertNotIn(NAME, txt.lower())
        self.assertNotIn(NAME, open(R.__file__).read().lower())
    def test_canonical_md5_excludes_generated_at(self):
        d = build(state()); m = R.report_md5(d)
        self.assertEqual(R.report_md5({**d, "generated_at": "2000-01-01T00:00:00Z", "report_md5": "x"}), m)
        self.assertNotEqual(R.report_md5({**d, "as_of_block": 6}), m)
        R.assert_no_floats(d)
        with self.assertRaises(TypeError): R.assert_no_floats({"x": 1.5})
    def test_zero_price_detected(self):
        self.assertEqual(R.zero_prices({"a": {"mark_price": "0"}, "b": [{"price_usdc": "0.00"}], "c": {"mark_price": None, "price": "1"}}),
                         ["report.a.mark_price", "report.b[0].price_usdc"])
        self.assertEqual(build(state())["checks"]["zero_price_fields"], [])
    def test_sum_check_flags_a_mismatch(self):
        r = {"realized_usdc": "5", "unrealized_usdc": "0", "market_value_usdc": "0", "open_basis_usdc": "0",
             "by_asset": {"1": {"realized": "4", "unrealized": "0", "market_value": "0", "cost_basis": "0"}}}
        self.assertFalse(R.sum_check(r)["ok"])

try:
    from tests import test_p4_db as T
except Exception:   # no unit DB configured
    T = None

if T is not None:
    class ReportDb(T.P4Db):
        """The P4 fixture chain (SYNTHETIC): report twice -> same md5 and the same pnl_snapshot rows; the second upsert changes nothing."""
        def test_rebuild_roundtrip_incremental_snapshot_reconcile(self): pass   # covered by P4Db
        def test_report_idempotent_and_read_only(self):
            self.setup_engine()
            with tempfile.TemporaryDirectory() as td:
                d1, s1 = R.run(self.c, T.C, 6, td); j1 = json.load(open(os.path.join(td, "report.json")))
                d2, s2 = R.run(self.c, T.C, 6, td); j2 = json.load(open(os.path.join(td, "report.json")))
            self.assertEqual((s1["report_md5"], s1["pnl_snapshot_md5"], s1["pnl_snapshot_rows"]), (s2["report_md5"], s2["pnl_snapshot_md5"], s2["pnl_snapshot_rows"]))
            self.assertEqual(R.report_md5(j1), j1["report_md5"]); self.assertEqual(R.report_md5(j2), s1["report_md5"])
            n = s1["pnl_snapshot_rows_produced"]; self.assertGreater(n, 0); self.assertEqual(s1["pnl_snapshot_rows"], n)
            self.assertEqual(s1["upsert"], {"inserted": n, "updated": 0, "unchanged": 0, "deleted": 0})
            self.assertEqual(s2["upsert"], {"inserted": 0, "updated": 0, "unchanged": n, "deleted": 0})
            self.assertEqual(s1["read_only"], {"transaction_read_only_at_start": "on", "transaction_read_only_at_end": "on"})
            self.assertEqual(j1["nfts"]["held"], "0"); self.assertTrue(j1["nfts"]["line"].startswith("0 NFTs held"))
            self.assertEqual(j1["reconciliation"]["acceptance"], "PASS"); self.assertEqual(j1["checks"]["zero_price_fields"], [])
            self.assertEqual({v for _, _, _, v, *_ in R.snapshot_rows("g", 6, {v: {"by_asset": {"1": dict.fromkeys(("qty", "cost_basis", "mark_price",
                "mark_source", "market_value", "realized", "unrealized", "pending_lots", "pending_disposals"))}} for v in R.VARIANTS})}, set(R.VARIANTS))
            import runpy, sys   # the CLI in-process (the SYNTHETIC chain's token decimals live in p4.TOKENS of this process)
            argv, sys.argv = sys.argv, ["cryptopnl", "report", "--chain", str(T.C), "--as-of", "6"]
            try:
                with redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as ex: runpy.run_module("cryptopnl", run_name="__main__")
            finally: sys.argv = argv
            txt = out.getvalue(); self.assertEqual(ex.exception.code, 0, txt); last = json.loads(txt.strip().splitlines()[-1])
            self.assertEqual((last["report_md5"], last["upsert"]["inserted"], last["upsert"]["updated"]), (s1["report_md5"], 0, 0))
            self.assertIn(R.DISCLAIMER, txt); self.assertIn("0 NFTs held have no market price at block 6", txt)
        def test_reads_happen_in_a_read_only_transaction(self):
            import psycopg
            self.setup_engine(); orig = R.p4.load_rows
            def writing_load_rows(conn, *a, **k):   # a write attempted inside the report's read transaction must fail
                conn.execute("INSERT INTO pnl_snapshot(wallet_group, asset_id, as_of_block) VALUES ('x', %s, 1)", (self.ids["GHST"],))
                return orig(conn, *a, **k)
            R.p4.load_rows = writing_load_rows
            try:
                with self.assertRaises(psycopg.errors.ReadOnlySqlTransaction): R.compute(self.c, T.C, 6)
            finally: R.p4.load_rows = orig
            self.c.rollback()
            self.assertEqual(self.c.execute("SELECT count(*) FROM pnl_snapshot WHERE wallet_group='x'").fetchone()[0], 0)

if __name__ == "__main__": unittest.main()

class EngineGateAndState(unittest.TestCase):
    """Architect review of PR #11 (2026-12-07): the replay engine md5 is gated in report.py before the first write; report.json
    records stored vs replay engine md5 under engine_state, outside the hash."""
    CANON = "a029e30979832d6024ee06824f2af5b9"
    def test_gate_only_for_the_gated_chain_and_block(self):
        self.assertIsNone(R.engine_gate_error(8453, 52911467, self.CANON))
        self.assertIn("nothing written", R.engine_gate_error(8453, 52911467, "0" * 32))
        self.assertIsNone(R.engine_gate_error(8453, 5, "0" * 32))              # another block: no baseline
        self.assertIsNone(R.engine_gate_error(999004, 52911467, "0" * 32))     # another chain
        self.assertIn("nothing written", R.engine_gate_error(999004, 5, "0" * 32, expected="1" * 32))   # explicit expectation
    def test_engine_state_warning_and_hash(self):
        same = R.engine_state("a", "a"); diff = R.engine_state("a", "b"); none = R.engine_state("a", None)
        self.assertEqual((same["stored_differs_from_replay"], same["warning"]), (False, None))
        self.assertTrue(diff["stored_differs_from_replay"]); self.assertIn("stale", diff["warning"])
        self.assertEqual((none["stored_engine_md5"], none["stored_differs_from_replay"]), (None, False))
        d = build(state())
        self.assertEqual(R.report_md5({**d, "engine_state": diff}), R.report_md5({**d, "engine_state": same}))

if T is not None:
    class ReportEngineGateDb(T.P4Db):
        def test_rebuild_roundtrip_incremental_snapshot_reconcile(self): pass
        def _count(self):
            self.c.rollback(); return self.c.execute("SELECT count(*) FROM pnl_snapshot WHERE asset_id IN (SELECT id FROM asset WHERE chain_id=%s)", (T.C,)).fetchone()[0]
        def test_bad_replay_never_writes_pnl_snapshot_or_report_json(self):
            self.setup_engine()
            with tempfile.TemporaryDirectory() as td:
                with self.assertRaises(R.EngineMismatch): R.run(self.c, T.C, 6, td, expected_engine_md5="0" * 32)
                self.assertEqual(os.listdir(td), []); self.assertEqual(self._count(), 0)
                d, summ = R.run(self.c, T.C, 6, td)
                self.assertGreater(self._count(), 0); self.assertEqual(sorted(os.listdir(td)), ["assets.csv", "report.json", "report.md", "rows.csv"])   # P5.1 adds the three sidecars
        def test_report_records_stored_vs_replay_engine_md5(self):
            rows, mk, pol = self.setup_engine()
            d, _ = R.run(self.c, T.C, 6, None, write_snapshot=False)
            self.assertIsNone(d["engine_state"]["stored_engine_md5"])          # no fifo_run yet
            st = fifo.run(rows, pol); p4.write_state(self.c, T.C, st, pol, None)
            d2, _ = R.run(self.c, T.C, 6, None, write_snapshot=False)
            es = d2["engine_state"]
            self.assertEqual((es["stored_engine_md5"], es["replay_engine_md5"], es["stored_differs_from_replay"]), (fifo.md5(st), d2["engine"]["engine_md5"], False))
            self.c.execute("UPDATE fifo_run SET lots_md5='stale' WHERE chain_id=%s", (T.C,)); self.c.commit()
            d3, _ = R.run(self.c, T.C, 6, None, write_snapshot=False)
            self.assertEqual((d3["engine_state"]["stored_engine_md5"], d3["engine_state"]["stored_differs_from_replay"]), ("stale", True))
            self.assertEqual(d3["report_md5"], d2["report_md5"])              # engine_state is outside the hash

    class P4SnapshotGuard(T.P4Db):
        def test_rebuild_roundtrip_incremental_snapshot_reconcile(self): pass
        def snap(self, *extra):   # in-process: the SYNTHETIC chain's token decimals live in p4.TOKENS of this process
            out, err, rc = io.StringIO(), io.StringIO(), 0
            from contextlib import redirect_stderr
            try:
                with redirect_stdout(out), redirect_stderr(err): rc = p4.main(["snapshot", "--chain", str(T.C), *extra])
            except SystemExit as e: rc = e.code
            class P: pass
            p = P(); p.returncode = rc; p.stderr = err.getvalue() + (str(rc) if isinstance(rc, str) else ""); return p
        def rows_md5(self):
                self.c.rollback()
                return self.c.execute("""SELECT count(*), md5(string_agg(concat_ws('|', asset_id, variant, qty::text, realized_pnl_usdc::text, unrealized_pnl_usdc::text),
                    ',' ORDER BY asset_id, variant)) FROM pnl_snapshot WHERE asset_id IN (SELECT id FROM asset WHERE chain_id=%s)""", (T.C,)).fetchone()
        def test_refuses_when_rows_exist_and_when_stored_engine_is_stale(self):
            rows, mk, pol = self.setup_engine()
            st = fifo.run(rows, pol); p4.write_state(self.c, T.C, st, pol, None)
            p = self.snap(); self.assertEqual(p.returncode, 0, p.stderr)          # first snapshot: nothing stored in pnl_snapshot, engines equal
            n1 = self.rows_md5(); self.assertGreater(n1[0], 0)
            p = self.snap(); self.assertNotEqual(p.returncode, 0); self.assertIn("pnl_snapshot holds", p.stderr); self.assertIn("refused", p.stderr)
            self.assertEqual(self.rows_md5(), n1)
            p = self.snap("--replace-existing-snapshot"); self.assertEqual(p.returncode, 0, p.stderr); self.assertIn("--replace-existing-snapshot used", p.stderr)
            self.c.execute("DELETE FROM pnl_snapshot WHERE asset_id IN (SELECT id FROM asset WHERE chain_id=%s)", (T.C,))
            self.c.execute("UPDATE fifo_run SET lots_md5='stale' WHERE chain_id=%s", (T.C,)); self.c.commit()
            p = self.snap(); self.assertNotEqual(p.returncode, 0); self.assertIn("stored fifo_run engine md5 stale differs", p.stderr)
            self.assertEqual(self.rows_md5()[0], 0)
            p = self.snap("--replace-existing-snapshot"); self.assertNotEqual(p.returncode, 0)   # the flag never overrides a stale stored engine
            self.assertIn("stale stored engine, no override", p.stderr); self.assertEqual(self.rows_md5()[0], 0)
            self.c.execute("INSERT INTO pnl_snapshot(wallet_group, asset_id, as_of_block) VALUES ('fixture', %s, 6)", (self.ids["GHST"],)); self.c.commit()
            p = self.snap("--replace-existing-snapshot"); self.assertNotEqual(p.returncode, 0); self.assertIn("pnl_snapshot holds", p.stderr)
