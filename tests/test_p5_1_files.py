"""P5.1 report files (assets.csv, rows.csv, report.md), architect pre-review of PR #13 (2026-12-07): pure render from report.json
(lots[], disposals[], asset_marks{}), numeric columns stay numeric with *_status, CSV sums == report.json totals, pinned copy.
Pure tests on a SYNTHETIC engine state; a DB test on the P4 unit fixture.
Run: CRYPTOPNL_DSN=postgresql:///cryptopnl_unit_p51 ENVIO_API_TOKEN=x .venv/bin/python -W ignore -m unittest -v tests.test_p5_1_files"""
import csv, datetime as dt, hashlib, inspect, json, os, tempfile, unittest
from decimal import Decimal as D
from unittest import mock
os.environ.setdefault("ENVIO_API_TOKEN", "test")
import psycopg
from cryptopnl import fifo, report as R
from cryptopnl import report_files as F
from cryptopnl import report_csv_checks as K
from cryptopnl.config import GV

PERSONAL = "jul" + "ius"   # the personal name that must never appear (kept split so this file does not match itself)
TOKEN, NFT, FREE, UNMARKED = "1", "2", "3", "4"
ASSETS = {TOKEN: ("erc20", "0x" + "a1" * 20, None, "TKN"), NFT: ("erc721", GV[8453]["aavegotchi"], 7, "GOTCHI"),
          FREE: ("erc1155", "0x" + "b2" * 20, 10, None), UNMARKED: ("erc20", "0x" + "c3" * 20, None, "KEK")}
TS = dt.datetime(2024, 1, 1, 12, 0, tzinfo=dt.timezone.utc)

def lot(i, a, q, basis, entry, kind="buy", nft=False):
    return fifo.Lot(id=i, group="chain:8453", asset=a, wallet="1", location="wallet", open_entry=entry, open_block=1,
                    order=(1, 0, "0x01", i, i), qty_open=D(q), qty=D(q), basis=D(basis), source="fixture",
                    label="high", status="resolved", kind=kind, nft=nft)

def state(display_mv="900", nft=True):
    st = fifo.State(); t = lot(1, TOKEN, 3, 30, 1); st.lots.append(t)
    if nft: st.lots.append(lot(2, NFT, 1, 50, 2, nft=True))
    st.lots.append(lot(3, FREE, 1, 0, 3, kind="free_craft", nft=True))      # free craft: basis 0 by rule
    st.lots.append(lot(4, UNMARKED, 5, 5, 4))                                # fungible token with no valid p3_mark, ledger basis 5
    p = lot(5, TOKEN, 2, 0, 5); p.basis = None; p.status = "pending"; p.pending_reason = "bridge_in"   # pending lot (unknown basis)
    st.lots.append(p)
    st.disposals.append(fifo.Disposal(id=3, lot=5, entry=14, block=4, qty=D(1), kind="exit", proceeds=None, proceeds_source=None,
                                      proceeds_label=None, cost=None, lot_status="pending", display_mv=D(7)))   # pending exit
    t.qty = D(1); t.basis_out = D(20)
    st.disposals.append(fifo.Disposal(id=1, lot=1, entry=11, block=2, qty=D(1), kind="sale", proceeds=D(15), proceeds_source="trade",
                                      proceeds_label="high", cost=D(10)))
    st.disposals.append(fifo.Disposal(id=2, lot=1, entry=12, block=3, qty=D(1), kind="exit", proceeds=None, proceeds_source=None,
                                      proceeds_label=None, cost=D(10), display_mv=D(display_mv)))
    return st

def entries():
    E = lambda i, b, price=None, flag=None, source=None, log_index=0: fifo.Entry(
        id=i, block=b, tx="0x" + f"{i:064x}", log_index=log_index, asset=TOKEN, qty=D(-1), category="swap",
        price=None if price is None else D(price), price_source=source, label="high" if price is not None else None, flag=flag)
    return [E(1, 1, 10, source="trade"),                     # trade-priced: no price_point id
            E(2, 1, None, flag="nft_no_trade"), E(3, 1, None, flag="nft_no_trade"), E(4, 1, 1, source="fixture"),
            E(5, 1, None), E(11, 2, 15, source="fixture"), E(12, 3, 900, source="fixture"), E(13, 3, 3000, source="dex_slot0", log_index=-1),
            E(14, 4, 7, source="fixture")]

def citation():
    ent = lambda pid=None, flag=None, cat="swap": {"ts": TS, "price_id": pid, "flag": flag, "category": cat, "asset_id": 1}
    return {"entries": {1: ent(), 2: ent(flag="nft_no_trade", cat="migration_in"), 3: ent(flag="nft_no_trade", cat="craft"),
                        4: ent(pid=21), 5: ent(cat="bridge_in"), 14: ent(pid=11, cat="withdrawal"), 11: ent(pid=8), 12: ent(pid=9, cat="withdrawal"), 13: ent(pid=30, cat="fee")},
            "marks": {"1": {"status": "priced", "price": D(12), "source": "fixture", "confidence_label": "high", "price_id": 42, "reason": None},
                      "4": {"status": "no_valid_mark", "price": None, "source": None, "confidence_label": None, "price_id": None,
                            "reason": "swap_scan_gap"}},
            "block_time": TS}

def build(st):
    mark = lambda a, b, lot=None: None if str(a) == UNMARKED else fifo.Mark(D(12), "p3_mark:fixture@5", "high")
    pol = fifo.Policy(nft_mark=R.ExcludeNft(), mark=mark)
    rep = fifo.report(st, pol, 5); g = fifo.gas(st)
    chk = {"acceptance": "PASS", "identity_pass": True, "total": {"residual": D(0)}, "failures": [], "tolerance_usdc": D("0.01")}
    return R.build(8453, 5, st, pol, entries(), ASSETS, rep, g, fifo.identity(st), chk,
                   {"wallet_group": "chain:8453", "as_of_block_time_utc": "2024-01-01T12:00:00Z"})

def synthetic(nft=True):
    """-> report dict exactly as report.json stores it (round-tripped through JSON), plus the engine state."""
    st = state(nft=nft); d = build(st)
    lots, disps, marks = R.citations(8453, 5, st, entries(), ASSETS, citation())
    d["lots"], d["disposals"], d["asset_marks"] = lots, disps, marks
    R.unmarked_fungible_nulls(d, st)
    return json.loads(json.dumps(d, sort_keys=True)), st

def data_rows(text):
    _, rows, _ = K.parse(text); return rows

class ReportFilesPure(unittest.TestCase):
    def test_no_personal_name_footer_and_unpriced_nft_line(self):
        d, st = synthetic()
        with tempfile.TemporaryDirectory() as td:
            digests = F.write_files(td, d)
            for name in ("assets.csv", "rows.csv", "report.md"):
                raw = open(os.path.join(td, name), "rb").read()
                self.assertEqual(hashlib.md5(raw).hexdigest(), digests[name])
                self.assertNotIn(PERSONAL, raw.decode().lower())
                if name != "report.md": self.assertEqual(raw.decode().splitlines()[-1], "# " + R.DISCLAIMER)
            md = open(os.path.join(td, "report.md"), encoding="utf-8").read()
            self.assertTrue(md.endswith(R.DISCLAIMER + "\n"))
            self.assertIn(d["nfts"]["line"], md)
            for copy in ("Gotchis and portals", "Gas with no trade", "Spends", "user_default"): self.assertIn(copy, md)
            self.assertIn("2024-01-01 04:00:00 PST", md)   # PT conversion is deterministic

    def test_rows_count_equals_lots_plus_disposals_and_citations(self):
        d, st = synthetic()
        rows = data_rows(F.render(d)["rows.csv"])
        self.assertEqual(len(rows), len(d["lots"]) + len(d["disposals"]))
        self.assertEqual(len(rows), len(st.lots) + len(st.disposals))
        self.assertIn("log_index", rows[0])
        for r in rows:
            self.assertTrue(r["tx_hash"].startswith("0x")); self.assertTrue(r["block"].isdigit())
            self.assertTrue(r["basescan"].startswith("https://basescan.org/tx/")); self.assertNotEqual(r["ledger_entry_id"], "")

    def test_unpriced_nft_line_when_count_is_zero(self):
        d, st = synthetic(nft=False)
        md = F.render(d)["report.md"]
        self.assertIn(R.DISCLAIMER, md)
        self.assertIn("NFTs held have no market price", md)

    def test_determinism_and_report_json_contract(self):
        d, st = synthetic()
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            m1, m2 = F.write_files(a, d), F.write_files(b, d)
            self.assertEqual(m1, m2)
            for name in m1:
                self.assertEqual(open(os.path.join(a, name), "rb").read(), open(os.path.join(b, name), "rb").read())
        self.assertEqual(d["schema"], "cryptopnl.report/p5.0")
        for k in ("lots", "disposals", "asset_marks"): self.assertIn(k, d)
        self.assertNotIn(PERSONAL, json.dumps(d).lower())

    # ---- item A: pure render -----------------------------------------------------------------------------------------------
    def test_renderers_make_no_db_calls(self):
        d, st = synthetic()
        loaded = json.loads(json.dumps(d, sort_keys=True) + "")   # a loaded JSON dict, as report.json would be read back
        boom = AssertionError("renderer touched the database")
        with mock.patch.object(psycopg, "connect", side_effect=boom), mock.patch("cryptopnl.db.connect", side_effect=boom):
            texts = F.render(loaded)
            with tempfile.TemporaryDirectory() as td:
                F.write_files(td, loaded)
                self.assertEqual(sorted(os.listdir(td)), ["assets.csv", "report.md", "rows.csv"])
        self.assertEqual(texts, F.render(d))
        src = inspect.getsource(F)
        self.assertNotIn("psycopg", src); self.assertNotIn("import db", src); self.assertNotIn(".execute(", src)
        self.assertEqual(list(inspect.signature(F.render).parameters), ["d"])

    # ---- item B: numeric columns stay numeric; blank only with status --------------------------------------------------------
    def test_numeric_columns_blank_only_with_status(self):
        d, st = synthetic(); t = F.render(d)
        h, rows, _ = K.parse(t["rows.csv"]); ah, arows, _ = K.parse(t["assets.csv"])
        self.assertEqual(K.blank_violations(h, rows, K.ROWS_STATUS, K.ROWS_ALWAYS_NUMERIC), [])
        self.assertEqual(K.blank_violations(ah, arows, K.assets_status(), K.ASSETS_ALWAYS_NUMERIC), [])
        disp = [r for r in rows if r["row_type"] == "disposal"]
        self.assertTrue(all(r["qty_opened"] == "" and r["qty_remaining"] == "" and r["qty_status"] == "n/a: disposal row" for r in disp))
        # negative: a blank numeric cell with no status, and text in a numeric column, are both violations
        bad = [dict(r) for r in rows]
        priced = next(r for r in bad if r["price_usdc"] != "" and r["price_status"] == "")
        priced["price_usdc"] = ""
        self.assertEqual([b[0] for b in K.blank_violations(h, bad, K.ROWS_STATUS, K.ROWS_ALWAYS_NUMERIC)], ["price_usdc"])
        bad2 = [dict(r) for r in rows]; bad2[0]["qty"] = "n/a: text"
        self.assertEqual([b[0] for b in K.blank_violations(h, bad2, K.ROWS_STATUS, K.ROWS_ALWAYS_NUMERIC)], ["qty"])

    # ---- item C: CSV sums == report.json totals -----------------------------------------------------------------------------
    def test_csv_value_columns_sum_to_report_totals(self):
        d, st = synthetic(); t = F.render(d)
        diffs = K.sum_diffs(d, data_rows(t["rows.csv"]), data_rows(t["assets.csv"]))
        self.assertEqual(len(diffs), 15)   # +2: one excluded-fungibles check per reason (ruling at 2cd2daf)
        self.assertLessEqual(max(diffs.values()), R.SUM_TOL, diffs)
        bad = json.loads(json.dumps(d)); bad["totals"]["all"]["realized_usdc"] = str(D(bad["totals"]["all"]["realized_usdc"]) + D("0.01"))
        self.assertGreater(max(K.sum_diffs(bad, data_rows(t["rows.csv"]), data_rows(t["assets.csv"])).values()), R.SUM_TOL)

    # ---- item D: pinned copy ------------------------------------------------------------------------------------------------
    def test_copy_trade_price_d3_p3_mark_exit_and_free_craft(self):
        d, st = synthetic(); t = F.render(d)
        rows = data_rows(t["rows.csv"])
        # trade price (answer 1)
        self.assertEqual(R.NA_TRADE, "n/a: trade price, see ledger_entry_id {n}")
        trade_lot = next(l for l in d["lots"] if l["lot_id"] == 1)
        self.assertEqual(trade_lot["price_id"], "n/a: trade price, see ledger_entry_id 1")
        self.assertEqual(next(r for r in rows if r["row_type"] == "lot" and r["lot_id"] == "1")["price_id"], "n/a: trade price, see ledger_entry_id 1")
        self.assertIn("n/a: trade price, see ledger_entry_id 1", t["report.md"])
        # log_index is carried from the ledger entry
        self.assertEqual(trade_lot["log_index"], 0)
        # D3: NFT asset rows null with status
        for v in R.VARIANTS:
            nft = [a for a in d["assets"][v] if a["group"] == "nfts"]
            self.assertTrue(nft)
            for a in nft:
                self.assertEqual((a["cost_basis"], a["market_value"], a["unrealized"]), (None, None, None))
                self.assertEqual(a["status"], "excluded: NFT (D3)")
        for a in data_rows(t["assets.csv"]):
            if a["group"] == "nfts":
                for c in ("all_cost_basis", "all_market_value", "all_unrealized", "excl_low_cost_basis", "excl_low_market_value", "excl_low_unrealized"):
                    self.assertEqual(a[c], "")
                self.assertEqual((a["status"], a["all_value_status"], a["excl_low_value_status"]), ("excluded: NFT (D3)",) * 3)
        # p3_mark status on an unmarked fungible token
        kek = next(a for a in data_rows(t["assets.csv"]) if a["asset_id"] == UNMARKED)
        self.assertEqual(kek["mark_price_status"], "unpriced: swap_scan_gap"); self.assertEqual(kek["mark_price_usdc"], "")
        # exit status
        ex = next(x for x in d["disposals"] if x["kind"] == "exit")
        self.assertEqual((ex["proceeds_status"], ex["realized_status"]), ("exit: no cost basis by rule",) * 2)
        rx = next(r for r in rows if r["row_type"] == "disposal" and r["kind"] == "exit")
        self.assertEqual((rx["value_status"], rx["realized_status"]), ("exit: no cost basis by rule",) * 2)
        self.assertEqual((rx["value_usdc"], rx["realized_usdc"]), ("", ""))
        # free-craft basis 0
        fc = next(l for l in d["lots"] if l["kind"] == "free_craft")
        self.assertEqual((fc["basis_usdc"], fc["basis_status"]), ("0", None))
        rf = next(r for r in rows if r["row_type"] == "lot" and r["kind"] == "free_craft")
        self.assertEqual((rf["value_usdc"], rf["value_status"]), ("0", ""))
        # one wording: never 'no cost basis' outside the exit status
        text = t["rows.csv"] + t["assets.csv"]
        self.assertNotIn("unpriced: no cost basis", text)


# ---- architect ruling on PR #13 at 2ada881 (2026-12-07) ----
SNAP_FIELDS = ((5, "cost_basis"), (8, "market_value"), (10, "unrealized"))   # snapshot_rows tuple positions

def snapshot_vs_report(d, snap):
    """-> [(variant, asset_id, field, snapshot value, status)] where report.json is null and the produced snapshot row is 0."""
    S = {(int(r[1]), r[3]): r for r in snap}
    out = []
    for v in R.VARIANTS:
        for a in d["assets"][v]:
            s = S.get((int(a["asset_id"]), v))
            for i, f in SNAP_FIELDS:
                if a[f] is None and s is not None and s[i] is not None and D(s[i]) == 0:
                    out.append((v, a["asset_id"], f, s[i], a.get("status")))
    return out

def synthetic_snapshot(st):
    mark = lambda a, b, lot=None: None if str(a) == UNMARKED else fifo.Mark(D(12), "p3_mark:fixture@5", "high")
    return R.snapshot_rows("chain:8453", 5, fifo.report(st, fifo.Policy(nft_mark=R.ExcludeNft(), mark=mark), 5))

class Ruling2ada881(unittest.TestCase):
    def test_item1_report_null_and_snapshot_zero_only_for_excluded_or_unpriced_assets(self):
        d, st = synthetic()
        diffs = snapshot_vs_report(d, synthetic_snapshot(st))
        self.assertTrue(diffs)
        for v, aid, f, sv, status in diffs:
            self.assertTrue(status == "excluded: NFT (D3)" or (status or "").startswith("unpriced:"), (v, aid, f, status))
        kinds = {x[4] for x in diffs}
        self.assertIn("excluded: NFT (D3)", kinds); self.assertIn("unpriced: swap_scan_gap", kinds)

    def test_item2_pending_exit_cites_its_pending_lot(self):
        d, st = synthetic()
        lots = {l["lot_id"]: l for l in d["lots"]}
        pe = [x for x in d["disposals"] if x["kind"] == "exit" and x["lot_status"] == "pending"]
        self.assertEqual(len(pe), 1)
        for x in pe:
            self.assertEqual(x["lot_id"], 5)
            self.assertEqual(lots[x["lot_id"]]["status"], "pending")
            self.assertEqual((x["cost_usdc"], x["cost_status"]), (None, "unpriced: pending lot"))
            self.assertEqual(x["realized_status"], "exit: no cost basis by rule")
        rows = data_rows(F.render(d)["rows.csv"])
        r = next(r for r in rows if r["row_type"] == "disposal" and r["disposal_id"] == str(pe[0]["disposal_id"]))
        self.assertEqual((r["lot_id"], r["status"], r["cost_status"]), ("5", "pending", "unpriced: pending lot"))
        self.assertEqual(next(r for r in rows if r["row_type"] == "lot" and r["lot_id"] == "5")["status"], "pending")

    def test_item3_unmarked_fungible_null_mv_unrealized_known_basis_kept(self):
        d, st = synthetic(); t = F.render(d)
        csv_assets = {a["asset_id"]: a for a in data_rows(t["assets.csv"])}
        for v in R.VARIANTS:
            kek = next(a for a in d["assets"][v] if str(a["asset_id"]) == UNMARKED)
            self.assertEqual((kek["market_value"], kek["unrealized"]), (None, None))
            self.assertEqual(kek["cost_basis"], "5")                       # the open resolved lot has a ledger basis of 5
            self.assertEqual(kek["status"], "unpriced: swap_scan_gap")
            c = csv_assets[UNMARKED]
            self.assertEqual((c[f"{v}_market_value"], c[f"{v}_unrealized"]), ("", ""))
            self.assertEqual(c[f"{v}_cost_basis"], "5")
            self.assertEqual(c[f"{v}_value_status"], "unpriced: swap_scan_gap")
        snap = {(int(r[1]), r[3]): r for r in synthetic_snapshot(st)}     # pnl_snapshot keeps 0 (item 1)
        self.assertEqual(D(snap[(int(UNMARKED), "all")][5]), 0)


class RulingFb92412(unittest.TestCase):
    """Architect ruling on PR #13 at fb92412 as replaced by the ruling at 2cd2daf (item 3): excluded_open_basis_usdc broken down by
    reason (unmarked, low_confidence), one md line and one csv footer line per variant and reason, and the split residuals."""
    def test_excluded_totals_breakdown_md_lines_and_csv_footer(self):
        d, st = synthetic(); t = F.render(d)
        for v in R.VARIANTS:
            tot = d["totals"][v]
            self.assertNotIn("unmarked_open_basis_usdc", tot); self.assertNotIn("unmarked_count", tot); self.assertNotIn("unmarked_assets", tot)
            ex = tot["excluded_open_basis_usdc"]
            self.assertEqual(set(ex), {"unmarked", "low_confidence"})   # report.json is stored with sorted keys
            self.assertEqual((ex["unmarked"]["count"], ex["unmarked"]["basis_usdc"]), (1, "5"))
            self.assertEqual(ex["unmarked"]["assets"], [{"asset_id": int(UNMARKED), "symbol": "KEK"}])
            self.assertEqual(ex["low_confidence"], {"basis_usdc": "0", "count": 0, "assets": []})
            self.assertIn(f"[{v}] Excluded open basis, unmarked (not in open basis): 5 USDC, 1 assets: KEK (asset {UNMARKED})", t["report.md"])
            self.assertIn(f"[{v}] Excluded open basis, low_confidence (not in open basis): 0 USDC, 0 assets: none", t["report.md"])
            lines = t["assets.csv"].splitlines()
            self.assertIn(f"# [{v}] excluded_open_basis_usdc.unmarked basis_usdc 5 count 1 assets: {UNMARKED} KEK", lines)
            self.assertIn(f"# [{v}] excluded_open_basis_usdc.low_confidence basis_usdc 0 count 0 assets: none", lines)
        lines = t["assets.csv"].splitlines()
        self.assertEqual(lines[-1], "# " + R.DISCLAIMER)           # the disclaimer stays the last comment line
        self.assertTrue(lines[-2].startswith("# [excl_low] excluded_open_basis_usdc.low_confidence"))

    def test_split_residuals_zero_and_detect_a_mismatch(self):
        d, st = synthetic(); t = F.render(d)
        _, ar, _ = K.parse(t["assets.csv"])
        for assets in (None, ar):
            res = K.split_residuals(d, assets)
            self.assertEqual(len(res), 14)   # 2 variants x (counted + 2 reasons x 3)
            for k, x in res.items(): self.assertLessEqual(abs(x), R.SUM_TOL, (k, x))
        bad = json.loads(json.dumps(d)); bad["totals"]["all"]["excluded_open_basis_usdc"]["unmarked"]["basis_usdc"] = "6"
        res = K.split_residuals(bad)
        k = "[all] report.json assets unmarked rows cost_basis - totals.all.excluded_open_basis_usdc.unmarked.basis_usdc"
        self.assertEqual(res[k], D(-1))

try:
    from tests import test_p4_db as T
except Exception:
    T = None

if T is not None:
    class ReportFilesDb(T.P4Db):
        def test_rebuild_roundtrip_incremental_snapshot_reconcile(self): pass
        def test_report_files_are_emitted_after_gate_without_changing_json(self):
            self.setup_engine()
            with tempfile.TemporaryDirectory() as td:
                d, summary = R.run(self.c, T.C, 6, td, write_snapshot=False)
                original = open(os.path.join(td, "report.json"), "rb").read()
                self.assertEqual(json.loads(original), d)
                self.assertEqual(set(("assets.csv", "rows.csv", "report.md", "report.json")), set(os.listdir(td)))
                rows = data_rows(open(os.path.join(td, "rows.csv"), encoding="utf-8").read())
                self.assertEqual(len(rows), summary["engine_lots"] + summary["engine_disposals"])
                self.assertEqual(len(rows), len(d["lots"]) + len(d["disposals"]))
                for name in ("assets", "rows"):
                    self.assertEqual(summary[f"{name}_csv_md5"], hashlib.md5(open(os.path.join(td, f"{name}.csv"), "rb").read()).hexdigest())
                self.assertEqual(summary["report_md_md5"], hashlib.md5(open(os.path.join(td, "report.md"), "rb").read()).hexdigest())
                # the files re-render byte-identically from the stored report.json alone (pure render)
                with tempfile.TemporaryDirectory() as td2:   # re-render from the stored report.json alone (item A)
                    F.write_files(td2, json.loads(original))
                    for n in ("rows.csv", "assets.csv", "report.md"):
                        self.assertEqual(open(os.path.join(td2, n), "rb").read(), open(os.path.join(td, n), "rb").read(), n)
                self.assertNotIn(PERSONAL, open(os.path.join(td, "report.md"), encoding="utf-8").read().lower())
                t = {n: open(os.path.join(td, n), encoding="utf-8").read() for n in ("rows.csv", "assets.csv")}
                self.assertLessEqual(max(K.sum_diffs(d, data_rows(t["rows.csv"]), data_rows(t["assets.csv"])).values()), R.SUM_TOL)
            d2, snap = R.compute(self.c, T.C, 6)          # read-only: produced pnl_snapshot rows vs report.json (ruling item 1)
            for v, aid, f, sv, status in snapshot_vs_report(d2, snap):
                self.assertTrue(status == "excluded: NFT (D3)" or (status or "").startswith("unpriced:"), (v, aid, f, status))
            with tempfile.TemporaryDirectory() as td:
                with self.assertRaises(R.EngineMismatch):
                    R.run(self.c, T.C, 6, td, write_snapshot=False, expected_engine_md5="0" * 32)
                self.assertEqual(os.listdir(td), [])

if __name__ == "__main__":
    unittest.main()


# ---- architect ruling on PR #13 at 2cd2daf (2026-12-07) ----
LOWCONF = "5"   # fungible with a priced LOW-confidence p3_mark: priced in [all], dropped from [excl_low]
LOW_SRC = "thin_pool_fixture"   # the p3_mark source; the status must take it from the p3_mark row, not a constant

def synthetic_both_reasons():
    """Synthetic fixture with BOTH exclusion reasons: asset 4 UNMARKED (no valid p3_mark) and asset 5 LOWCONF (priced, low)."""
    st = state(); st.lots.append(lot(6, LOWCONF, 4, 8, 6))
    assets = {**ASSETS, LOWCONF: ("erc20", "0x" + "d4" * 20, None, "LOWT")}
    cit = citation()
    cit["marks"][LOWCONF] = {"status": "priced", "price": D(3), "source": LOW_SRC, "confidence_label": "low", "price_id": 77, "reason": None}
    def mark(a, b, lot=None):
        if str(a) == UNMARKED: return None
        if str(a) == LOWCONF: return fifo.Mark(D(3), f"p3_mark:{LOW_SRC}@5", "low")
        return fifo.Mark(D(12), "p3_mark:fixture@5", "high")
    pol = fifo.Policy(nft_mark=R.ExcludeNft(), mark=mark)
    rep = fifo.report(st, pol, 5); g = fifo.gas(st)
    chk = {"acceptance": "PASS", "identity_pass": True, "total": {"residual": D(0)}, "failures": [], "tolerance_usdc": D("0.01")}
    d = R.build(8453, 5, st, pol, entries(), assets, rep, g, fifo.identity(st), chk,
                {"wallet_group": "chain:8453", "as_of_block_time_utc": "2024-01-01T12:00:00Z"})
    lots, disps, marks = R.citations(8453, 5, st, entries(), assets, cit)
    d["lots"], d["disposals"], d["asset_marks"] = lots, disps, marks
    R.unmarked_fungible_nulls(d, st)
    return json.loads(json.dumps(d, sort_keys=True)), st

class Ruling2cd2daf(unittest.TestCase):
    """Architect ruling on PR #13 at 2cd2daf: [excl_low] low-confidence rows null with status; excluded_open_basis_usdc breakdown."""
    ST = f"excluded: low_confidence ({LOW_SRC})"

    def test_item1_excl_low_low_confidence_row_null_with_status_all_unchanged(self):
        d, st = synthetic_both_reasons(); t = F.render(d)
        a = next(x for x in d["assets"]["all"] if str(x["asset_id"]) == LOWCONF)
        self.assertEqual((a["cost_basis"], a["market_value"], a["unrealized"], a["mark_price"]), ("8", "12", "4", "3"))
        self.assertIsNone(a["status"])
        e = next(x for x in d["assets"]["excl_low"] if str(x["asset_id"]) == LOWCONF)
        self.assertEqual((e["market_value"], e["unrealized"], e["mark_price"]), (None, None, None))
        self.assertEqual(e["cost_basis"], "8")                                   # item 2: the real ledger basis
        self.assertEqual(e["status"], self.ST)
        self.assertEqual(e["mark_source"], f"p3_mark:{LOW_SRC}@5")               # cites the p3_mark row
        c = next(r for r in data_rows(t["assets.csv"]) if r["asset_id"] == LOWCONF)
        self.assertEqual((c["excl_low_market_value"], c["excl_low_unrealized"], c["excl_low_mark_price"]), ("", "", ""))
        self.assertEqual((c["excl_low_cost_basis"], c["excl_low_value_status"], c["excl_low_mark_source"]), ("8", self.ST, f"p3_mark:{LOW_SRC}@5"))
        self.assertEqual((c["all_market_value"], c["all_value_status"]), ("12", ""))
        ah, arows, _ = K.parse(t["assets.csv"])
        self.assertEqual(K.blank_violations(ah, arows, K.assets_status(), K.ASSETS_ALWAYS_NUMERIC), [])
        # negative: blank the variant status and the blank excl_low mark price becomes a violation
        bad = [dict(r) for r in arows]
        next(r for r in bad if r["asset_id"] == LOWCONF)["excl_low_value_status"] = ""
        self.assertIn("excl_low_mark_price", [b[0] for b in K.blank_violations(ah, bad, K.assets_status(), K.ASSETS_ALWAYS_NUMERIC)])
        # report.md: the [excl_low] LOWCONF line shows the status instead of blank cells for mark, market value and unrealized
        md = [l for l in t["report.md"].splitlines() if f"(asset {LOWCONF})" in l and "| excl_low |" in l]
        self.assertEqual(len(md), 1)
        cells = [x.strip() for x in md[0].strip("|").split("|")]
        self.assertEqual(cells[cells.index("excl_low") + 4], self.ST)   # Mark column
        self.assertEqual(cells.count(self.ST), 4)                        # Mark, Market value, Unrealized, Status

    def test_item3_excluded_breakdown_both_reasons_and_split(self):
        d, st = synthetic_both_reasons(); t = F.render(d)
        ex_all, ex_low = d["totals"]["all"]["excluded_open_basis_usdc"], d["totals"]["excl_low"]["excluded_open_basis_usdc"]
        self.assertEqual((ex_all["unmarked"]["count"], ex_all["low_confidence"]["count"]), (1, 0))
        self.assertEqual((ex_low["unmarked"]["count"], ex_low["low_confidence"]["count"]), (1, 1))
        self.assertEqual((ex_low["low_confidence"]["basis_usdc"], ex_low["low_confidence"]["assets"]), ("8", [{"asset_id": int(LOWCONF), "symbol": "LOWT"}]))
        self.assertIn(f"[excl_low] Excluded open basis, low_confidence (not in open basis): 8 USDC, 1 assets: LOWT (asset {LOWCONF})", t["report.md"])
        self.assertIn(f"# [excl_low] excluded_open_basis_usdc.low_confidence basis_usdc 8 count 1 assets: {LOWCONF} LOWT", t["assets.csv"].splitlines())
        _, ar, _ = K.parse(t["assets.csv"])
        for assets in (None, ar):
            for k, x in K.split_residuals(d, assets).items(): self.assertLessEqual(abs(x), R.SUM_TOL, (k, x))

    def test_item3_excl_low_counted_market_value_and_unrealized_leave_out_low_confidence(self):
        d, st = synthetic_both_reasons(); t = F.render(d)
        _, ar, _ = K.parse(t["assets.csv"])
        for src, rows in (("json", [{**a, "asset_id": str(a["asset_id"]), "group": a["group"],
                                     **{f"{v}_{f}": "" if a[f] is None else a[f] for v in R.VARIANTS for f in ("market_value", "unrealized")},
                                     **{f"{v}_value_status": a.get("status") or "" for v in R.VARIANTS}} for a in d["assets"]["excl_low"]]),
                          ("csv", ar)):
            counted = [r for r in rows if not K.excluded_fungible(r, "excl_low")]
            self.assertNotIn(LOWCONF, {r["asset_id"] for r in counted}, src)
            self.assertNotIn(UNMARKED, {r["asset_id"] for r in counted}, src)
            for f, tk in (("market_value", "market_value_usdc"), ("unrealized", "unrealized_usdc")):
                self.assertLessEqual(abs(K._sum(r[f"excl_low_{f}"] for r in counted) - D(d["totals"]["excl_low"][tk])), R.SUM_TOL, (src, f))
        # [all] counts the low-confidence asset: its market value 12 and unrealized 4 are in totals.all
        a_all = [a for a in d["assets"]["all"] if a["group"] != "nfts"]
        self.assertLessEqual(abs(sum((D(a["market_value"]) for a in a_all if a["market_value"] is not None), D(0)) - D(d["totals"]["all"]["market_value_usdc"])), R.SUM_TOL)
        self.assertEqual(D(d["totals"]["all"]["market_value_usdc"]) - D(d["totals"]["excl_low"]["market_value_usdc"]), D(12))
        self.assertEqual(D(d["totals"]["all"]["unrealized_usdc"]) - D(d["totals"]["excl_low"]["unrealized_usdc"]), D(4))


class PerAssetSumsLowConfidence(unittest.TestCase):
    """p5_0_check 'per-asset sums == totals' must leave out excluded low_confidence rows too (canonical re-run at a41d6b1 failed
    on [excl_low] open_basis_usdc by the low_confidence basis)."""
    def test_per_asset_sums_leave_out_low_confidence_rows(self):
        d, st = synthetic_both_reasons()
        diffs = K.per_asset_sum_diffs(d)
        for v in R.VARIANTS:
            for k, x in diffs[v].items(): self.assertLessEqual(x, R.SUM_TOL, (v, k, x))
        # the old rule (leave out only 'unpriced:' rows) fails on [excl_low] cost basis by the low_confidence basis 8
        old = abs(sum((D(a["cost_basis"]) for a in d["assets"]["excl_low"] if a["cost_basis"] is not None
                       and not (a["group"] != "nfts" and (a.get("status") or "").startswith("unpriced:"))), D(0))
                  - D(d["totals"]["excl_low"]["open_basis_usdc"]))
        self.assertEqual(old, D(8))
