
# AI FinOps & Agent Guardrail Proxy

An OpenAI-compatible proxy between AI applications and LLM providers. It helps reduce API costs through semantic caching and model routing, while controlling excessive AI usage with token limits and request monitoring.

## Project Status

**Milestone 6 of 7 — Completed**

- **Milestone 1:** Set up the project, configuration, database connection, health check, and working proxy endpoints (`/v1/chat/completions` and `/v1/models`).
- **Milestone 2:** Added session-based token limits and repeated-request detection. Locks prevent multiple requests from bypassing these limits at the same time.
- **Milestone 3:** Added semantic caching using Qdrant and FastEmbed. Similar questions can reuse stored answers instead of calling Groq again.
- **Milestone 4:** Added rule-based model routing. Using `"model": "auto"` selects a model based on the prompt. Explicit model choices are always respected.
- **Milestone 5:** Added SQLite request logging, configurable model pricing, and APIs for usage metrics (`/api/metrics`) and request logs (`/api/logs`).
- **Milestone 6:** Built a React dashboard using Vite, Tailwind, Recharts, and Lucide. It displays usage statistics, four charts, and request logs, with automatic refresh every 10 seconds. All data comes from the backend.

## Important: Running the Project

The project needs to be run on your local machine with internet access to install dependencies, connect to Groq, and run tests.

## Setup (Windows PowerShell)

```powershell
# Go to the backend folder
cd backend

# Create and activate a virtual environment
python -m venv .venv
.venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt

# Create the environment file
Copy-Item .env.example .env
notepad .env
```

Add your Groq API key to `.env` using `LLM_API_KEY`.

Get your API key: https://console.groq.com/keys

Check the current Groq API URL:
https://console.groq.com/docs/openai

## Running the Server

```powershell
# Run from the backend folder
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

Check whether the server is running:

```powershell
curl http://localhost:8000/health
```

Expected response:

```json
{"status":"ok","database":"connected"}
```

## Running the Automated Tests

Open a second PowerShell window:

```powershell
cd backend
.venv\Scripts\Activate.ps1
python -m pytest -v
```

All tests use mocked provider calls. They do not make real Groq API requests or require an API key.

## Manual Real-Provider Test

With the backend running and a valid `LLM_API_KEY` in `.env`:

```powershell
pip install openai
python manual_smoke_test.py
```

This sends a real request through the proxy to Groq and displays the response and token usage. It makes one real API call and may incur a small cost.

## API Quick Reference

### `GET /health`

Checks whether the backend and database are working.

Returns:

```json
{"status": "ok", "database": "connected"}
```

### `GET /v1/models`

Returns a predefined list of available models.

### `POST /v1/chat/completions`

Accepts chat requests in the OpenAI API format.

Use the `X-Session-ID` header to track token usage and request history separately for each session.

If this header is missing, all requests without a session ID share the same session limits and history.

Example request:

```json
{
  "model": "openai/gpt-oss-20b",
  "messages": [{"role": "user", "content": "Hello"}]
}
```

- `stream: true` is not supported and returns HTTP 400 with a `streaming_not_supported` error.
- Provider errors, such as invalid API keys and rate limits, are returned with their original status and response.
- Network errors return HTTP 502 or 504.

### Session Guardrails

- Blocks the same exact request if it is sent 3 times within 60 seconds in one session.
- Returns HTTP 429 with `repeated_request_blocked`.
- Each session has a default token budget of 10,000 tokens, which can be configured.
- Requests that exceed the budget are blocked with `token_budget_exceeded`.
- Both checks happen before calling Groq, so blocked requests do not use provider tokens.

**Limitations:**
- Repeated requests do not always mean an agent is stuck. A user may ask the same question more than once.
- Session usage and request history are stored in memory and reset when the server restarts.
- The current implementation supports a single server process. Multiple workers would need shared storage such as Redis.

### Semantic Cache

- Uses Qdrant and FastEmbed to find similar questions.
- Uses cosine similarity with a default threshold of `0.90`, which can be configured.
- Returns a stored answer instead of making another Groq API call when a matching result is found.
- Cache hits use zero session token budget because no new provider call is made.
- Responses include cache details such as `hit`, `similarity_score`, and `cached_at`.
- The `X-Cache-Status` header shows `HIT` or `MISS`.
- Only requests without `tools` or `tool_choice` and with a temperature of `0.2` or lower are cached.
- Cached entries expire after 24 hours by default.
- Cache data is shared across all sessions and stored locally in `qdrant_storage/`.

**Limitation:** Similar wording does not always mean the questions have the same meaning. A cached answer may not be correct for every similar question.

### Model Routing

Send `"model": "auto"` to enable automatic model selection.

Currently, routing supports two models:

| Model | Used for |
|---|---|
| `openai/gpt-oss-20b` | Short and simple prompts |
| `openai/gpt-oss-120b` | Longer prompts and code-related questions |

- Uses prompt length and patterns such as `def`, `class`, `SELECT`, and code blocks to select a model.
- Both models can be configured.
- If you specify a model name instead of `"auto"`, the proxy uses that model without changing your choice.
- The response includes routing details: `requested_model`, `routed_model`, `used_routing`, and `reason`.
- The `X-Requested-Model` and `X-Routed-Model` headers show which model was requested and used.

**Limitation:** Routing uses basic rules, not an advanced AI classifier. It may select the smaller model for a short but difficult question.

### `GET /api/metrics`

Returns overall usage statistics, including:

- Total requests and cache hit rate.
- Repeated-request and token-budget blocks.
- Number of requests using model routing.
- Input, output, and total tokens.
- Estimated provider cost, baseline cost, and savings.

### `GET /api/logs`

Returns individual request records, newest first.

Supported query parameters:

- `limit`: Number of records (default 50, maximum 200).
- `offset`: Starting position.
- `session_id`: Filter by session.
- `cache_status`: Filter by `HIT`, `MISS`, or `n/a`.
- `status_code`: Filter by response status.

Returns:

```json
{
  "total": 0,
  "limit": 50,
  "offset": 0,
  "items": []
}
```

### How Estimated Savings Are Calculated

- For automatically routed requests, the baseline cost assumes the stronger model would have been used without routing.
- For requests using an explicitly selected model, the baseline uses that same model's price.
- Cache hits count the full baseline cost as savings because no new provider call is made.
- These are estimates based on the configured model pricing, not guaranteed savings.

## Known Limitations

- Session guardrail data is stored in memory and resets when the server restarts. The semantic cache is stored on disk and survives restarts.
- Token budgets use a `tiktoken` estimate before the provider call and update it using actual usage afterward. Estimates may differ from Groq's actual token counts.
- Semantic similarity checks compare wording, not answer correctness.
- Model pricing is based on saved rates, not live provider prices. Check current rates at https://console.groq.com/docs/models.
- If a provider call fails before returning usage data, estimated input tokens are recorded and output tokens are recorded as zero. The logs show `tokens_source: "estimate"`.
- The database uses synchronous sessions inside async request handlers. This is acceptable for the current prototype but may need improvement for high traffic.
- `/v1/models` returns a predefined list instead of fetching models from the provider.
- API and dashboard endpoints do not have authentication yet. Do not expose the project publicly until authentication and other security features are added.

## First Run: Embedding Model Download

The first time the semantic cache runs, FastEmbed downloads the `all-MiniLM-L6-v2` embedding model (around 90 MB).

- The model is downloaded only once and cached locally.
- Later runs reuse the downloaded model.
- If your network blocks Hugging Face downloads, caching may be disabled. The proxy is designed to continue working without the cache.

## Running the Demo Scripts

Start the backend and make sure `.env` contains a valid `LLM_API_KEY`.

Run these commands from the project root:

```powershell
# Shows repeated-request detection blocking an agent
python dummy_agent/broken_agent.py

# Shows different requests passing through normally
python dummy_agent/normal_client.py

# Shows similar questions being answered from cache
python dummy_agent/cache_savings_demo.py

# Shows automatic model selection
python dummy_agent/router_demo.py
```

These demos make real API calls to Groq and may incur small costs.

## Running the Dashboard

Keep the backend running and open another terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open the URL shown in the terminal (usually http://localhost:5173).

- Displays usage metrics and charts.
- Shows individual request logs.
- Refreshes data automatically every 10 seconds.
- Also provides a manual Refresh button.

**Dashboard Limitations:**
- Request Volume and Model Distribution charts use only the latest 200 request records.
- The request log pagination works on that same set of records in the browser.
- Dashboard and API authentication are not implemented yet.

## Screenshots

### Semantic Cache

![Cache hit demo](screenshots/cache-hit-demo.png)

The first request calls Groq. A similar second request gets its answer from the local cache, reducing response time and avoiding another API call.

### Guardrail Blocking a Runaway Agent

![Guardrail block demo](screenshots/guardrail-block-demo.png)

The first two repeated requests pass through. The third is blocked with HTTP 429 before reaching Groq.

### Automatic Model Routing

![Router demo](screenshots/router-demo.png)

A simple question uses the smaller model, while a code-related question uses the stronger model. Both requests use `"model": "auto"`.

### Dashboard

![Dashboard KPIs and charts](screenshots/dashboard1.png)

![Dashboard model distribution and cache performance](screenshots/dashboard2.png)

![Dashboard request log](screenshots/dashboard3.png)

The dashboard displays real request data, usage statistics, charts, and request logs.

### Metrics API

![Metrics API](screenshots/metrics-api.png)

`GET /api/metrics` returns overall usage, cache performance, blocked requests, token counts, and estimated costs and savings.

### Request Logs API

![Logs API](screenshots/logs-api.png)

`GET /api/logs` returns individual request records and supports filtering and pagination.

## What's Next (Milestone 7)

**Production Hardening**

- Add Docker and Docker Compose.
- Add authentication for admin APIs (`/api/metrics` and `/api/logs`).
- Add rate limiting.
- Improve CORS security.
- Add structured logging.
- Add deployment instructions.
