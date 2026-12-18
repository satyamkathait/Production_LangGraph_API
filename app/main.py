from contextlib import asynccontextmanager
from secrets import compare_digest

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from langsmith import traceable
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from app.agent import ProductionAgent
from app.cache import ResponseCache
from app.config import get_settings
from app.models import (
    ChatRequest,
    ChatResponse,
    HealthResponse,
    MetricsResponse,
)
from app.monitoring import get_logger, MetricsCollector, RequestTimer
from app.security import SecurePipeline


load_dotenv()

security: SecurePipeline | None = None
cache: ResponseCache | None = None
metrics: MetricsCollector | None = None
agent: ProductionAgent | None = None

logger = get_logger()


def require_api_key(
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
):
    """Require an API key for protected endpoints in production."""
    settings = get_settings()

    if settings.is_production and (
        not x_api_key
        or not compare_digest(x_api_key, settings.api_access_key)
    ):
        raise HTTPException(status_code=401, detail="Invalid API key")


# === Lifespan (startup/shutdown) ===

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize components on startup and log metrics on shutdown."""
    global security, cache, metrics, agent

    settings = get_settings()

    if settings.is_production and not settings.api_access_key:
        raise RuntimeError("API_ACCESS_KEY must be set in production")

    logger.info(
        "Starting production API...",
        extra={
            "extra_data": {
                "environment": settings.app_env,
                "primary_model": settings.primary_model,
            }
        },
    )

    security = SecurePipeline()
    cache = ResponseCache(ttl_seconds=settings.cache_ttl_seconds)
    metrics = MetricsCollector()
    agent = ProductionAgent()

    logger.info("All components initialized. Ready to serve requests.")

    yield

    logger.info(
        "Shutting down...",
        extra={"extra_data": metrics.get_summary()},
    )


# === Rate limiter ===

limiter = Limiter(key_func=get_remote_address)


# === FastAPI app ===

app = FastAPI(
    title="Production LangGraph API",
    description="A chat API with security, caching, and observability.",
    version="1.0.0",
    lifespan=lifespan,
)

app.state.limiter = limiter


# === Exception handlers ===

@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(
    request: Request,
    exc: RateLimitExceeded,
):
    return JSONResponse(
        status_code=429,
        content={
            "error": "Rate limit exceeded",
            "detail": "Too many requests. Please slow down.",
        },
    )


# === Chat endpoint ===

@app.post(
    "/chat",
    response_model=ChatResponse,
    dependencies=[Depends(require_api_key)],
)
@limiter.limit(get_settings().rate_limit)
@traceable(name="chat_endpoint")
async def chat(request: Request, body: ChatRequest):
    """
    Process a chat message:

    1. Check input security.
    2. Look for a cached response.
    3. Invoke the agent on a cache miss.
    4. Validate the output.
    5. Cache a successful response.
    6. Record metrics and return the response.
    """
    with RequestTimer() as timer:
        security_notes = []

        # Step 1: Security check
        is_allowed, cleaned_message, notes = security.check_input(
            body.message
        )
        security_notes.extend(notes)

        if not is_allowed:
            logger.warning(
                "Request blocked by security",
                extra={
                    "extra_data": {
                        "reason": notes,
                        "thread_id": body.thread_id,
                    }
                },
            )
            metrics.record_request(
                latency_ms=timer.elapsed_ms,
                error=True,
            )
            raise HTTPException(
                status_code=400,
                detail="Your message was blocked by our security filters.",
            )

        # Step 2: Cache lookup
        cached_response = cache.get(cleaned_message)

        if cached_response is not None:
            metrics.record_request(
                latency_ms=timer.elapsed_ms,
                cache_hit=True,
            )
            logger.info(
                "Cache hit",
                extra={
                    "extra_data": {
                        "thread_id": body.thread_id,
                    }
                },
            )
            return ChatResponse(
                response=cached_response,
                thread_id=body.thread_id,
                model_used="cache",
                cached=True,
                processing_time_ms=timer.elapsed_ms,
            )

        # Step 3: Invoke LangGraph agent
        try:
            result = agent.invoke(cleaned_message)
        except Exception as exc:
            logger.error(
                f"Agent invocation failed: {exc}",
                extra={
                    "extra_data": {
                        "thread_id": body.thread_id,
                        "error": str(exc),
                    }
                },
            )
            metrics.record_request(
                latency_ms=timer.elapsed_ms,
                error=True,
            )
            raise HTTPException(
                status_code=500,
                detail="An error occurred while processing your request.",
            ) from exc

        # ProductionAgent can return an error response without raising.
        if result["error"] is not None:
            logger.error(
                "Both agent models failed",
                extra={
                    "extra_data": {
                        "thread_id": body.thread_id,
                        "error": result["error"],
                    }
                },
            )
            metrics.record_request(
                latency_ms=timer.elapsed_ms,
                error=True,
            )
            raise HTTPException(
                status_code=503,
                detail="The assistant is temporarily unavailable.",
            )

        response_text = result["response"]
        model_used = result["model_used"]

        # Step 4: Output validation
        validated_response, output_warnings = security.check_output(
            response_text
        )
        security_notes.extend(output_warnings)

        # Step 5: Cache successful, validated response
        cache.set(cleaned_message, validated_response)

        # Step 6: Record metrics
        # These are estimates, not token counts returned by the model.
        input_tokens = int(len(cleaned_message.split()) * 1.3)
        output_tokens = int(len(validated_response.split()) * 1.3)

        metrics.record_request(
            latency_ms=timer.elapsed_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_hit=False,
        )

        if security_notes:
            logger.info(
                "Security notes",
                extra={
                    "extra_data": {
                        "notes": security_notes,
                        "thread_id": body.thread_id,
                    }
                },
            )

        return ChatResponse(
            response=validated_response,
            thread_id=body.thread_id,
            model_used=model_used,
            cached=False,
            processing_time_ms=timer.elapsed_ms,
        )


# === Health endpoint ===

@app.get("/health", response_model=HealthResponse)
async def health():
    """Check whether the main components initialized."""
    settings = get_settings()

    checks = {
        "agent": agent is not None,
        "security": security is not None,
        "cache": cache is not None,
    }

    all_healthy = all(checks.values())

    return HealthResponse(
        status="healthy" if all_healthy else "degraded",
        environment=settings.app_env,
        checks=checks,
    )


# === Metrics endpoint ===

@app.get(
    "/metrics",
    response_model=MetricsResponse,
    dependencies=[Depends(require_api_key)],
)
async def get_metrics():
    """Return collected request metrics."""
    return MetricsResponse(**metrics.get_summary())


# === Cache statistics endpoint ===

@app.get("/cache/stats", dependencies=[Depends(require_api_key)])
async def cache_stats():
    """Return cache performance statistics."""
    return cache.stats