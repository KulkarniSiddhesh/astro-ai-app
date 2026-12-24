# AstroAI Global

AstroAI Global is an early-stage AI-assisted astrology and Guruji / e-Puja marketplace application. The repository is an MVP foundation and is **not approved for production launch** until the open security, payments, astrology-accuracy, privacy, accessibility and operations gates are closed.

## Architecture

- FastAPI REST API in `src/astro_ai/api.py`.
- PostgreSQL is the intended deployed system of record, managed through Alembic migrations.
- SQLite remains supported for local development and isolated unit tests.
- Birth-profile PII is encrypted with AES-256-GCM; production requires a persistent `PII_MASTER_KEY_B64`.
- AI requests require authentication, recompute chart facts server-side, use an allowlisted chart context, redact common direct identifiers, apply provider circuit breakers and enforce a configurable daily per-user request limit (20 by default).\n- API requests emit JSON logs with correlation IDs, security headers and no-store cache policy for API responses. Optional OpenTelemetry tracing is enabled by setting an OTLP collector endpoint.\n- Stripe PaymentIntent and Razorpay order adapters, provider-specific signed webhook verification, idempotent payment-event storage, owner-scoped payment status and checkout UI are implemented. Public-beta live payments remain disabled; no customer can be charged in the current zero-cost deployment. Live provider accounts, credentials, checkout flows and refund operations have not yet been exercised in a production-like merchant environment. Production direct-confirmation API is disabled; payment state is updated from verified webhooks.
- The HTML frontend now has a PWA manifest, SVG icon and service worker app-shell cache.
- Global city search uses the OpenStreetMap-derived Photon geocoder with server-side IANA timezone resolution through `timezonefinder`; results are cached in-process. This is a best-effort free service, not a geocoding SLA. The UI displays OpenStreetMap attribution. API/authenticated traffic is never cached. This is not full offline functionality: external CDN assets and live API workflows still require connectivity.

## Local development (SQLite)

Python 3.11+ is required.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
PYTHONPATH=src uvicorn astro_ai.api:app --reload --port 8080
```

Without `DATABASE_URL`, the application uses a local SQLite database. Do not use this mode for production.

## PostgreSQL with Docker Compose

1. Copy `.env.example` to `.env`.
2. Set a unique development database password.
3. Start the stack:

```bash
docker compose up --build
```

The API container runs `alembic upgrade head` before starting Uvicorn. The PostgreSQL schema is versioned under `migrations/versions`.

For a manually managed PostgreSQL environment:

```bash
export DATABASE_URL='postgresql://astro:your-password@localhost:5432/astro_ai'
alembic upgrade head
PYTHONPATH=src uvicorn astro_ai.api:app --host 0.0.0.0 --port 8080
```

## Astrology calculation conventions

- Ephemeris dependency: XALEN 0.7.0, Apache-2.0. Attribution and license copies are in `THIRD_PARTY_NOTICES.md` and `licenses/`.
- Vedic: Lahiri sidereal positions and Whole Sign houses.
- Western: tropical positions and Placidus houses by default.
- Vimshottari dasha: 365.2425 days per dasha year; this is an explicit product convention, not a claim that every Jyotish school uses the same year basis.
- Panchang values are calculated at the birth timestamp. Local sunrise/day-boundary adjustment is still outstanding.
- Golden vectors are checked in CI. XALEN's published accuracy figures are vendor-reported; independent AstroAI cross-validation and product sign-off remain launch gates.

## Environment configuration

See `.env.example` for variable names. Production deployments must provide:

- `DATABASE_URL` pointing to PostgreSQL.
- `JWT_SECRET_KEY` with a high-entropy secret.
- `PII_MASTER_KEY_B64` containing a persistent 32-byte key encoded as URL-safe Base64.\n- `AI_DAILY_REQUEST_LIMIT` to set the beta per-user UTC daily request budget.\n- `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_SERVICE_NAME`, `OTEL_TRACE_SAMPLE_RATIO` and `LOG_LEVEL` for observability.
- Both Stripe and Razorpay credentials and webhook secrets.
- `STRIPE_LIVE_API=1` and `RAZORPAY_LIVE_API=1` only after provider accounts, webhook endpoints, checkout flows, reconciliation and refund operations have been fully validated.
- `ENV=production`.

Do not commit real credentials or production PII.

## Public beta feature boundaries

- The Puja catalog is preview data. Marketplace booking is disabled in the Render public beta until verified provider onboarding, scheduling, notifications, payment operations, cancellations/refunds and support processes are complete.
- Live FX reference rates are refreshed from Frankfurter and cached for one hour. USD remains available during an upstream outage; non-USD conversion is disabled when no recent rate is available. FX rates are indicative reference rates, not a settlement quote.
- Personalized Muhurat ranking, birth-time rectification and ritual verification endpoints are disabled until their methods, evidence provenance and expert sign-off are complete. The current cross-tradition percentage is a count of matching Ascendant/Sun/Moon signs, not a compatibility or outcome score.

## Tests and CI

```bash
PYTHONPATH=src python -m pytest -q --cov=src/astro_ai --cov-branch --cov-report=term-missing --cov-fail-under=70
npm install
npx playwright install chromium
ENV=test PYTHONPATH=src uvicorn astro_ai.api:app --host 0.0.0.0 --port 8080
npm run test:e2e
```

GitHub Actions runs on pull requests and direct pushes to `main` (avoiding duplicate feature-branch runs). It installs dependencies, applies migrations against PostgreSQL, compiles Python source and migration scripts, builds the production container, validates Azure Bicep, runs pytest with branch coverage and executes Playwright browser tests against the built production Docker image (including the packaged frontend assets), not a host-only FastAPI process or static file server. The initial measured coverage gate is 75% and should be raised as the test suite grows. A separate workflow publishes branch/SHA-tagged images to GHCR on main. PostgreSQL integration tests are skipped when `DATABASE_URL` is not provided. The automated axe scan currently covers the initial homepage state and does not certify every interactive state as WCAG 2.2 AA.

The existing suite is a baseline, not evidence of 100% coverage or production security. The pytest coverage threshold in `pyproject.toml` is not currently the CI acceptance gate.

## Current delivery gates

1. Complete security and authorization remediation.
2. Prove PostgreSQL migrations and runtime behaviour, then define a safe SQLite-to-PostgreSQL data migration for any existing data.
3. Implement provider-specific checkout, signed webhook reconciliation, refunds and payment-state idempotency.
4. Validate astrology calculations against licensed/approved ephemeris datasets.
5. Complete PWA, accessibility, localization, observability, backup/restore and regional compliance work.

See [privacy data lifecycle](docs/privacy-data-lifecycle.md), [Azure staging infrastructure](infra/azure/README.md), [observability and operations](docs/observability-operations.md), [authentication and abuse controls](docs/authentication-abuse-controls.md), [SQLite-to-PostgreSQL migration runbook](docs/sqlite-to-postgres.md), [AI safety and privacy controls](docs/ai-safety-and-privacy.md), [Astrology engine conventions](docs/astrology-engine.md) and [Phase 0 architecture assessment (PR #2)](https://github.com/KulkarniSiddhesh/astro-ai-app/pull/2) for calculation policy and the baseline production blockers.
