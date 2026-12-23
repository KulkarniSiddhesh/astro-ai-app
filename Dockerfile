FROM python:3.11-slim AS runtime

RUN groupadd -r appuser && useradd -r -g appuser appuser
WORKDIR /app

COPY pyproject.toml .
COPY alembic.ini .
COPY migrations/ migrations/
COPY src/ src/
COPY web/ web/
COPY licenses/ licenses/
COPY THIRD_PARTY_NOTICES.md .

RUN pip install --no-cache-dir . && chown -R appuser:appuser /app

USER appuser
ENV PORT=10000 ASTROAI_WEB_DIR=/app/web
EXPOSE 10000

HEALTHCHECK --interval=30s --timeout=5s --start-period=45s --retries=5 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.getenv('PORT', '10000') + '/healthz', timeout=4)"

CMD ["sh", "-c", "alembic upgrade head && uvicorn astro_ai.api:app --host 0.0.0.0 --port ${PORT:-10000}"]
