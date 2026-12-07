#!/usr/bin/env bash
# Read-only: per-table row count + md5 of the sorted row texts, for every base table in public, plus sequences. Usage: tablehashes.sh DB
DB=$1; Q() { docker exec cryptopnl-ledger-pg psql -U cryptopnl -d "$DB" -At -c "$1"; }
for t in $(Q "select table_name from information_schema.tables where table_schema='public' and table_type='BASE TABLE' order by 1"); do
  Q "select '$t' || '|rows=' || count(*) || '|md5=' || md5(coalesce(string_agg(x, ',' order by x), '')) from (select t::text x from \"$t\" t) s"
done
for s in $(Q "select sequence_name from information_schema.sequences where sequence_schema='public' order by 1"); do
  Q "select 'sequence $s' || '|last_value=' || last_value || '|is_called=' || is_called from \"$s\""
done
