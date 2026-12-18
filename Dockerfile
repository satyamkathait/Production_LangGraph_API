FROM python:3.14-slim

WORKDIR /app

# Install uv and curl while running as root
RUN pip install --no-cache-dir uv \
    && apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# Create the user before using COPY --chown
RUN useradd --create-home appuser \
    && chown appuser:appuser /app

# Copy project files
COPY --chown=appuser:appuser pyproject.toml uv.lock ./
COPY --chown=appuser:appuser app/ app/

# Install production dependencies as the non-root user
USER appuser
RUN uv sync --python /usr/local/bin/python --frozen --no-dev --no-install-project

ENV PATH="/app/.venv/bin:$PATH"

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]