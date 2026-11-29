# AI FinOps & Agent Guardrail Proxy

An OpenAI-compatible middleware gateway that sits between AI applications/agents
and LLM providers. Goal: reduce LLM cost via semantic caching and model routing,
and protect against runaway agents via session guardrails and token budgets.

## Project status

**Milestone 2 of 7 — complete.** (Milestone 1 also complete.)

Milestone 1: project setup, configuration loading, database connection,
health endpoint, and a working pass-through proxy for
`/v1/chat/completions` and `/v1/models`.

Milestone 2: session-based guardrails — a repeated-identical-request
blocker and a per-session token budget, both enforced with proper
locking so concurrent requests can't bypass them. Plus
`dummy_agent/broken_agent.py` and `dummy_agent/normal_client.py`,
demonstrating the block actually happening (and legitimate traffic not
being wrongly blocked).

No caching or model routing yet — those are milestones 3 and 4.

## Important: where to actually run this

This code was written in a sandboxed environment with no internet access,
so it has **not** been executed there. You should run it on your own
machine (or in Claude Code), where you have real internet access to:
install packages, reach Groq's API, and run the automated test suite.

## Setup (Windows PowerShell)

```powershell
# From the ai-finops-guardrail folder
cd backend

# Create and activate a virtual environment
python -m venv .venv
.venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt

# Create your real .env from the example, then edit it
Copy-Item .env.example .env
notepad .env
```

In `.env`, set `LLM_API_KEY` to a real Groq API key (get one at
https://console.groq.com/keys), and double check `TARGET_BASE_URL` against
Groq's current docs (https://console.groq.com/docs/openai) — provider base
URLs do change, so don't trust it blindly.

## Running the server

```powershell
# Still inside backend/, with the venv activated
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Check it's alive:

```powershell
curl http://localhost:8000/health
```

Expected: `{"status":"ok","database":"connected"}`

## Running the automated test suite

In a **second** PowerShell window (leave the server running in the first,
or stop it — tests don't need it running, since the provider is mocked):

```powershell
cd backend
.venv\Scripts\Activate.ps1
pytest -v
```

All tests mock the provider call (no real Groq traffic, no API key needed
for tests to pass). Expect something like `6 passed`.

## Manual real-provider smoke test

With the server running (see above) and a real `LLM_API_KEY` in `.env`:

```powershell
pip install openai
python manual_smoke_test.py
```

This makes one real call through your proxy to real Groq and prints the
reply plus token usage, proving the full round trip works end-to-end.
It is **not** part of the automated test suite on purpose (it costs a
small amount of real money and depends on network/API availability).

## API quick reference (milestone 1)

### `GET /health`
Returns `{"status": "ok" | "degraded", "database": "connected" | "unreachable"}`.

### `GET /v1/models`
Returns a static OpenAI-style model list (hardcoded for now; will likely
become configuration- or provider-driven once routing is added).

### `POST /v1/chat/completions`
OpenAI-compatible. Strongly recommended header: `X-Session-ID` — this is
how guardrails track your session's token budget and recent request
history. Omitting it is allowed but NOT recommended: every client that
omits it shares one combined "unassigned" budget and history with no
real isolation.

Example body:
```json
{
  "model": "openai/gpt-oss-20b",
  "messages": [{"role": "user", "content": "Hello"}]
}
```

- `stream: true` is rejected with HTTP 400 and a structured error
  (`error.type = "streaming_not_supported"`) — not silently ignored.
- Provider errors (bad key, rate limit, etc.) are passed through with
  their original status code and body.
- Network failures to the provider return 502 (connection error) or
  504 (timeout), never a fake success.
- **Guardrails (milestone 2):** the same exact request sent 3 times in a
  row within 60 seconds (both configurable) for one session gets HTTP 429
  with `error.type = "repeated_request_blocked"`. A session that would
  exceed its 10,000-token budget (configurable) gets HTTP 429 with
  `error.type = "token_budget_exceeded"`. Both are checked BEFORE calling
  Groq, so a blocked request never costs you anything.

**Important, honest limitation:** identical repeated requests alone do
NOT prove an agent is stuck in a harmful loop — a person legitimately
asking the same question twice looks identical to this heuristic. The
block is a precautionary circuit breaker, not proof of a bug, and the
error message says so.

**Also important:** session state (token usage, request history) lives
in memory, not the database. Restarting the server resets every
session's budget and history. This only works correctly with a single
server process — a later milestone would need to move this to a shared
store (e.g. Redis) to work with multiple workers.

## Known limitations at this milestone (intentional, not bugs)

- No caching yet: every non-blocked request hits the real provider.
- Guardrail state is in-memory only (see note above) — resets on
  restart, single-process only.
- Token budget enforcement uses an ESTIMATE (via tiktoken) before the
  call, reconciled with the provider's real usage after. The estimate
  can be off by a bit for non-OpenAI models like Groq's, since it uses a
  general-purpose encoding, not each model's exact tokenizer.
- No cost/telemetry recording yet: nothing is written to the database
  beyond the tables being created. `/api/metrics` and `/api/logs` don't
  exist yet.
- `GET /v1/models` is a hardcoded list, not fetched from the provider.
- No authentication on any endpoint — do not expose this outside your
  own machine/network until milestone 7 (production hardening).

## Running the milestone 2 demo scripts

With the server running and a real `LLM_API_KEY` in `.env`:

```powershell
# Shows the repeated-request guardrail blocking a stuck agent with HTTP 429
python dummy_agent/broken_agent.py

# Shows that varied, legitimate requests are never wrongly blocked
python dummy_agent/normal_client.py
```

Both make a few real calls to Groq (small real cost), which is why
they're separate scripts rather than part of the automated test suite.

## What's next (milestone 3)

Qdrant-based semantic caching: identical or near-identical (similarity
≥ 0.90, configurable) requests get answered from a local cache instead of
calling Groq again, with safe eligibility rules (no caching of
tool-calling requests), TTL/expiry, and fail-open behavior if the cache
itself has a problem.
