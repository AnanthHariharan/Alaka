# alakā

<img src="web/public/icons/icon-192.png" alt="Alakā app icon" width="72" height="72">

Alakā is a personal finance dashboard for tracking spending, cash flow, and net worth in one place.

- Sync accounts through Plaid or record balances manually.
- Review transaction categories, set monthly budgets, and spot recurring or unusual charges.
- Ask an optional Claude-powered assistant about your finances. Suggested changes require your approval.

## Try it locally

You'll need Python 3.12, [uv](https://docs.astral.sh/uv/), and Node.js 24. The demo uses fictional transactions in a temporary SQLite database and needs no API keys.

```sh
uv sync
(cd web && npm ci && VITE_AUTH=dev npm run build)

demo_dir="$(mktemp -d)"
uv run python scripts/demo_db.py "$demo_dir/alaka-demo.db"
ALAKA_ENV=local ALAKA_AUTH=dev ALAKA_USER_EMAIL=demo@example.com \
  ALAKA_PLAID_ENV=sandbox ALAKA_DATABASE_URL="sqlite:///$demo_dir/alaka-demo.db" \
  uv run alaka serve
```

Open [http://127.0.0.1:8000/overview](http://127.0.0.1:8000/overview).

## Development

The backend uses Python and FastAPI. The frontend uses React and TypeScript. Run backend tests with `uv run pytest` and frontend tests with `npm --prefix web test`.
