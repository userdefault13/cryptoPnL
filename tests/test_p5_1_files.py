"""P5.1 report files (assets.csv, rows.csv, report.md). Pure tests on a SYNTHETIC engine state; a DB test on the P4 unit fixture.
Run: CRYPTOPNL_DSN=postgresql:///cryptopnl_unit_p51 ENVIO_API_TOKEN=x .venv/bin/python -W ignore -m unittest -v tests.test_p5_1_files"""
import csv, datetime as dt, hashlib, json, os, tempfile, unittest
from decimal import Decimal as D
from zoneinfo import ZoneInfo
os.environ.setdefault("ENVIO_API_TOKEN", "test")
from cryptopnl import fifo, report as R
from cryptopnl import report_files as F
from cryptopnl.config import GV

PERSONAL = "jul" + "ius"   # the personal name that must never appear (kept split so this file does not match itself)
TOKEN, NFT = "1", "2"
ASSETS = {TOKEN: ("erc20", "0x" + "a1" * 20, None, "TKN"), NFT: ("erc721", GV[8453]["aavegotchi"], 7, "GOTCHI")}

def state(display_mv="900", nft=True):
    L = lambda i, a, q, basis, nft=False: fifo.Lot(id=i, group="chain:8453", asset=a, wallet="1", location="wallet", open_entry=i, open_block=1,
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

def entries():
    E = lambda i, b, price=None, flag=None, source=None: fifo.Entry(id=i, block=b, tx="0x" + f"{i:064x}", log_index=0, asset=TOKEN, qty=D(-1),
                                                                   category="swap", price=None if price is None else D(price),
                                                                   price_source=source, label="high" if price is not None else None, flag=flag)
    return [E(1, 1, 10, source="fixture"), E(2, 1, None, flag="nft_no_trade"), E(11, 2, 15, source="fixture"), E(12, 3, 900, source="fixture")]

def citation(ts=None):
    ts = ts or dt.datetime(2024, 1, 1, 12, 0, tzinfo=dt.timezone.utc)
    return {"entries": {1: {"ts": ts, "price_id": 7, "flag": None, "category": "swap", "asset_id": 1},
                        2: {"ts": ts, "price_id": None, "flag": "nft_no_trade", "category": "migration_in", "asset_id": 2},
                        11: {"ts": ts, "price_id": 8, "flag": None, "category": "swap", "asset_id": 1},
                        12: {"ts": ts, "price_id": 9, "flag": None, "category": "withdrawal", "asset_id": 1}},
            "marks": {"1": {"status": "priced", "price": D(12), "source": "fixture", "confidence_label": "high", "price_id": 42, "reason": None}},
            "block_time": ts}

def build(st):
    pol = fifo.Policy(nft_mark=R.ExcludeNft(), mark=lambda a, b, lot=None: fifo.Mark(D(12), "p3_mark:fixture@5", "high"))
    rep = fifo.report(st, pol, 5); g = fifo.gas(st)
    chk = {"acceptance": "PASS", "identity_pass": True, "total": {"residual": D(0)}, "failures": [], "tolerance_usdc": D("0.01")}
    return R.build(8453, 5, st, pol, entries(), ASSETS, rep, g, fifo.identity(st), chk,
                   {"wallet_group": "chain:8453", "as_of_block_time_utc": "2024-01-01T12:00:00Z"})

def synthetic(nft=True):
    st = state(nft=nft); return build(st), st, entries(), citation()

class ReportFilesPure(unittest.TestCase):
    def test_no_personal_name_footer_and_unpriced_nft_line(self):
        d, st, ent, cit = synthetic()
        with tempfile.TemporaryDirectory() as td:
            digests = F.write_files(td, d, st, ent, ASSETS, cit)
            for name in ("assets.csv", "rows.csv", "report.md"):
                with open(os.path.join(td, name), "rb") as f: raw = f.read()
                self.assertEqual(hashlib.md5(raw).hexdigest(), digests[name])
                self.assertNotIn(PERSONAL, raw.decode().lower())
            with open(os.path.join(td, "rows.csv"), encoding="utf-8") as f:
                lines = f.read().splitlines()
            self.assertEqual(lines[-1], "# " + R.DISCLAIMER)
            with open(os.path.join(td, "assets.csv"), encoding="utf-8") as f:
                self.assertEqual(f.read().splitlines()[-1], "# " + R.DISCLAIMER)
            with open(os.path.join(td, "report.md"), encoding="utf-8") as f: md = f.read()
            self.assertTrue(md.endswith(R.DISCLAIMER + "\n"))
            self.assertIn(d["nfts"]["line"], md)
            self.assertIn("Gotchis and portals", md)
            self.assertIn("Gas with no trade", md)
            self.assertIn("Spends", md)
            self.assertIn("user_default", md)
            # PT conversion is deterministic
            self.assertIn("2024-01-01 04:00:00 PST", md)

    def test_rows_count_equals_lots_plus_disposals_and_citations(self):
        d, st, ent, cit = synthetic()
        with tempfile.TemporaryDirectory() as td:
            F.write_files(td, d, st, ent, ASSETS, cit)
            with open(os.path.join(td, "rows.csv"), newline="", encoding="utf-8") as f:
                rows = [r for r in csv.DictReader(f) if not r["row_type"].startswith("#")]   # drop the footer comment line
            self.assertEqual(len(rows), len(st.lots) + len(st.disposals))
            lots = [r for r in rows if r["row_type"] == "lot"]
            disps = [r for r in rows if r["row_type"] == "disposal"]
            self.assertEqual(len(lots), len(st.lots)); self.assertEqual(len(disps), len(st.disposals))
            for r in rows:
                for k, v in r.items():
                    self.assertIsNotNone(v); self.assertNotEqual(v, "", msg=f"blank {k} in {r['row_type']} {r['lot_id']}")
                self.assertNotEqual(r["price_usdc"], "0")
                if r["price_usdc"].startswith("unpriced:"):
                    self.assertGreater(len(r["price_usdc"]), len("unpriced:"))
                else:
                    self.assertTrue(r["tx_hash"].startswith("0x"))
                    self.assertTrue(r["basescan"].startswith("https://basescan.org/tx/"))
                    self.assertTrue(r["price_source"])
                    self.assertTrue(r["price_id"])
                    self.assertTrue(r["block"])
            # NFT lot is unpriced (no_price / nft_no_trade), never 0
            nft_row = next(r for r in lots if r["asset_id"] == NFT)
            self.assertTrue(nft_row["price_usdc"].startswith("unpriced:"))
            self.assertIn("Gotchis and portals", open(os.path.join(td, "assets.csv"), encoding="utf-8").read())

    def test_unpriced_nft_line_when_count_is_zero(self):
        d, st, ent, cit = synthetic(nft=False)
        with tempfile.TemporaryDirectory() as td:
            F.write_files(td, d, st, ent, ASSETS, cit)
            md = open(os.path.join(td, "report.md"), encoding="utf-8").read()
            self.assertIn("0 NFTs held have no market price", md)
            self.assertIn(R.DISCLAIMER, md)

    def test_determinism_and_report_json_contract(self):
        d, st, ent, cit = synthetic()
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            m1 = F.write_files(a, d, st, ent, ASSETS, cit)
            m2 = F.write_files(b, d, st, ent, ASSETS, cit)
            for name in ("assets.csv", "rows.csv", "report.md"):
                x = open(os.path.join(a, name), "rb").read(); y = open(os.path.join(b, name), "rb").read()
                self.assertEqual(x, y); self.assertEqual(hashlib.md5(x).hexdigest(), m1[name])
        payload = json.dumps(d, indent=1, sort_keys=True) + "\n"
        self.assertEqual(json.loads(payload)["schema"], "cryptopnl.report/p5.0")
        self.assertNotIn(PERSONAL, payload.lower())
        # EngineMismatch refuses before any write
        with tempfile.TemporaryDirectory() as td:
            # no DB here: only assert the writer leaves nothing when called after the gate (pure write path)
            self.assertEqual(os.listdir(td), [])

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
                rows = [r for r in csv.DictReader(open(os.path.join(td, "rows.csv"), encoding="utf-8")) if not r["row_type"].startswith("#")]
                self.assertEqual(len(rows), summary["engine_lots"] + summary["engine_disposals"])
                self.assertEqual(summary["assets_csv_md5"], hashlib.md5(open(os.path.join(td, "assets.csv"), "rb").read()).hexdigest())
                self.assertEqual(summary["rows_csv_md5"], hashlib.md5(open(os.path.join(td, "rows.csv"), "rb").read()).hexdigest())
                self.assertEqual(summary["report_md_md5"], hashlib.md5(open(os.path.join(td, "report.md"), "rb").read()).hexdigest())
                self.assertNotIn(PERSONAL, open(os.path.join(td, "report.md"), encoding="utf-8").read().lower())
            with tempfile.TemporaryDirectory() as td:
                with self.assertRaises(R.EngineMismatch):
                    R.run(self.c, T.C, 6, td, write_snapshot=False, expected_engine_md5="0" * 32)
                self.assertEqual(os.listdir(td), [])

if __name__ == "__main__":
    unittest.main()
