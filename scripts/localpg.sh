#!/usr/bin/env bash
# Throwaway local Postgres 16 for testing (Homebrew). Data lives in data/pg (git-ignored), port 5433, localhost only,
# started and stopped by hand: it is NOT a login service.   usage: scripts/localpg.sh start|stop|status|reset
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="/opt/homebrew/opt/postgresql@16/bin:$PATH" LC_ALL=en_US.UTF-8   # postgres refuses to start without a valid locale
PORT=5433
case "${1:-}" in
  start)
    [ -d data/pg ] || initdb -D data/pg -U alaka --auth=trust -E UTF8 >/dev/null
    pg_ctl -D data/pg -o "-p $PORT -c listen_addresses=127.0.0.1 -c unix_socket_directories=$PWD/data" -l data/pg.log -w start
    for db in alaka_test; do createdb -h 127.0.0.1 -p $PORT -U alaka "$db" 2>/dev/null || true; done
    echo "ALAKA_TEST_DATABASE_URL=postgresql+psycopg://alaka@127.0.0.1:$PORT/alaka_test" ;;
  stop)   pg_ctl -D data/pg stop ;;
  status) pg_ctl -D data/pg status ;;
  reset)  pg_ctl -D data/pg stop 2>/dev/null || true; rm -rf data/pg data/pg.log; "$0" start ;;
  *) echo "usage: $0 start|stop|status|reset"; exit 2 ;;
esac
