#!/bin/zsh
# Run alaka commands against the PRODUCTION database without ever copying the connection string again.
# The Neon DIRECT string lives in your macOS Keychain (service "alaka-neon-direct"), stored once with `setup`.
# Run it in the macOS Terminal app, not through the chat box.
#
#   scripts/prod.sh setup                      store (or replace) the string, once
#   scripts/prod.sh upgrade                    apply database migrations to production (asks first)
#   scripts/prod.sh users                      list people (read only)
#   scripts/prod.sh user-add EMAIL "NAME"      invite a person (asks first)
#   scripts/prod.sh backup-role                create the READ-ONLY login for nightly backups; its URL goes to the clipboard (asks first)
#   scripts/prod.sh probe                      the stranger probe against https://alaka.hariharan.uk
#   scripts/prod.sh run <alaka arguments...>   anything else, e.g. `run user list`   (asks first)
#
# The string is passed to the command through the environment only, never printed, never put in a file, and forgotten
# when the command ends. The test suite is never pointed at it (it WIPES its target; use a scratch database for that).
SELF="${0:A}"   # in zsh, $0 inside a function is the function name, so keep the path now
SERVICE="alaka-neon-direct"
SITE="https://alaka.hariharan.uk"
cd "$(dirname "$0")/.." || exit 1

usage() { sed -n '2,14p' "$SELF" | sed 's/^# \{0,1\}//'; exit 2; }

fetch() {
  command -v security >/dev/null || { echo "This needs the macOS Keychain (the 'security' tool)." >&2; exit 1; }
  local u; u="$(security find-generic-password -a "$USER" -s "$SERVICE" -w 2>/dev/null)" ||
    { echo "Nothing stored yet. Run:  scripts/prod.sh setup" >&2; exit 1; }
  case "$u" in postgres://*|postgresql://*) ;; *) echo "The stored value does not look like a Postgres URL. Run:  scripts/prod.sh setup" >&2; exit 1 ;; esac
  case "$u" in *-pooler*) echo "The stored string is the POOLED one. Migrations need the DIRECT string (no -pooler). Run:  scripts/prod.sh setup" >&2; exit 1 ;; esac
  print -r -- "$u"
}

confirm() {
  echo "This will run against PRODUCTION:  alaka $*"
  read -r "ans?Type 'prod' to continue: "
  [[ "$ans" == "prod" ]] || { echo "Cancelled."; exit 1; }
}

case "${1:-}" in
  setup)
    echo "Paste the Neon DIRECT connection string when asked for the password (it is hidden). Copy it from the Neon dashboard first."
    security add-generic-password -U -a "$USER" -s "$SERVICE" -w || exit 1
    echo "Stored in your Keychain as '$SERVICE'. Checking the shape (no value shown):"
    fetch >/dev/null && echo "OK" ;;
  upgrade)
    shift; confirm db upgrade
    ALAKA_DATABASE_URL="$(fetch)" || exit 1; export ALAKA_DATABASE_URL
    uv run alaka db upgrade env:ALAKA_DATABASE_URL ;;
  users)
    ALAKA_DATABASE_URL="$(fetch)" || exit 1; export ALAKA_DATABASE_URL
    uv run alaka user list ;;
  user-add)
    [[ $# -eq 3 ]] || usage
    confirm user add "$2" "$3"
    ALAKA_DATABASE_URL="$(fetch)" || exit 1; export ALAKA_DATABASE_URL
    uv run alaka user add "$2" "$3" ;;
  backup-role)
    confirm backup make-role
    ALAKA_DATABASE_URL="$(fetch)" || exit 1; export ALAKA_DATABASE_URL
    uv run alaka backup make-role --database env:ALAKA_DATABASE_URL --clipboard ;;
  probe)
    uv run alaka staging probe "$SITE" --app-auth ;;
  run)
    shift; [[ $# -gt 0 ]] || usage
    confirm "$@"
    ALAKA_DATABASE_URL="$(fetch)" || exit 1; export ALAKA_DATABASE_URL
    uv run alaka "$@" ;;
  *) usage ;;
esac
