FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.14 /uv /bin/uv
WORKDIR /app/backend
ENV PYTHONUNBUFFERED=1 PATH="/app/backend/.venv/bin:$PATH"
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-cache --compile-bytecode
COPY data/ /app/data/
COPY backend/ ./
COPY --from=web /web/dist /app/web/dist
RUN useradd --no-create-home app
USER app
# One worker, as each one loads the whole app and the free plan has 512 MB.
CMD ["sh", "-c", "exec uvicorn twiggy.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips '*' --timeout-graceful-shutdown 10"]
