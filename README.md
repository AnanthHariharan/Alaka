# alakā

<img src="web/public/icons/icon-192.png" alt="Alakā app icon" width="80" height="80">

Alakā is a personal finance ledger for tracking spending, cash flow, and net worth across connected and manually tracked accounts. Its transaction pipeline combines rules, structured model predictions, and a review inbox. An optional assistant can answer questions about the ledger and propose changes for you to approve.

**Live site** · [alaka.hariharan.uk](https://alaka.hariharan.uk)

## What it does

- Connect bank, credit card, and investment accounts through Plaid, or record balances manually.
- Track monthly budgets, cash flow, recurring charges, and net worth over time.
- Review uncertain classifications in the Inbox. Save a correction as a merchant rule to reuse it on future transactions.
- Ask about spending, subscriptions, unusual charges, or budget progress. The assistant can open the relevant screen, highlight a transaction, or show a proposed change.

## How the backend works

The React and TypeScript frontend calls a Python 3.12 and FastAPI API. SQLAlchemy handles persistence, Alembic manages schema migrations, and amounts are stored as integer cents. The backend supports SQLite for local development and PostgreSQL for hosted deployments.

### Bank sync and reconciliation

Plaid Link connects accounts. The sync runner pulls transaction changes incrementally using Plaid cursors and records balance snapshots. It also syncs investment and liability data where supported. Scheduled refreshes, CLI runs, and in-app refreshes share an expiring database lease that prevents overlapping runs. Each run records its status and processing results.

After ingestion, the refresh pipeline classifies new transactions and matches related entries such as transfers, credit card payments, refunds, and reimbursements. Those matches help keep movements between your own accounts out of spending totals.

### Transaction classification with Jev

The pipeline can carry forward a pending transaction's classification when it posts. It also uses account context and user-defined merchant rules to resolve decisions before calling Jev.

1. **Money movement.** For unresolved transactions, Jev chooses a flow type such as spending, income, transfer, or refund.
2. **Spending details.** For spending, Jev fills in the category where needed, evaluates tags such as travel and reimbursability, and scores unusualness. The pipeline asks Jev about subscriptions when local recurrence detection finds a candidate.
3. **Review.** Confidence thresholds determine whether to apply a label automatically, apply it with a flag, or send it to the Inbox. User corrections and merchant rules feed back into future classifications.

Jev is called through the TypeSafe Python SDK with typed choice, probability, and score responses. The client limits concurrency, retries transient failures, and caches answers by model, transaction context, and question specification. Failed classifications remain eligible for a later refresh.

### The Ask assistant

Ask uses Claude through the Anthropic SDK. FastAPI streams answers and tool activity to the browser. Read tools reuse the app's existing spending, cash-flow, net-worth, budget, and review services through the current user's scoped database session. Conversation state is stored per user, so an interaction can resume after the browser opens a page or highlights a transaction.

Changes go through a separate confirmation flow. The server validates a proposed action and shows a preview in the UI. Pressing **Apply** calls a server endpoint that rechecks ownership and executes the change through the same service used by the regular UI. Proposals expire and can be applied only once. The model's toolset can propose actions, while the apply endpoint is called by the UI.

See [the assistant architecture](docs/assistant.md) for the streaming protocol, browser actions, and confirmation flow.

## Authentication and data handling

Hosted sign-in uses Google through Supabase Auth. FastAPI verifies sign-in tokens and scopes reads and writes on user-owned records. Plaid access tokens are encrypted at rest with Fernet, and backup tooling supports age-encrypted database exports.

Jev receives transaction context needed for classification, including merchant, description, and amount. When Ask is enabled, Anthropic receives the question, conversation context, and relevant lookup results. See [authentication and user isolation](docs/multi-user.md) and [what Ask sends to Anthropic](docs/assistant.md#privacy-what-leaves-alakā).

## Repository guide

| Path | What lives there |
| --- | --- |
| [`alaka/api/`](alaka/api/) | FastAPI endpoints, authentication, and request scoping |
| [`alaka/plaid_io/`](alaka/plaid_io/) | Plaid Link, incremental sync, and refresh orchestration |
| [`alaka/classify/`](alaka/classify/) | Jev client, merchant rules, and confidence-based classification |
| [`alaka/flows/`](alaka/flows/) and [`alaka/insights/`](alaka/insights/) | Reconciliation, spending, cash flow, budgets, and net worth |
| [`alaka/agent/`](alaka/agent/) | Claude tool loop, browser actions, and confirmed writes |
| [`migrations/`](migrations/) | Alembic database migrations |
| [`web/`](web/) | React application and frontend tests |

## Development

Use Python 3.12 with [uv](https://docs.astral.sh/uv/) and Node.js 24 with npm. Run these commands from the repository root.

```sh
uv sync --locked
uv run pytest

npm --prefix web ci
npm --prefix web run typecheck
npm --prefix web test
npm --prefix web run build
```

Backend tests run on SQLite by default. Set `ALAKA_TEST_DATABASE_URL` to a dedicated PostgreSQL test database to exercise that backend as well. See [`config.yaml`](config.yaml) for classification thresholds, spending categories, and matching settings.

| Integration | Configuration |
| --- | --- |
| Persistence | `ALAKA_DATABASE_URL` selects the database. Run `uv run alaka db upgrade env:ALAKA_DATABASE_URL` to apply migrations. |
| Plaid | Use `ALAKA_PLAID_ENV=sandbox`, `PLAID_CLIENT_ID`, `PLAID_SECRET_SANDBOX`, and `FERNET_MASTER_KEY` for integration work. |
| Jev | Set `TYPESAFE_API_KEY`. The model and concurrency are configured in `config.yaml`. |
| Ask | Set `ANTHROPIC_API_KEY` to enable the assistant. |
| Hosted sign-in | Configure Supabase and Google OAuth, set `SUPABASE_URL` and `ALAKA_AUTH=supabase` on the server, and build with `VITE_AUTH=supabase`. See the [sign-in setup](docs/multi-user.md#browser-half-branch-auth-browser). |

For changes to classification, matching, or the assistant, include a regression test and describe the expected behavior in the pull request. Use synthetic transactions in fixtures and issue reports.

## License

An open-source license is pending. Bundled fonts include their own [license notices](alaka/api/static/fonts/).
