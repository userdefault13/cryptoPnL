"""P4.2 (architect nit, pricing.py seed): read-only, 0 RPC. Does seeding by price-order rank (Pricer.seed now) pick a different stored
point than the old rule (the highest price_point id) for any (asset, block)? Compares both choices over pricing.stored_points() and
counts the ledger rows priced from a point the new rule would not pick (ledger_entry.price_id).
Verdicts (P5.0, architect nit): 'no change' (no choice differs, exit 0); 'change, no ledger impact' (choices differ but
ledger_rows_on_a_changed_choice == 0, exit 0); 'CHANGE' (some ledger row is priced from a point the new rule would not pick, exit 1).
fallthrough_points: stored points with detail.skipped_pools[*].why == "error" (an earlier pool errored). The new rule skips them
(seed miss; the block is priced live or left unpriced, never 0); the old rule could still pick them (highest id).
seed_misses: Pricer.seed(stored_points).seed_misses (one per fallthrough point). Known P3 GHST candidate blocks: 42297928, 43748241.
Nothing is written: the session is read-only and rolled back.
  scripts/with_ledger_pg.sh env CRYPTOPNL_DSN="dbname=cryptopnl_p41_base" .venv/bin/python scripts/p4_2_seed_rank_check.py 8453 [--out PATH]"""
import collections, json, sys
NO_CHANGE, NO_IMPACT, CHANGE = "no change", "change, no ledger impact", "CHANGE"
def verdict(choice_changed, ledger_rows):
    if not choice_changed: return NO_CHANGE
    return CHANGE if ledger_rows > 0 else NO_IMPACT
def exit_code(v): return 1 if v == CHANGE else 0
sys.path.insert(0, __import__("os").path.join(__import__("os").path.dirname(__file__), ".."))
from cryptopnl import db, pricing

def check(conn, chain):
    pts = pricing.stored_points(conn, chain)          # ORDER BY price_point.id
    ids = [r[0] for r in conn.execute("SELECT p.id FROM price_point p WHERE p.chain_id=%s AND p.source <> 'trade' ORDER BY p.id", (chain,))]
    assert len(ids) == len(pts)
    pr = pricing.Pricer(chain, None); pr.seed(pts)   # counters: fallthrough_points, seed_misses
    old, new = {}, {}
    for pid, (c, b, p) in zip(ids, pts):
        k = (pr.weth if c is None else c.lower(), b); old[k] = (pid, p)          # old rule: the last (highest id) wins, including fallthrough
        if pricing.is_fallthrough(p):
            continue                                                            # new rule: skip; counted in pr.seed_misses
        r = pr.seed_rank(k[0], p)
        if r is None: continue
        if k not in new or (r, pid) < new[k][0]: new[k] = ((r, pid), pid, p)
    n = collections.Counter((pr.weth if c is None else c.lower(), b) for c, b, _ in pts); multi = sum(1 for v in n.values() if v > 1)
    def side(pid, p):
        return None if p is None else {"id": pid, "source": p.source, "price": str(p.price)}
    diff = []
    for k in sorted(old):
        o_pid, o_p = old[k]
        n_pid, n_p = (new[k][1], new[k][2]) if k in new else (None, None)
        if o_pid != n_pid:
            diff.append({"asset": k[0], "block": k[1], "old": side(o_pid, o_p), "new": side(n_pid, n_p)})
    moved = [d["old"]["id"] for d in diff]
    rows = conn.execute("SELECT count(*) FROM ledger_entry WHERE chain_id=%s AND price_id = ANY(%s)", (chain, moved)).fetchone()[0] if moved else 0
    same_price = sum(1 for d in diff if d["new"] is not None and d["old"]["price"] == d["new"]["price"])
    return {"chain_id": chain, "stored_points": len(pts), "asset_blocks": len(old), "asset_blocks_with_several_points": multi,
            "fallthrough_points": pr.fallthrough_points, "seed_misses": pr.seed_misses,
            "choice_changed": len(diff), "choice_changed_same_price": same_price, "ledger_rows_on_a_changed_choice": rows,
            "verdict": verdict(len(diff), rows), "changes": diff}

def main(argv):
    chain = int(argv[0]); out = argv[argv.index("--out") + 1] if "--out" in argv else None
    conn = db.connect(); conn.execute("SET TRANSACTION READ ONLY")
    try: r = check(conn, chain)
    finally: conn.rollback()
    s = json.dumps(r, indent=1, sort_keys=True) + "\n"
    if out: open(out, "w").write(s)
    print(json.dumps({k: v for k, v in r.items() if k != "changes"}))
    return exit_code(r["verdict"])

if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
