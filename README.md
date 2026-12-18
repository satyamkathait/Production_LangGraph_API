# Production LangGraph API

A FastAPI chat service built with LangGraph and OpenAI. It includes input checks, PII masking, response validation, an in-memory response cache, rate limiting, request metrics, and a fallback path when the primary model call fails.

## How a chat request works

1. Check the message for known prompt-injection patterns and mask supported PII.
2. Look for an answer in the response cache.
3. On a cache miss, invoke the LangGraph agent.
4. Validate and mask the model's output.
5. Cache the validated answer and record request metrics.

The fallback model is configurable. The current default sets both primary and fallback to `gpt-4o-mini`, so it does not provide a different model unless `FALLBACK_MODEL` is changed.

## Project structure

| Path | Purpose |
| --- | --- |
| `app/main.py` | FastAPI routes and request flow |
| `app/agent.py` | LangGraph agent and model fallback |
| `app/security.py` | Input checks, PII masking, and output validation |
| `app/cache.py` | Response cache with expiration |
| `app/monitoring.py` | Logging, timing, and request metrics |
| `app/config.py` | Environment-based settings |
| `tests/` | Automated API, cache, and security tests |
| `evals/` | Answer-quality and security edge-case evaluations |
| `Dockerfile` | Container build |
| `docker-compose.yml` | Local container configuration |
| `render.yaml` | Render deployment configuration |

## Run locally on Windows

Use Python 3.14 and install the project dependencies with `uv`:

```powershell
cd D:\Production_LangGraph_API
uv sync --no-install-project
.\.venv\Scripts\Activate.ps1
```

Create a `.env` file in the project root:

```dotenv
OPENAI_API_KEY=your_openai_api_key
APP_ENV=development
LANGSMITH_TRACING=false
```

Do not commit `.env` to Git. Start the API:

```powershell
python -m uvicorn app.main:app --reload --port 8000
```

Open `http://localhost:8000/docs` for the interactive API documentation.

## API endpoints

| Endpoint | Purpose |
| --- | --- |
| `POST /chat` | Send a message to the agent |
| `GET /health` | Check whether the main components initialized |
| `GET /metrics` | View collected request metrics |
| `GET /cache/stats` | View cache statistics |

Example chat request from PowerShell:

```powershell
Invoke-RestMethod `
    -Uri http://localhost:8000/chat `
    -Method Post `
    -ContentType "application/json" `
    -Body '{"message":"What is 2 + 2?","thread_id":"demo-1"}'
```

In production, `/chat`, `/metrics`, and `/cache/stats` require an `X-API-Key` header. `/health` remains public for health checks.

## Tests and evaluations

Run the automated tests:

```powershell
python -m pytest -v
```

The latest local run passed **32 tests**. These tests cover the API, cache, rate limiting, security checks, PII masking, and model-failure handling.

Run the security edge-case evaluation:

```powershell
python .\evals\security_edge_cases.py
```

To evaluate real model answers, start the API locally in one terminal and run this in another:

```powershell
python .\evals\run_answer_quality.py
```

The answer-quality evaluation sends real model requests, so it may incur OpenAI charges. It has 17 automatically scored short-answer cases and three cases for manual review. Evaluation reports are written to `evals/results/`, which Git ignores.

## Run with Docker Compose

Add `OPENAI_API_KEY` and `API_ACCESS_KEY` to your local `.env`, then run:

```powershell
docker compose up --build
```

The Compose configuration sets `APP_ENV=production`, so the API will refuse to start without `API_ACCESS_KEY`. To stop it:

```powershell
docker compose down
```

## Deploy to Render

The root `render.yaml` defines a Docker web service and a `/health` health check. Connect this GitHub repository through **New → Blueprint** in Render.

Set these private environment values during setup:

- `OPENAI_API_KEY`: your OpenAI API key
- `API_ACCESS_KEY`: a new private key for API requests

Keep `LANGSMITH_TRACING=false` until tracing is configured to avoid recording sensitive request data.

After deployment, check `/health`. A request to `/metrics` without `X-API-Key` should return HTTP 401; the same request with the correct key should return HTTP 200.

## Current limitations

- The cache and metrics are stored in memory. They reset when the process restarts and are not shared between multiple instances.
- Token counts in `/metrics` are estimates based on word counts, not usage values returned by the model.
- Pattern-based input checks and PII masking cover known cases; they cannot guarantee detection of every injection or sensitive value.
- The current tests do not include a dedicated automated production API-key test; production authentication was checked manually with HTTP 401 and 200 responses.