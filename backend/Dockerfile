FROM python:3.12-slim

COPY --from=docker.1ms.run/astral/uv:0.9.18 /uv /uvx /usr/local/bin/

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
COPY security ./security
COPY scripts ./scripts

RUN useradd --create-home --uid 10001 salebot && chown -R salebot:salebot /app
USER salebot

EXPOSE 8100
CMD ["python", "-m", "app.main"]
