# Document Reader API: FastAPI, SQLite and Redis clients. No models: docling and the embedder run in the workers
# on the host (../worker).
FROM python:3.12-slim-bookworm

COPY --from=ghcr.io/astral-sh/uv:0.9.7 /uv /usr/local/bin/uv

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/app/.venv

# Dependencies first, so code changes don't reinstall them. uv's download cache lives in a BuildKit cache mount:
# rebuilds stay fast, and the cache (gigabytes) never ends up in the image.
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project
COPY app ./app

# Runs as the host user (see compose.yml); DATA_DIR is the library, mounted.
ENV PATH=/app/.venv/bin:$PATH HOME=/home/app DATA_DIR=/data PYTHONUNBUFFERED=1
RUN mkdir -p /home/app /data && chmod 777 /home/app /data

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
