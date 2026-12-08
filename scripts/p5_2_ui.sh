#!/usr/bin/env bash
# On-demand launcher for the P5.2 read-only UI. Password comes from abra by name and is never printed or put in the DSN.
# Where it can run today: file mode anywhere; DB mode only where the Tailscale path to omarchywin:5442 is open and the
# `cryptopnl_ledger_ro` read-only role and its abra secret exist.
set -euo pipefail

SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
ROOT_DIR=$(cd "$SCRIPT_DIR/.." && pwd)
SCRIPT_PATH="$SCRIPT_DIR/$(basename "$0")"
PYTHON="$ROOT_DIR/.venv/bin/python"
export PYTHONPATH="$ROOT_DIR${PYTHONPATH:+:$PYTHONPATH}"
ABRA=${ABRA:-$(command -v abra || echo "$HOME/.local/bin/abra")}
ABRA_PROJECT=cryptoPnL
KEY=CRYPTOPNL_LEDGER_PG_RO_PASSWORD
FROM_ABRA=0
HOST=127.0.0.1
PORT=8452
REPORT_JSON=
ARGS=()

if [ "${1:-}" = "--from-abra" ]; then
  FROM_ABRA=1
  shift
fi

while [ "$#" -gt 0 ]; do
  case "$1" in
    --host|--port|--report-json)
      [ "$#" -ge 2 ] || { echo "p5_2_ui: missing value for $1" >&2; exit 2; }
      option=$1
      value=$2
      ARGS+=("$option" "$value")
      case "$option" in
        --host) HOST=$value ;;
        --port) PORT=$value ;;
        --report-json) REPORT_JSON=$value ;;
      esac
      shift 2
      ;;
    *) echo "p5_2_ui: unknown argument $1" >&2; exit 2 ;;
  esac
done

[ -x "$PYTHON" ] || { echo "p5_2_ui: Python not found at $PYTHON" >&2; exit 2; }

if [ -n "$REPORT_JSON" ]; then
  [ "$FROM_ABRA" = 0 ] || { echo "p5_2_ui: --from-abra is only for DB mode" >&2; exit 2; }
  exec "$PYTHON" -m cryptopnl.ui "${ARGS[@]}"
fi

if [ "${CRYPTOPNL_LEDGER_PG_RO_USER+x}" = x ] && [ -z "$CRYPTOPNL_LEDGER_PG_RO_USER" ]; then
  echo "p5_2_ui: CRYPTOPNL_LEDGER_PG_RO_USER is set but empty; unset it or provide a role name" >&2
  exit 2
fi
U=${CRYPTOPNL_LEDGER_PG_RO_USER:-cryptopnl_ledger_ro}
H=${CRYPTOPNL_UI_PG_HOST:-100.72.80.69}
P=${CRYPTOPNL_UI_PG_PORT:-5442}
DB=${CRYPTOPNL_UI_PG_DB:-cryptopnl_p41_base}

if [ "$FROM_ABRA" = 1 ]; then
  PGPASSWORD=${CRYPTOPNL_LEDGER_PG_RO_PASSWORD:-}
  unset CRYPTOPNL_LEDGER_PG_RO_PASSWORD
  [ -n "$PGPASSWORD" ] || { echo "p5_2_ui: abra did not inject $KEY" >&2; exit 2; }
  export PGPASSWORD
  export CRYPTOPNL_DSN="host=$H port=$P dbname=$DB user=$U connect_timeout=10 sslmode=prefer options='-c default_transaction_read_only=on'"
  exec "$PYTHON" -m cryptopnl.ui --host "$HOST" --port "$PORT"
fi

[ -x "$ABRA" ] || { echo "p5_2_ui: abra not found at $ABRA; $KEY must come from abra project $ABRA_PROJECT" >&2; exit 2; }
if "$ABRA" unlock-status 2>&1 | grep -qi locked; then
  echo "p5_2_ui: abra is locked; $KEY (abra project $ABRA_PROJECT) is needed. Not unlocking; stop." >&2
  exit 2
fi
"$ABRA" ls "$ABRA_PROJECT" 2>/dev/null | grep -qw -- "$KEY" \
  || { echo "p5_2_ui: $KEY missing in abra project $ABRA_PROJECT; user_default: abra set $ABRA_PROJECT $KEY" >&2; exit 2; }
exec "$ABRA" run -p "$ABRA_PROJECT" -k "$KEY" -- "$SCRIPT_PATH" --from-abra "${ARGS[@]}"
