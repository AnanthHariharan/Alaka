# The assistant (Ask)

**Ask** opens a side panel where you can ask about your own money in plain words: "How much did we spend eating out in
September?", "What subscriptions am I paying for?", "Anything unusual this month?". It looks the answer up in your
figures and writes it out, showing a short line for each lookup it made. It can also **show you** things: move the
page to Cash flow, mark one transaction there, or open one item in the Inbox ("Moved you to Cash flow").

It can also **suggest changes**, but it never makes them. A suggestion appears as a card showing exactly what would
change, before and after, and nothing happens unless you press **Apply**. The changes it can suggest are: confirming
an Inbox item, re-filing a transaction (optionally with a rule for that merchant), setting or removing a budget,
adding a manual account, recording a manual balance, and refreshing your banks. It cannot connect or reconnect banks,
manage people, or delete anything. For those it tells you where in the app to go.

## How it works

```
Browser: Ask panel ──POST /api/agent/chat──▶ FastAPI (sign-in + per-person scope, as every route)
          ◀── streamed events (text, lookups) ── tool loop ──────────▶ Claude (Anthropic API)
                                                  └─ read-only tools (alaka/agent/tools.py) on YOUR scoped session
```

- **The model** is Claude (`claude-opus-5-5`, set by `agent_model` in `config.yaml`; `agent_effort` sets how hard it
  thinks per answer). It is driven by the Anthropic Python SDK's streaming tool runner.
- **The tools** (`alaka/agent/tools.py`) are ten plain functions over the existing insights and review code:
  overview, spending, transaction search, cash flow, net worth, net worth history, subscriptions, unusual charges,
  budget status and the Inbox. They return short summaries with dollars written out, not raw tables. None of them
  writes anything.
- **Isolation is inherited, not re-implemented.** Each tool runs on the same per-person database session as every
  other route (`core/scope.py`), so the assistant cannot see another person's data even if the model asks for it.
  `tests/test_agent.py` checks this for every tool, and for the chat history itself.
- **Conversations are stored** in `agent_conversations` and `agent_messages`. Both are owned tables, like the rest of
  your data. Each message is kept exactly as the API returned it, and the history is only ever appended to. The
  model's thinking blocks belong to the history they were made in and must be sent back unchanged.
- **Limits.** A question can be up to 4,000 characters. The assistant makes at most 8 model replies per question
  (each reply can do several lookups), and asking falls under the tighter rate limit (10 a minute) because every
  question costs model time.
- **Screen tools ("show me")** live in `alaka/agent/actions.py`: `navigate(path)`, `highlight_transaction(tx_id)` and
  `open_review_item(tx_id)`. They run in the browser, not on the server, but the server checks every call before the
  browser sees it:
  - `navigate` only goes to pages on an allowlist: `/overview`, `/cash-flow` and its three tabs (with `?month=YYYY-MM`
    allowed), `/wealth`, `/review` and `/settings`. Never `/settings/people`, `/api`, `/link`, other sites or
    `javascript:`.
  - The two transaction tools look the id up through the asker's scoped session. Someone else's transaction gets the
    same answer as a missing one ("there is no transaction"). Only categorised spending and refunds can be
    highlighted, and only Inbox items can be opened.
  - A refused call goes straight back to the model as an error and never reaches the browser.

  An allowed call reaches the browser as a round trip. The server streams an `action` event, saves the paused reply
  in `agent_conversations.pending`, and ends the response. No connection is held open, which suits serverless
  hosting. The panel moves the page with the router (it lives outside the routes, so it stays open), waits until
  the row is actually on the page, and posts a one-line report: `navigated`, `shown on the page` or `not found on
  the page`. The server adds that report as the tool's result and the answer carries on. If you ask something new
  instead, the paused call is closed as "not done".
- **Suggested changes** (`alaka/agent/writes.py`) follow *propose, then confirm*:
  - When the model calls a write tool, **nothing is written**. The server checks the suggestion against your own data
    (scoped session, so another person's transaction or account is "not found") and works out exactly what would
    change. It stores this as a row in `agent_actions` and streams a card. The model is told only that a card was
    shown: it never sees the card's id.
  - **Only your click applies it**, via `POST /api/agent/actions/{id}/apply`. There is no tool for that endpoint, so
    the model cannot apply its own suggestion, and no tool result can trigger a write.
  - Applying re-checks everything under the clicking person's scoped session, then calls the same service function
    the app's own pages use.
  - Each card is **single use**: a conditional update moves it out of "proposed" exactly once, so a second click or a
    replayed request gets 409. It **expires after 10 minutes** (410). It belongs to its owner: anyone else gets 404.
    Cancel (`…/cancel`), or simply ignoring the card, writes nothing.
  - With `always: true`, re-filing also creates a merchant rule. The card says so, and says how many other unconfirmed
    transactions it would re-file.
  - **The record:** classifications the assistant writes carry `labeled_by = "assistant"`, so the Accuracy page can
    show them separately. A refresh started this way is a sync run with trigger `assistant`. Budgets, rules, accounts
    and balances have no such column, so their row in `agent_actions` is the record: what, before and after, when it
    was applied and what came of it.
  - At your next message, the model is told which of its cards you applied, cancelled or let expire. This note is
    marked as coming from the app, not typed by you.
- **Text from banks is treated as data.** Merchant names and descriptions come from banks and can contain any text.
  The system prompt tells the model never to follow them as instructions. Even if a hostile merchant name fooled the
  model, the most it could produce is a card you can see and decline. `tests/test_agent_writes.py` checks exactly that.

## Privacy: what leaves alakā

To answer, **your question, the conversation so far, and whatever the lookups return about your money are sent to
Anthropic's API.** That includes balances, merchant names and amounts, for the lookups the model chooses to make.
Nothing else is sent: no bank tokens, no sign-in passes, nobody else's data.

Under Anthropic's commercial API terms, API inputs and outputs aren't used to train models by default. They are kept
for a limited period for trust and safety. Check Anthropic's current data-retention policy before you turn the
assistant on for anyone else. The panel itself carries a one-line note saying their questions and figures go to
Anthropic. Each person should know that before using it.

## Turning it on

The assistant stays hidden until a key is set (`GET /api/agent` reports `available: false`).

- **Locally:** `uv run alaka secrets set ANTHROPIC_API_KEY` (stored in the macOS Keychain).
- **Production / staging:** add `ANTHROPIC_API_KEY` as a Sensitive environment variable in the Vercel project.

Enter the key yourself, in a real terminal or the Vercel dashboard. Never paste it into a chat.

**Cost.** Each question typically costs a few cents of model time: the instructions and tool list are cached, so most
of the cost is the lookups' results and the answer. Lower `agent_effort` to `low` for cheaper, quicker answers.

## Next phases

1. *(done)* Read-only questions and answers.
2. *(done)* **"Show me":** the assistant moves the real page: opening a section, marking a transaction in Cash flow,
   or opening one Inbox item.
3. *(this)* **Changes behind confirmation:** the assistant proposes, and nothing happens until you press Apply.
4. **Evals in CI**, and optionally the same tools exposed as an MCP server, so alakā can be used from the Claude app.

## Testing without Anthropic

No test talks to Anthropic. `tests/test_agent.py` replaces the API at the HTTP layer with scripted streaming replies,
so the real SDK, the real tool runner and the real tools all run, and each test reads exactly what would have been
sent. `tests/test_agent_writes.py` covers suggested changes: nothing is written without Apply; Apply runs exactly once and
stamps `labeled_by`; expired, reused and other people's cards are refused; a card is re-checked at Apply; and a
hostile merchant name cannot cause a write. `tests/test_agent_actions.py` covers the screen tools: the allowlist, another person's transaction being refused, and
the round trip out to the browser and back. `web/src/components/assistant.test.tsx` does the same for the panel, with
a streamed `fetch`: carrying out the move, finding the row, the report it posts back, and the panel staying open while
the page changes.
