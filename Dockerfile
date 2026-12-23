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
ENV PORT=10000
EXPOSE 10000

HEALTHCHECK --interval=30s --timeout=3s --start-period=30s --retries=5 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen('http://localhost:' + os.getenv('PORT', '10000') + '/')"

CMD ["sh", "-c", "alembic upgrade head && uvicorn astro_ai.api:app --host 0.0.0.0 --port ${PORT:-10000}"]
