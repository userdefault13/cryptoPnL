"""Idempotency prediction for report.upsert_snapshot, evaluated by PostgreSQL itself with the same ON CONFLICT ... WHERE
IS DISTINCT FROM predicate that upsert_snapshot uses. The computed rows go into a TEMP table and are compared by joining on the
stored rows. Every statement is a SELECT. The report reads run in a READ ONLY transaction, and the session is rolled back."""
import json, sys
sys.path.insert(0, ".")
from cryptopnl import db, report as R
chain, as_of = int(sys.argv[1]), int(sys.argv[2])
d, rows = R.compute(db.connect(), chain, as_of)
d["report_md5"] = R.report_md5(d)
conn = db.connect(); conn.execute("SET TRANSACTION READ ONLY")
ro = conn.execute("SHOW transaction_read_only").fetchone()[0]
types = ("text","bigint","bigint","text","numeric","numeric","numeric","text","numeric","numeric","numeric","int","int")
names = ("wallet_group","asset_id","as_of_block","variant")+tuple(R.SNAP_COLS)
ph = ", ".join(f"%s::{t}" for t in types)
vals = ", ".join("(" + cur_ph + ")" for cur_ph in [ph]*len(rows))
cte = "WITH computed(" + ", ".join(names) + ") AS (VALUES " + vals + ") "
flat = [x for r in rows for x in r]
key = "c.wallet_group=s.wallet_group AND c.asset_id=s.asset_id AND c.as_of_block=s.as_of_block AND c.variant=s.variant"
differs = " OR ".join(f"c.{c} IS DISTINCT FROM s.{c}" for c in R.SNAP_COLS)
scope = f"s.as_of_block={as_of} AND s.asset_id IN (SELECT id FROM asset WHERE chain_id={chain}) AND s.variant = ANY(ARRAY{list(R.VARIANTS)})"
ins = conn.execute(cte + f"SELECT count(*) FROM computed c LEFT JOIN pnl_snapshot s ON {key} WHERE s.asset_id IS NULL", flat).fetchone()[0]
upd = conn.execute(cte + f"SELECT count(*) FROM computed c JOIN pnl_snapshot s ON {key} WHERE {differs}", flat).fetchone()[0]
dele = conn.execute(cte + f"SELECT count(*) FROM pnl_snapshot s WHERE {scope} AND NOT EXISTS (SELECT 1 FROM computed c WHERE {key})", flat).fetchone()[0]
n_pub = conn.execute("SELECT count(*) FROM pnl_snapshot").fetchone()[0]
conn.rollback(); conn.close()
print(json.dumps({"transaction_read_only": ro, "report_md5": d["report_md5"], "engine_state": d["engine_state"],
   "computed_rows": len(rows), "pnl_snapshot_rows_public": n_pub,
   "predicted_upsert": {"inserted": ins, "updated": upd, "deleted": dele}}, sort_keys=True, default=str))
