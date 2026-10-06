#!/bin/zsh
# Asks (hidden) for the production Fernet key and the alaka-prod DIRECT string, reports how many stored Plaid tokens
# the key can open (counts only), then forgets both. Run it in the macOS Terminal app, not through the chat box.
cd "$(dirname "$0")/.." || exit 1
read -rs "ALAKA_TARGET_FERNET_KEY?Production FERNET key (hidden, then Enter): "; echo
read -rs "PROD_DB_DIRECT?alaka-prod DIRECT string (hidden, then Enter): "; echo
echo "lengths: key ${#ALAKA_TARGET_FERNET_KEY} (expect 44), string ${#PROD_DB_DIRECT}"
export ALAKA_TARGET_FERNET_KEY PROD_DB_DIRECT
uv run alaka db check-tokens env:PROD_DB_DIRECT
unset ALAKA_TARGET_FERNET_KEY PROD_DB_DIRECT
