# The assistant (Ask)

**Ask** opens a side panel where you can ask about your own money in plain words: "How much did we spend eating out in
September?", "What subscriptions am I paying for?", "Anything unusual this month?". It looks the answer up in your
figures and writes it out, showing a short line for each lookup it made.

This is phase 1, and it is **read-only**. The assistant can look at your data but cannot change anything: no
recategorising, no budgets, no connecting banks. When you want a change, it tells you where in the app to make it.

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
- **Text from banks is treated as data.** Merchant names and descriptions come from banks and can contain any text.
  The system prompt tells the model never to follow them as instructions. Because nothing the assistant can do
  changes anything, a hostile merchant name has nothing to act on.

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

1. *(this)* Read-only questions and answers.
2. **"Show me":** the assistant moves the real page, for example opening Cash flow on the right month or highlighting
   a transaction in the Inbox. These tools run in the browser, not on the server.
3. **Changes behind confirmation:** confirming or correcting Inbox items, setting budgets. The assistant proposes, and
   nothing happens until you press Apply.
4. **Evals in CI**, and optionally the same tools exposed as an MCP server, so alakā can be used from the Claude app.

## Testing without Anthropic

No test talks to Anthropic. `tests/test_agent.py` replaces the API at the HTTP layer with scripted streaming replies,
so the real SDK, the real tool runner and the real tools all run, and each test reads exactly what would have been
sent. `web/src/components/assistant.test.tsx` does the same for the panel, with a streamed `fetch`.
