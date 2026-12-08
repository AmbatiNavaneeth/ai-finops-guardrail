# AI FinOps & Agent Guardrail Proxy

An OpenAI-compatible middleware gateway that sits between AI applications/agents
and LLM providers. Goal: reduce LLM cost via semantic caching and model routing,
and protect against runaway agents via session guardrails and token budgets.

## Project status

**Milestone 6 of 7 — complete.** (Milestones 1-4 also complete.)

Milestone 1: project setup, configuration loading, database connection,
health endpoint, and a working pass-through proxy for
`/v1/chat/completions` and `/v1/models`.

Milestone 2: session-based guardrails — a repeated-identical-request
blocker and a per-session token budget, both enforced with proper
locking so concurrent requests can't bypass them.

Milestone 3: local semantic cache (Qdrant + FastEmbed). Semantically
similar requests are answered from cache instead of calling Groq again.

Milestone 4: rule-based model router. A request that explicitly opts in
(`"model": "auto"`) gets classified as simple or complex and routed to a
configurable cheap or strong model. An explicit model name is always
honored as-is.

Milestone 5: every request (success, cache hit, guardrail block, or
streaming rejection) is now recorded in a real SQLite table, with
configurable per-model pricing and two new endpoints — `GET /api/metrics`
(aggregate totals) and `GET /api/logs` (paginated, filterable raw log) —
to actually report on it.

Milestone 6: a React (Vite + Tailwind + Recharts + Lucide) dashboard
(frontend/) that consumes GET /api/metrics and GET /api/logs from
the real backend — KPI cards, 4 charts, and a paginated request log
table. Auto-refreshes every 10 seconds. No fake data anywhere: an empty
database shows an honest empty state, not placeholder numbers.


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
for tests to pass).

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

## API quick reference

### `GET /health`
Returns `{"status": "ok" | "degraded", "database": "connected" | "unreachable"}`.

### `GET /v1/models`
Returns a static OpenAI-style model list (hardcoded for now).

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

- **Semantic cache (milestone 3):** a request semantically similar
  (cosine similarity ≥ 0.90, configurable) to one answered recently gets
  the cached answer instead of a new Groq call — response includes
  `"cache": {"hit": true, "similarity_score": ..., "cached_at": ...}`
  and the response header `X-Cache-Status: HIT` (vs `MISS` for a real
  call). A cache hit consumes **zero** session token budget, since
  nothing was really spent. Only requests WITHOUT `tools`/`tool_choice`
  and with `temperature` at or below 0.2 (configurable) are cached —
  everything else always goes to the real provider. Cached entries expire
  after 24 hours (configurable). The cache is shared across ALL
  sessions (it's about the request content, not who asked) — only the
  guardrails in milestone 2 are per-session.
- **Model routing (milestone 4):** send `"model": "auto"` to opt in.
  Short, plain-text prompts route to `openai/gpt-oss-20b` (configurable);
  long or code-looking prompts (markdown code fences, `def`, `class`,
  `SELECT`, etc.) route to `openai/gpt-oss-120b` (configurable).
  **Sending any OTHER model name explicitly is always honored exactly as
  given — routing never silently overrides your choice.** The response
  includes a `"routing"` object (`requested_model`, `routed_model`,
  `used_routing`, `reason`) and the headers `X-Requested-Model` /
  `X-Routed-Model`, so the actual model used is always transparent.
  **Honest limitation:** this is basic length/pattern matching, not an
  intelligent classifier — it will misjudge some prompts (a short but
  genuinely hard question looks "simple" to it).

### `GET /api/metrics`
Aggregate totals across every recorded request: `total_requests`, cache
hit rate and hit count, guardrail block counts (repeated-request and
over-budget, counted separately), how many requests used routing, total
input/output/combined tokens, and estimated provider cost / baseline
cost / savings (in dollars, based on the pricing table).

### `GET /api/logs`
The raw, per-request log, newest first. Query parameters: `limit`
(default 50, max 200), `offset` (default 0), and optional filters
`session_id`, `cache_status` (`HIT`/`MISS`/`n/a`), `status_code`.
Returns `{"total": ..., "limit": ..., "offset": ..., "items": [...]}`.

**How "estimated savings" is calculated (an explicit, documented
assumption, not a hidden one):** if a request used routing (`"auto"`),
the "baseline" (what it would have cost without any of this project's
optimizations) assumes you'd have otherwise defaulted to the configured
STRONG model — a conservative "if in doubt, use the safe option"
assumption, since `"auto"` was never a real, priced model to compare
against. If routing wasn't used, the baseline is simply that same
model's price, so only caching (not routing) can show savings in that
case. A cache hit always shows 100% of its baseline cost as savings,
since nothing was actually spent.

## Known limitations at this milestone (intentional, not bugs)

- Guardrail state is in-memory only — resets on restart, single-process
  only. The semantic cache, by contrast, IS persisted to disk
  (`qdrant_storage/`), so it survives a server restart.
- Token budget enforcement uses an ESTIMATE (via tiktoken) before the
  call, reconciled with the provider's real usage after. The estimate
  can be off by a bit for non-OpenAI models like Groq's.
- The semantic cache's similarity check is NOT a guarantee of
  correctness — it's a measure of how similar the WORDING is, not
  whether the cached answer is still accurate or appropriate for a
  subtly different question. A 0.90 threshold is a reasonable default,
  not a proof of safety.
- **Pricing numbers are a snapshot, not live data.** The default prices
  in `app/config.py` were Groq's published rates for these two models
  when this was written. Verify current rates at
  console.groq.com/docs/models before trusting these for real budgeting.
- **When a provider call fails before returning any usage data** (e.g. a
  timeout), token counts fall back to our pre-call ESTIMATE, and
  `output_tokens` is recorded as 0 in that case (we have no way to
  estimate output length before a response exists) — `tokens_source:
  "estimate"` in the logs makes this visible rather than hiding it.
- **The database session is used synchronously inside an async request
  handler** (a common, acceptable simplification for SQLite + FastAPI at
  this scale) — a high-throughput production deployment would likely
  move to an async database driver or a thread pool instead.
- `GET /v1/models` is a hardcoded list, not fetched from the provider.
- No authentication on any endpoint — do not expose this outside your
  own machine/network until milestone 7 (production hardening).

## First run note: the embedding model downloads once

The very first time the cache is used (either a real request, or running
`pytest` for the first time), FastEmbed downloads the `all-MiniLM-L6-v2`
model (~90MB) from the internet. This is a ONE-TIME download, cached
under your user profile afterward — every run after that is fast and
doesn't need the internet for this part. If your network blocks
Hugging Face downloads, this step will fail (and, per the fail-open
design, caching will simply be disabled rather than breaking requests).

## Running the demo scripts

With the server running and a real `LLM_API_KEY` in `.env`:

```powershell
# Milestone 2: shows the repeated-request guardrail blocking a stuck agent with HTTP 429
python dummy_agent/broken_agent.py

# Milestone 2: shows that varied, legitimate requests are never wrongly blocked
python dummy_agent/normal_client.py

# Milestone 3: asks the same question twice, shows the 2nd one served from cache (near-instant, $0)
python dummy_agent/cache_savings_demo.py

# Milestone 4: shows a simple question and a code question getting routed to different models
python dummy_agent/router_demo.py
```

All of these make real calls to Groq (small real cost), which is why
they're separate scripts rather than part of the automated test suite.


## Running the dashboard (milestone 6)

With the backend server already running (see above), in a separate
terminal:
cd frontend
npm install
npm run dev
Open the URL it prints (usually http://localhost:5173). The dashboard
polls /api/metrics and /api/logs every 10 seconds; no manual refresh
needed, though a Refresh button is also there.

**Known limitations at this milestone (intentional, not bugs):**
- The "Request Volume" and "Model Distribution" charts are built from
  the most recent ~200 log entries (/api/logs's max page size), not a
  dedicated time-series endpoint — real data, scoped to recent activity,
  not full all-time history.
- The request log table paginates over that same in-memory sample
  client-side, rather than making a new server request per page.
- No authentication on the dashboard or the APIs it calls — don't expose
  this outside your own machine/network until milestone 7.


## Screenshots

### Semantic cache saving a real API call
![Cache hit demo](screenshots/cache-hit-demo.png)
The same question asked twice: the first call takes 3.34 seconds (a real Groq call), the second takes 0.03 seconds — served from the local cache instead, at zero cost.

### Guardrail blocking a runaway agent
![Guardrail block demo](screenshots/guardrail-block-demo.png)
`dummy_agent/broken_agent.py` sending the same request repeatedly: the first two go through normally, the third gets stopped with HTTP 429 before it ever reaches Groq.

### Model router picking different models automatically
![Router demo](screenshots/router-demo.png)
A simple question gets routed to the small/cheap model; a code-heavy question gets routed to the stronger model — both triggered by sending `"model": "auto"`.

### Dashboard
![Dashboard KPIs and charts](screenshots/dashboard-1.png)
![Dashboard model distribution and cache performance](screenshots/dashboard-2.png)
![Dashboard request log](screenshots/dashboard-3.png)
The React dashboard (milestone 6): KPI cards, charts, and a live, paginated request log — all built from real data recorded by the backend, no placeholder numbers.

### Raw metrics API
![Metrics API](screenshots/metrics-api.png)
`GET /api/metrics` — the real, aggregate numbers (cache hit rate, blocked requests, tokens, estimated cost/savings) that the dashboard above is built from.

### Raw logs API
![Logs API](screenshots/logs-api.png)
`GET /api/logs` — the individual, per-request records behind those aggregate numbers.



## What's next (milestone 7)

Production hardening: Docker and Docker Compose, authentication for
admin endpoints (/api/metrics, /api/logs), rate limiting, tightened
CORS, structured logging, and deployment guidance.