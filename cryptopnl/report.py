"""P5.0 core report (architect's revised P5 plan, approved by user_default 2026-12-07): a read-only layer over the P4 engine. No new
PnL math: fifo.report / fifo.gas / fifo.identity / reconcile at a fixed as_of_block (the P4 gate block), marks from stored p3_mark rows.
  python -m cryptopnl report --as-of <gate block> [--chain 8453] [--out DIR]   # DIR/report.json + upsert pnl_snapshot (all, excl_low)
- Every read (ledger rows, marks, assets) happens in ONE read-only transaction (SET TRANSACTION READ ONLY, proven by SHOW
  transaction_read_only inside it, recorded under checks). The engine replays the ledger rows in memory; nothing is read from or
  written to fifo_lot / lot_disposal. That transaction is rolled back; the pnl_snapshot upsert is a separate write transaction.
- report.json is canonical: sorted keys, Decimal values as strings (never floats), and report_md5 = md5 of the compact canonical JSON
  without HASH_EXCLUDED (generated_at, report_md5).
- Headline (D2): trading realized + unrealized. Income (DAO claim at FMV and the rest) and tradeless-gas expense are separate lines,
  plus 'net incl. income and expenses'; neither is merged into trading PnL.
- NFTs (D3): ALL excluded from unrealized and counted (nft_mark = ExcludeNft, overriding the P4 Q8 switch for the report only;
  p4_policy.json is unchanged, so the P4 gates are unchanged). The fixed unpriced-NFT line is always present, even at 0.
- Exits: 'Moved out, not sold', for reference only; exit_display_mv is in no total.
No network: no RPC, no HyperSync (the gated run's NET_REQLOG stays header-only)."""
import datetime, hashlib, json, os
from decimal import Decimal
from . import fifo, p4, reconcile
from .config import GV, WEARABLES

OWNER = "user_default"
DISCLAIMER = ("Not financial or tax advice. Values use on-chain prices at each block; items without a price are excluded and counted, "
              "never set to 0. FIFO cost basis.")
NFT_LINE = ("{n} NFTs held have no market price at block {b} and are left out of unrealized PnL (not valued at 0 or at cost).")
EXITS_TITLE = "Moved out, not sold"
EXITS_NOTE = "Shown for reference only; not in realized or unrealized PnL."
NET_NOTE = "Shown beside trading PnL, never merged into it: trading total + income - expenses."
HASH_EXCLUDED = ("generated_at", "report_md5", "engine_state")   # engine_state: DB-storage metadata (the stored fifo_run md5 can be stale)
# Canonical engine md5 of the in-memory replay (architect 2026-12-07: a029e309 after the 2026-11-13 reprice of entry 40626). Checked
# in report.run BEFORE the first write (report.json or pnl_snapshot), for the gated chain and block only.
CANONICAL_ENGINE_MD5 = {8453: "a029e30979832d6024ee06824f2af5b9"}
CANONICAL_GATE_BLOCK = {8453: 52911467}
class EngineMismatch(RuntimeError): pass

def stored_engine_md5(conn, chain):
    """lots_md5 of the last fifo_run row of the chain (the stored P4 engine state), or None."""
    r = conn.execute("SELECT lots_md5 FROM fifo_run WHERE chain_id=%s ORDER BY id DESC LIMIT 1", (chain,)).fetchone()
    return r[0] if r else None

def engine_state(replay, stored):
    differs = stored is not None and stored != replay
    return {"replay_engine_md5": replay, "stored_engine_md5": stored, "stored_differs_from_replay": differs,
            "warning": (f"stored fifo_run engine md5 {stored} differs from the replay {replay}: the stored P4 tables are stale "
                        "(not rebuilt); the report uses the replay") if differs else None}

def engine_gate_error(chain, as_of, replay, expected=None):
    """None if the replay may be written; else the reason. expected: explicit EXP_ENGINE_MD5; else the canonical value for the gated
    chain and block; other chains / blocks have no baseline and are not gated."""
    exp = expected or (CANONICAL_ENGINE_MD5.get(chain) if CANONICAL_GATE_BLOCK.get(chain) == as_of else None)
    if exp and replay != exp: return f"replay engine md5 {replay} != EXP_ENGINE_MD5 {exp} (chain {chain}, block {as_of}); nothing written"
    return None
SUM_TOL = Decimal("1e-30")   # 50-digit Decimal context: per-asset then total summation can differ in the last digit (cf. p4.INCOME_LINES_TOL)
VARIANTS = ("all", "excl_low")
NFT_CATEGORIES = ("gotchis_and_portals", "wearables", "parcels", "installations", "tiles", "forge_items", "other_nfts")
# user-facing / md labels of the category keys (architect, 2026-12-07: the key gotchis_and_portals stays; its label is 'Gotchis and portals')
NFT_CATEGORY_LABELS = {"gotchis_and_portals": "Gotchis and portals", "wearables": "Wearables", "parcels": "Parcels",
                       "installations": "Installations", "tiles": "Tiles", "forge_items": "Forge items", "other_nfts": "Other NFTs"}
# labels of expenses_by_kind (architect, 2026-12-07): the fee kind is gas with no trade leg; spend is DESIGN §9 r9
EXPENSE_KIND_LABELS = {"fee": "Gas with no trade", "spend": "Spends"}

class ExcludeNft:
    """D3 (user_default, 2026-11-22): every NFT is left out of unrealized PnL and counted; no NFT mark of any kind."""
    name = "exclude_all_nfts_d3"
    def __call__(self, asset, block, lot=None): return None

def nft_category(chain, contract, standard):
    """Category of an NFT asset by contract. Gotchis and portals share the Aavegotchi Diamond ERC721 (the DB does not tell them apart)."""
    g = GV.get(chain, {}); c = (contract or "").lower()
    wear = {WEARABLES.get(chain, {}).get("canonical"), *WEARABLES.get(chain, {}).get("aliases", [])}
    if c == g.get("aavegotchi") and standard == "erc721": return "gotchis_and_portals"
    if c in wear and standard == "erc1155": return "wearables"
    if c == g.get("realm"): return "parcels"
    if c == g.get("installation"): return "installations"
    if c == g.get("tile"): return "tiles"
    if c == "0x50af2d63b839aa32b4166fd1cb247129b715186c": return "forge_items"   # Forge (config.MIGRATION_REMINT)
    return "other_nfts"

def asset_group(standard): return "nfts" if standard in ("erc721", "erc1155") else ("tokens" if standard == "erc20" else "other")

def canonical(d): return json.dumps(d, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
def report_md5(d): return hashlib.md5(canonical({k: v for k, v in d.items() if k not in HASH_EXCLUDED}).encode()).hexdigest()
def _s(x): return fifo._s(x) if isinstance(x, Decimal) else x
def _D(x): return Decimal(0) if x is None else Decimal(x)
def basescan_tx(tx): return f"https://basescan.org/tx/{tx}"

def assert_no_floats(x, path="report"):
    if isinstance(x, float): raise TypeError(f"{path}: float in canonical report (Decimal values are strings)")
    if isinstance(x, dict):
        for k, v in x.items(): assert_no_floats(v, f"{path}.{k}")
    if isinstance(x, list):
        for i, v in enumerate(x): assert_no_floats(v, f"{path}[{i}]")

def zero_prices(x, path="report"):
    """Paths of every price field holding 0 (a price is never 0; unpriced is null)."""
    out = []
    if isinstance(x, dict):
        for k, v in x.items():
            p = f"{path}.{k}"
            if "price" in k and isinstance(v, str):
                try:
                    if Decimal(v) == 0: out.append(p)
                except Exception: pass
            out += zero_prices(v, p)
    elif isinstance(x, list):
        for i, v in enumerate(x): out += zero_prices(v, f"{path}[{i}]")
    return out

SUM_FIELDS = (("realized", "realized_usdc"), ("unrealized", "unrealized_usdc"), ("market_value", "market_value_usdc"), ("cost_basis", "open_basis_usdc"))
def sum_check(variant_rep):
    """Per-asset sums vs the variant totals: {field: |difference|} (strings) and ok (all within SUM_TOL)."""
    diffs = {}
    for f, t in SUM_FIELDS:
        s = sum((Decimal(v[f]) for v in variant_rep["by_asset"].values()), Decimal(0))
        diffs[t] = abs(s - Decimal(variant_rep[t]))
    return {"abs_diff": {k: _s(v) for k, v in diffs.items()}, "tolerance": _s(SUM_TOL), "ok": all(v <= SUM_TOL for v in diffs.values())}

def build(chain, as_of, st, pol, rows, assets, rep, g, ident, chk, meta):
    """Pure: engine state + report -> the canonical report dict (no DB, no network). assets: {asset_id str: (standard, contract, token_id, symbol)}."""
    ent = {e.id: e for e in rows}
    headline, totals, lines_net, by_variant, checks = {}, {}, {}, {}, {}
    income = Decimal(rep["income_usdc"]); expenses = Decimal(rep["expenses_usdc"])
    gas_exp = Decimal(g["gas_expense_usdc"])
    exp_by_kind = {}
    for d in st.disposals:
        if d.expense is not None: exp_by_kind[d.kind] = exp_by_kind.get(d.kind, Decimal(0)) + d.expense
    held = {}
    for l in st.lots:
        if l.qty > 0: held[l.asset] = held.get(l.asset, Decimal(0)) + l.qty
    for v in VARIANTS:
        r = rep[v]; R, U = Decimal(r["realized_usdc"]), Decimal(r["unrealized_usdc"])
        headline[v] = {"trading_realized_usdc": _s(R), "trading_unrealized_usdc": _s(U), "trading_total_usdc": _s(R + U)}
        lines_net[v] = _s(R + U + income - expenses)
        pl = sum(x["pending_lots"] for x in r["by_asset"].values()); pdisp = sum(x["pending_disposals"] for x in r["by_asset"].values())
        totals[v] = {"realized_usdc": r["realized_usdc"], "unrealized_usdc": r["unrealized_usdc"], "total_usdc": _s(R + U),
                     "market_value_usdc": r["market_value_usdc"], "open_basis_usdc": r["open_basis_usdc"],
                     "unmarked_lots": r["unmarked_lots"], "unmarked_nft_lots": r["unmarked_nft_lots"], "unpriced_disposals": r["unpriced_disposals"],
                     "low_excluded": r["low_excluded"], "pending_lots_open": pl, "pending_disposals": pdisp,
                     "counted_not_summed": "pending lots, unpriced disposals, unmarked lots and every NFT are counted, never summed"}
        out = []
        for a, x in sorted(r["by_asset"].items(), key=lambda kv: int(kv[0])):
            std, con, tid, sym = assets.get(a, (None, None, None, None))
            row = {"asset_id": int(a), "symbol": sym, "standard": std, "contract": con, "token_id": None if tid is None else str(tid),
                   "group": asset_group(std), "qty_held": _s(held.get(a, Decimal(0))), **{k: x[k] for k in sorted(x)}}
            if asset_group(std) == "nfts":
                # architect pre-review of PR #13 (2026-12-07): an NFT row carries null, not "0", for cost basis, market value and
                # unrealized; status says why. report.json only: snapshot_rows() reads fifo.report's by_asset, not this list.
                row["category"] = nft_category(chain, con, std)
                for k in NFT_NULL_FIELDS: row[k] = None
                row["status"] = ST_EXCLUDED_NFT
            else:
                row["status"] = None
            out.append(row)
        by_variant[v] = out
        checks[f"per_asset_sums_equal_totals_{v}"] = sum_check(r)
    # NFTs (D3): every open NFT lot is excluded and counted, per category (pending-basis lots included; they carry no value either)
    cats = {c: {"held": Decimal(0), "lots": 0, "pending_basis_lots": 0} for c in NFT_CATEGORIES}
    for l in st.lots:
        if l.qty <= 0 or not l.nft: continue
        std, con, _, _ = assets.get(l.asset, (None, None, None, None)); c = cats[nft_category(chain, con, std)]
        c["held"] += l.qty; c["lots"] += 1; c["pending_basis_lots"] += l.status == "pending"
    n_nft = sum((c["held"] for c in cats.values()), Decimal(0))
    nfts = {"line": NFT_LINE.format(n=_s(n_nft), b=as_of), "held": _s(n_nft), "lots": sum(c["lots"] for c in cats.values()),
            "by_category": {k: {"label": NFT_CATEGORY_LABELS[k], "held": _s(c["held"]), "lots": c["lots"], "pending_basis_lots": c["pending_basis_lots"]} for k, c in cats.items()},
            "ruling": "D3 (user_default, 2026-11-22): all NFTs excluded and counted"}
    ex = []
    for d in sorted((d for d in st.disposals if d.kind == "exit"), key=lambda d: d.id):
        e = ent.get(d.entry); lot = st.lot(d.lot)
        ex.append({"disposal_id": d.id, "lot_id": d.lot, "ledger_entry_id": d.entry, "block": d.block, "asset_id": int(lot.asset),
                   "tx_hash": e.tx if e else None, "basescan": basescan_tx(e.tx) if e else None, "qty": _s(d.qty), "lot_status": d.lot_status,
                   "basis_usdc": _s(d.cost) if d.cost is not None else None,
                   "display_mv_usdc": _s(d.display_mv) if d.display_mv is not None else None})
    exits = {"title": EXITS_TITLE, "note": EXITS_NOTE, "count": rep["exits"], "exits_pending": rep["exits_pending"],
             "exit_basis_usdc": rep["exit_basis_usdc"], "exit_display_mv_usdc": rep["exit_display_mv_usdc"], "rows": ex}
    checks["zero_price_fields"] = []   # filled below over the whole report
    by_kind_labels = {EXPENSE_KIND_LABELS.get(k, k): _s(v) for k, v in sorted(exp_by_kind.items())}
    kind_sum = sum(exp_by_kind.values(), Decimal(0))
    rep_residual = Decimal(chk["total"]["residual"])
    d = {"schema": "cryptopnl.report/p5.0", "owner": OWNER, "chain_id": chain, "as_of_block": as_of, **meta,
         "policy": pol.describe(), "policy_overrides": {"nft_mark": ExcludeNft.name},
         "engine": {"engine_md5": fifo.md5(st), "lots": len(st.lots), "disposals": len(st.disposals), "identity": ident},
         "headline": {"label": "Trading PnL (realized + unrealized)", **headline},
         "lines": {"income_usdc": _s(income), "income_label": "Income (DAO claim at FMV, rarity farming and other income, at FMV)",
                   "income_lines": p4._j(p4.income_lines(st, rows, rep["income_usdc"])), "income_unpriced_entries": rep["income_unpriced"],
                   "tradeless_gas_expense_usdc": g["gas_expense_usdc"], "tradeless_gas_expense_resolved_usdc": g["gas_expense_resolved_usdc"],
                   "expenses_usdc": rep["expenses_usdc"], "expenses_by_kind_usdc": {k: _s(v) for k, v in sorted(exp_by_kind.items())},
                   "expenses_by_kind_labels": by_kind_labels,
                   "net_incl_income_and_expenses_usdc": lines_net, "net_note": NET_NOTE},
         "totals": totals, "assets": by_variant, "nfts": nfts, "moved_out_not_sold": exits, "gas": g,
         "counts": {k: rep[k] for k in ("pending_lots_open", "pending_lots_total", "pending_disposals", "pending_reasons", "craft_lots",
                                         "craft_split_equal_fallbacks", "free_craft_lots", "excluded_rows")},
         "reconciliation": {"acceptance": chk["acceptance"], "identity_pass": chk["identity_pass"], "total_residual": p4._j(chk["total"]["residual"]),
                            "failures": p4._j(chk["failures"]), "tolerance_usdc": p4._j(chk["tolerance_usdc"])},
         "checks": checks, "disclaimer": DISCLAIMER}
    d = p4._j(d)
    d["checks"]["zero_price_fields"] = zero_prices(d)
    d["checks"]["display_mv_in_no_total"] = True
    # architect 2026-12-07: the report policy (D3) residual is printed as is and held to SUM_TOL; P4's exact residual-0 gate stays in p4_test
    d["checks"]["report_residual"] = {"total_residual": _s(rep_residual), "abs_total_residual": _s(abs(rep_residual)), "tolerance": _s(SUM_TOL),
                                      "ok": abs(rep_residual) <= SUM_TOL}
    d["checks"]["expenses_by_kind"] = {"sum_of_kinds_usdc": _s(kind_sum), "expenses_usdc": rep["expenses_usdc"],
                                       "fee_kind_usdc": _s(exp_by_kind.get("fee", Decimal(0))), "gas_expense_usdc": g["gas_expense_usdc"],
                                       "kinds_sum_equals_expenses": abs(kind_sum - expenses) <= SUM_TOL,
                                       "fee_kind_equals_gas_expense": abs(exp_by_kind.get("fee", Decimal(0)) - gas_exp) <= SUM_TOL,
                                       "other_kinds": sorted(k for k in exp_by_kind if k not in EXPENSE_KIND_LABELS)}   # by construction: totals come from fifo.report, which skips exits (pinned by tests)
    assert_no_floats(d)
    return d

def snapshot_rows(grp, as_of, rep):
    rows = []
    for v in VARIANTS:
        for a, x in rep[v]["by_asset"].items():
            rows.append((grp, int(a), as_of, v, x["qty"], x["cost_basis"], x["mark_price"], x["mark_source"], x["market_value"],
                         x["realized"], x["unrealized"], x["pending_lots"], x["pending_disposals"]))
    return sorted(rows, key=lambda r: (r[1], r[3]))

SNAP_COLS = ("qty", "cost_basis_usdc", "mark_price_usdc", "mark_source", "market_value_usdc", "realized_pnl_usdc", "unrealized_pnl_usdc",
             "pending_lots", "pending_disposals")
def snapshot_count(conn, chain):
    """(rows of this chain in pnl_snapshot, rows over all chains)."""
    r = conn.execute("SELECT count(*) FILTER (WHERE asset_id IN (SELECT id FROM asset WHERE chain_id=%s)), count(*) FROM pnl_snapshot", (chain,)).fetchone()
    conn.rollback(); return r

def engine_table_md5(conn, chain):
    m = p4.table_md5(conn, chain); conn.rollback(); return m

def upsert_snapshot(conn, chain, as_of, rows):
    """Idempotent upsert keyed by (wallet_group, asset_id, as_of_block, variant); a row whose values are equal is left alone, and
    rows of this chain/as_of/variant that are no longer produced are deleted. -> counts {inserted, updated, unchanged, deleted}."""
    keys = [(r[0], r[1], r[2], r[3]) for r in rows]
    ins = upd = 0
    with conn.cursor() as cur:
        for r in rows:
            cur.execute(f"""INSERT INTO pnl_snapshot(wallet_group, asset_id, as_of_block, variant, {', '.join(SNAP_COLS)})
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (wallet_group, asset_id, as_of_block, variant) DO UPDATE SET {', '.join(f'{c}=EXCLUDED.{c}' for c in SNAP_COLS)}
                WHERE ({', '.join(f'pnl_snapshot.{c}' for c in SNAP_COLS)}) IS DISTINCT FROM ({', '.join(f'EXCLUDED.{c}' for c in SNAP_COLS)})
                RETURNING (xmax = 0)""", r)
            got = cur.fetchone()
            if got is not None:
                if got[0]: ins += 1
                else: upd += 1
        stale = [k for k in cur.execute("""SELECT wallet_group, asset_id, as_of_block, variant FROM pnl_snapshot WHERE as_of_block=%s
            AND asset_id IN (SELECT id FROM asset WHERE chain_id=%s) AND variant = ANY(%s)""", (as_of, chain, list(VARIANTS))).fetchall()
                 if tuple(k) not in set(keys)]
        for k in stale: cur.execute("DELETE FROM pnl_snapshot WHERE wallet_group=%s AND asset_id=%s AND as_of_block=%s AND variant=%s", k)
    conn.commit()
    return {"inserted": ins, "updated": upd, "unchanged": len(rows) - ins - upd, "deleted": len(stale)}

SNAP_MD5 = """SELECT count(*), md5(string_agg(concat_ws('|', wallet_group, asset_id, as_of_block, variant, qty::text, cost_basis_usdc::text,
  mark_price_usdc::text, mark_source, market_value_usdc::text, realized_pnl_usdc::text, unrealized_pnl_usdc::text, pending_lots, pending_disposals),
  ',' ORDER BY asset_id, variant)) FROM pnl_snapshot WHERE as_of_block=%s AND asset_id IN (SELECT id FROM asset WHERE chain_id=%s)"""
def snapshot_md5(conn, chain, as_of):
    n, m = conn.execute(SNAP_MD5, (as_of, chain)).fetchone(); conn.rollback(); return n, m

def compute(conn, chain, as_of=None, overrides=()):
    """All reads in one READ ONLY transaction (rolled back). -> (report dict, snapshot rows). The P5.1 citation data (ledger_entry ts /
    price_id / price_flag, p3_mark at as_of) is read in the same transaction and stored in the report dict (lots, disposals, asset_marks)."""
    conn.rollback()
    conn.execute("SET TRANSACTION READ ONLY")
    try:
        ro = conn.execute("SHOW transaction_read_only").fetchone()[0]
        if ro != "on": raise RuntimeError(f"report transaction is not read-only (transaction_read_only={ro})")
        cfg = p4.load_config(overrides); rows = p4.load_rows(conn, chain, cfg); marks = p4.Marks(rows)
        as_of, set_by = p4.as_of_rule(cfg, rows, as_of)
        fm = p4.AsOfMarks(conn, chain, as_of) if cfg.get("mark") == "p3_mark_at_as_of" else None
        pol = p4.policy(cfg, marks, p4.Recipes(conn, chain), fm)
        pol = fifo.Policy(**{**{k: getattr(pol, k) for k in ("fee", "fee_without_trade", "fee_split", "deposit", "withdrawal", "internal_transfer",
                                                            "mark", "queue_split", "recipe", "shortfall")}, "nft_mark": ExcludeNft()})
        upto = [e for e in rows if e.block <= as_of]
        st = fifo.run(upto, pol); rep = fifo.report(st, pol, as_of); g = fifo.gas(st); ident = fifo.identity(st)
        L = reconcile.ledger_side(upto, pol.mark, pol.nft_mark, as_of, pol.recipe, cfg)
        chk = reconcile.check(rep, g, L, p4.engine_qty(st))
        assets = {str(i): (std, con, tid, sym) for i, std, con, tid, sym in conn.execute(
            "SELECT id, standard, CASE WHEN contract IS NULL THEN NULL ELSE '0x'||encode(contract,'hex') END, token_id, symbol FROM asset WHERE chain_id=%s", (chain,))}
        entry_citations = {}
        for eid, ts, pid, flag, category, aid in conn.execute("""SELECT l.id, coalesce(l.ts, b.ts), l.price_id, l.price_flag, l.category, l.asset_id
                FROM ledger_entry l LEFT JOIN block b ON b.chain_id=l.chain_id AND b.number=l.block_number
                WHERE l.chain_id=%s ORDER BY l.id""", (chain,)):
            entry_citations[eid] = {"ts": ts, "price_id": pid, "flag": flag, "category": category, "asset_id": aid}
        mark_citations = {}
        for aid, status, px, src, label, pid, reason in conn.execute("""SELECT asset_id, status, price_usdc, source,
                confidence_label, price_id, reason FROM p3_mark WHERE chain_id=%s AND as_of_block=%s ORDER BY asset_id""", (chain, as_of)):
            mark_citations[str(aid)] = {"status": status, "price": None if px is None else Decimal(px), "source": src,
                                         "confidence_label": label, "price_id": pid, "reason": reason}
        citation = {"entries": entry_citations, "marks": mark_citations, "block_time": None}
        bt = conn.execute("SELECT ts FROM block WHERE chain_id=%s AND number=%s", (chain, as_of)).fetchone() \
            or conn.execute("SELECT max(ts) FROM ledger_entry WHERE chain_id=%s AND block_number=%s", (chain, as_of)).fetchone()
        ro_end = conn.execute("SHOW transaction_read_only").fetchone()[0]
        stored = stored_engine_md5(conn, chain)
    finally:
        conn.rollback()
    grp = next((l.group for l in st.lots), f"chain:{chain}")
    meta = {"wallet_group": grp, "as_of_set_by": set_by,
            "as_of_block_time_utc": bt[0].astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if bt and bt[0] else None,
            "ledger_rows": len(rows), "ledger_rows_at_or_before_as_of": len(upto), "rows_after_as_of": len(rows) - len(upto)}
    citation["block_time"] = bt[0] if bt and bt[0] else None
    d = build(chain, as_of, st, pol, upto, assets, rep, g, ident, chk, meta)
    d["checks"]["read_only_transaction"] = {"transaction_read_only_at_start": ro, "transaction_read_only_at_end": ro_end}
    d["engine_state"] = engine_state(d["engine"]["engine_md5"], stored)
    lots, disps, marks = citations(chain, as_of, st, upto, assets, citation)
    d["lots"], d["disposals"], d["asset_marks"] = lots, disps, marks
    unmarked_fungible_nulls(d, st)
    return d, snapshot_rows(grp, as_of, rep)

def human_lines(d):
    """The printed copy (P5.1 adds report.md). user_default only; the NFT line and the footer are always printed."""
    out = [f"cryptoPnL report for {OWNER}: chain {d['chain_id']}, block {d['as_of_block']} ({d['as_of_block_time_utc']} UTC)"]
    for v in VARIANTS:
        h = d["headline"][v]
        out.append(f"[{v}] Trading PnL (realized + unrealized): {h['trading_total_usdc']} USDC = realized {h['trading_realized_usdc']} + unrealized {h['trading_unrealized_usdc']}")
    L = d["lines"]
    out.append(f"Income (DAO claim at FMV and other income): {L['income_usdc']} USDC")
    bk = L["expenses_by_kind_labels"]
    out.append(f"Gas with no trade: {bk.get('Gas with no trade', '0')} USDC")
    out.append(f"Spends: {bk.get('Spends', '0')} USDC")
    for k in sorted(set(bk) - {"Gas with no trade", "Spends"}): out.append(f"Other expense ({k}): {bk[k]} USDC")
    out.append(f"All expenses: {L['expenses_usdc']} USDC")
    for v in VARIANTS: out.append(f"[{v}] Net incl. income and expenses: {L['net_incl_income_and_expenses_usdc'][v]} USDC")
    for v in VARIANTS:
        t = d["totals"][v]
        if "excluded_open_basis_usdc" not in t: continue   # a report dict built without citations (build() alone)
        for reason in EXCL_REASONS:   # one line per reason, fixed order (ruling at 2cd2daf)
            x = t["excluded_open_basis_usdc"][reason]
            names = ", ".join(f"{y['symbol']} (asset {y['asset_id']})" for y in x["assets"]) or "none"
            out.append(f"[{v}] Excluded open basis, {reason} (not in open basis): {x['basis_usdc']} USDC, {x['count']} assets: {names}")
    out.append(d["nfts"]["line"])
    out.append("  " + ", ".join(f"{x['label']}: {x['held']}" for k in NFT_CATEGORIES for x in [d["nfts"]["by_category"][k]]))   # fixed category order: report.json is stored with sorted keys (pure render)
    m = d["moved_out_not_sold"]
    out.append(f"{m['title']}: {m['count']} exits ({m['exits_pending']} pending), basis {m['exit_basis_usdc']} USDC, display value {m['exit_display_mv_usdc']} USDC. {m['note']}")
    out.append(d["disclaimer"])
    return out

def run(conn, chain, as_of, out_dir=None, write_snapshot=True, overrides=(), expected_engine_md5=None):
    d, rows = compute(conn, chain, as_of, overrides)
    d["report_md5"] = report_md5(d)
    d["generated_at"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    err = engine_gate_error(chain, d["as_of_block"], d["engine"]["engine_md5"], expected_engine_md5)
    if err: raise EngineMismatch(err)   # before the first write: no report.json, no pnl_snapshot
    files = None
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "report.json"), "w") as f: f.write(json.dumps(d, indent=1, sort_keys=True) + "\n")
        from .report_files import write_files
        files = write_files(out_dir, d)   # pure render from the report dict (= report.json)
    up = upsert_snapshot(conn, chain, d["as_of_block"], rows) if write_snapshot else None
    n, sm = snapshot_md5(conn, chain, d["as_of_block"])
    c = d["checks"]
    summary = {"report_md5": d["report_md5"], "as_of_block": d["as_of_block"], "engine_md5": d["engine"]["engine_md5"],
               "total_residual": d["reconciliation"]["total_residual"], "expenses_by_kind": c["expenses_by_kind"], "pnl_snapshot_rows_produced": len(rows), "pnl_snapshot_rows": n,
               "pnl_snapshot_md5": sm, "upsert": up, "read_only": c["read_only_transaction"], "zero_price_fields": len(c["zero_price_fields"]),
               "per_asset_sums_ok": {v: c[f"per_asset_sums_equal_totals_{v}"]["ok"] for v in VARIANTS},
               "engine_lots": d["engine"]["lots"], "engine_disposals": d["engine"]["disposals"]}
    if files:
        summary.update({"assets_csv_md5": files["assets.csv"], "rows_csv_md5": files["rows.csv"], "report_md_md5": files["report.md"]})
    return d, summary


# ---------- P5.1 citations (architect pre-review of PR #13, 2026-12-07): lots[] and disposals[] inside report.json ----------
NFT_NULL_FIELDS = ("cost_basis", "market_value", "unrealized")
ST_EXCLUDED_NFT = "excluded: NFT (D3)"
ST_EXIT = "exit: no cost basis by rule"
NA_TRADE = "n/a: trade price, see ledger_entry_id {n}"
NA_MARK = "n/a: mark at as_of block"
GROUP_LABELS = {"tokens": "Tokens", "nfts": "NFTs", "other": "Other (ETH for gas)"}

def _utc_iso(ts):
    if ts is None: return None
    if ts.tzinfo is None: ts = ts.replace(datetime.timezone.utc)
    return ts.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def asset_symbol(chain, sym, std, contract, token_id, aid):
    """Display symbol: asset.symbol, else config.TOKENS by contract, else ETH (native); NFT token ids appended; fallback 'asset <id>'."""
    from .config import TOKENS
    if not sym and std == "erc20": sym = TOKENS.get(chain, {}).get((contract or "").lower(), (None,))[0]
    if not sym and std == "native": sym = "ETH"
    sym = sym or f"asset {aid}"
    if std in ("erc721", "erc1155") and token_id is not None: sym = f"{sym} #{token_id}"
    return sym

def _price_citation(chain, e, meta, pending_reason, basis_source):
    """The price recorded on the row's own ledger entry. price_usdc is numeric (string) or null; when null, price_status says why."""
    eid = e.id if e is not None else None
    price = e.price if e is not None else None
    source = e.price_source if e is not None else None
    label = e.label if e is not None else None
    flag = meta.get("flag") or (e.flag if e is not None else None)
    pid = meta.get("price_id")
    if price is None:
        reason = flag or pending_reason or meta.get("category") or (e.category if e is not None else None) or "no price recorded"
        return {"price_usdc": None, "price_status": f"unpriced: {reason}", "price_source": basis_source or None, "price_id": None,
                "confidence_label": label, "flag": flag}
    if pid is None and source == "trade": pid = NA_TRADE.format(n=eid)
    return {"price_usdc": _s(price), "price_status": None, "price_source": source, "price_id": pid, "confidence_label": label, "flag": flag}

def _cite(chain, e, meta):
    tx = e.tx if e is not None else None
    return {"chain_id": chain, "tx_hash": tx, "log_index": e.log_index if e is not None else None, "block": e.block if e is not None else None,
            "block_time_utc": _utc_iso(meta.get("ts")), "ledger_entry_id": e.id if e is not None else None,
            "basescan": basescan_tx(tx) if tx else None}

def _asset_desc(chain, assets, aid):
    std, con, tid, sym = assets.get(str(aid), (None, None, None, None))
    g = asset_group(std)
    return {"asset_id": int(aid), "symbol": asset_symbol(chain, sym, std, con, tid, aid), "standard": std, "contract": con,
            "token_id": None if tid is None else str(tid), "group": g, "group_label": GROUP_LABELS[g]}

def citations(chain, as_of, st, rows, assets, cit):
    """Pure: -> (lots[], disposals[], asset_marks{}). cit = {"entries": {id: {ts, price_id, flag, category}}, "marks": {asset: p3_mark row}}."""
    ent = {e.id: e for e in rows}
    lots = []
    for l in sorted(st.lots, key=lambda l: l.id):
        e = ent.get(l.open_entry); meta = cit["entries"].get(l.open_entry, {})
        basis_status = None
        if l.basis is None:
            basis_status = f"unpriced: {l.pending_reason or meta.get('flag') or 'no basis recorded'}"
        lots.append({"lot_id": l.id, **_asset_desc(chain, assets, l.asset), **_cite(chain, e, meta),
                     "kind": l.kind, "status": l.status, "qty_opened": _s(l.qty_open), "qty_remaining": _s(l.qty),
                     "basis_usdc": _s(l.basis) if l.basis is not None else None, "basis_status": basis_status,
                     "basis_remaining_usdc": _s(l.remaining_basis()) if l.basis is not None else None,
                     **_price_citation(chain, e, meta, l.pending_reason, l.source)})
    disps = []
    for x in sorted(st.disposals, key=lambda x: x.id):
        lot = st.lot(x.lot); e = ent.get(x.entry); meta = cit["entries"].get(x.entry, {})
        exit_ = x.kind == "exit"
        proceeds_status = None
        if x.proceeds is None:
            proceeds_status = ST_EXIT if exit_ else "unpriced: " + (meta.get("flag") or ("pending lot" if x.lot_status == "pending" else "no proceeds recorded"))
        cost_status = None
        if x.cost is None:
            cost_status = "unpriced: pending lot" if x.lot_status == "pending" else "unpriced: no basis recorded"
        realized = x.realized
        realized_status = None
        if realized is None:
            realized_status = ST_EXIT if exit_ else ("unpriced: pending lot" if x.lot_status == "pending" else "unpriced: proceeds or cost missing")
        dmv_status = None
        if not exit_: dmv_status = "n/a: not an exit"
        elif x.display_mv is None: dmv_status = "unpriced: no display value"
        disps.append({"disposal_id": x.id, "lot_id": x.lot, **_asset_desc(chain, assets, lot.asset), **_cite(chain, e, meta),
                      "kind": x.kind, "lot_status": x.lot_status, "qty": _s(x.qty),
                      "proceeds_usdc": _s(x.proceeds) if x.proceeds is not None else None, "proceeds_status": proceeds_status,
                      "cost_usdc": _s(x.cost) if x.cost is not None else None, "cost_status": cost_status,
                      "realized_usdc": _s(realized) if realized is not None else None, "realized_status": realized_status,
                      "display_mv_usdc": _s(x.display_mv) if (exit_ and x.display_mv is not None) else None, "display_mv_status": dmv_status,
                      **_price_citation(chain, e, meta, None, None)})
    marks = {}
    for aid, m in cit["marks"].items():
        marks[str(aid)] = {"status": m["status"], "price_usdc": _s(m["price"]) if m["price"] is not None else None, "source": m["source"],
                           "confidence_label": m["confidence_label"], "price_id": m["price_id"], "reason": m["reason"]}
    return lots, disps, marks


EXCL_REASONS = ("unmarked", "low_confidence")   # reasons of excluded_open_basis_usdc (ruling on PR #13 at 2cd2daf)

def p3_mark_citation(d, aid):
    """The citation string of the p3_mark row at as_of, as fifo writes it in mark_source: 'p3_mark:<source>@<as_of>'."""
    m = d["asset_marks"].get(str(aid))
    return f"p3_mark:{m['source']}@{d['as_of_block']}" if m and m.get("source") else None

def unmarked_fungible_nulls(d, st):
    """Architect ruling on PR #13 at 2ada881 (2026-12-07), item 3: a fungible asset with no valid p3_mark at as_of (e.g.
    'unpriced: swap_scan_gap') carries null market_value and null unrealized in report.json (and so in assets.csv), not "0".
    cost_basis is null only when no open lot has a known basis; when open resolved lots have a ledger basis, cost_basis is their
    remaining basis (pending lots are counted, never summed, as in fifo.report). report.json only: snapshot_rows() reads
    fifo.report's by_asset, so pnl_snapshot keeps 0.
    Architect ruling on PR #13 at 2cd2daf (2026-12-07), items 1-2: in [excl_low], a fungible row whose mark was dropped for low
    confidence (the p3_mark row is priced with confidence_label 'low'; [all] shows the mark, [excl_low] does not) carries null
    market_value, unrealized and mark_price, status 'excluded: low_confidence (<source of the p3_mark row>)', and mark_source
    citing the p3_mark row. cost_basis keeps the real ledger value. [all] is unchanged."""
    known = {}
    for l in st.lots:
        if l.qty <= 0 or l.status == "pending" or l.nft or l.basis is None: continue
        known[str(l.asset)] = known.get(str(l.asset), Decimal(0)) + l.remaining_basis()
    all_rows = {str(r["asset_id"]): r for r in d["assets"]["all"]}
    for v in VARIANTS:
        for row in d["assets"][v]:
            aid = str(row["asset_id"])
            if row["group"] == "nfts": continue
            m = d["asset_marks"].get(aid)
            unmarked = int(row.get("unmarked_lots") or 0) > 0 and (m is None or m["status"] != "priced")
            if unmarked:
                row["market_value"] = None
                row["unrealized"] = None
                row["cost_basis"] = _s(known[aid]) if aid in known else None
                row["status"] = "unpriced: " + ((m or {}).get("reason") or "no valid mark")
                continue
            a = all_rows.get(aid)
            low = (v == "excl_low" and m is not None and m["status"] == "priced" and m.get("confidence_label") == fifo.LOW
                   and row.get("mark_price") is None and a is not None and a.get("mark_price") is not None)
            if low:
                row["market_value"] = None
                row["unrealized"] = None
                row["mark_price"] = None
                row["mark_source"] = p3_mark_citation(d, aid) or a.get("mark_source")
                row["cost_basis"] = _s(known[aid]) if aid in known else None
                row["status"] = f"excluded: low_confidence ({m.get('source') or m.get('reason') or 'no source recorded'})"
    excluded_totals(d)

def excluded_reason(status):
    """'unmarked' | 'low_confidence' | None for an asset-row status."""
    s = status or ""
    if s.startswith("unpriced:"): return "unmarked"
    if s.startswith("excluded: low_confidence ("): return "low_confidence"
    return None

def excluded_totals(d):
    """Architect ruling on PR #13 at 2cd2daf (2026-12-07), item 3 (replaces unmarked_open_basis_usdc / unmarked_count /
    unmarked_assets of the ruling at fb92412): totals[v].excluded_open_basis_usdc = {"unmarked": {...}, "low_confidence": {...}},
    each with basis_usdc (the known ledger basis shown on those asset rows, which open_basis_usdc leaves out), count and assets
    [{asset_id, symbol}] sorted by asset id. report.json only; pnl_snapshot is not touched."""
    for v in VARIANTS:
        out = {}
        for reason in EXCL_REASONS:
            rows = sorted((r for r in d["assets"][v] if r["group"] != "nfts" and excluded_reason(r.get("status")) == reason),
                          key=lambda r: int(r["asset_id"]))
            out[reason] = {"basis_usdc": _s(sum((Decimal(r["cost_basis"]) for r in rows if r["cost_basis"] is not None), Decimal(0))),
                           "count": len(rows),
                           "assets": [{"asset_id": r["asset_id"], "symbol": asset_symbol(d["chain_id"], r.get("symbol"), r.get("standard"),
                                                                                        r.get("contract"), r.get("token_id"), r["asset_id"])}
                                      for r in rows]}
        d["totals"][v]["excluded_open_basis_usdc"] = out
