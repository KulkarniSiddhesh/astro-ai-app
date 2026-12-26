# AstroAI Global

**An AI-assisted astrology and guided spiritual-experience product foundation.**

AstroAI Global explores a global experience that brings together Vedic (sidereal) and Western (tropical) astrology, personalised chart context and a future Guruji / e-Puja marketplace. The engineering focus is on trustworthy calculations, privacy-conscious handling of birth details, transparent AI boundaries and a foundation that can be operated responsibly across regions.

> **Release status: MVP foundation / staging preparation. Production launch is not approved.** CI and infrastructure artefacts exist, but no Azure resources are currently deployed. Live payments, marketplace booking and several advanced astrology services remain gated.

[Repository](https://github.com/KulkarniSiddhesh/astro-ai-app) · [Global readiness audit](docs/global-readiness-audit-2026-12-24.md) · [Production readiness gates](docs/production-readiness.md) · [Architecture and operations](docs/observability-operations.md)

---

## Product direction

The product direction combines:

- Dual-tradition chart experiences with clearly stated calculation conventions.
- AI-assisted explanations grounded in server-calculated chart context.
- A guided Guruji and spiritual-services discovery experience.
- A future marketplace for verified providers and e-Puja services.
- A progressive web app designed for an international audience.

The repository distinguishes implemented foundations from preview catalogues, disabled workflows and future product capabilities. Spiritual or astrological interpretations are not represented as scientifically validated predictions.

## Implemented engineering foundations

### Application and data

- FastAPI REST API with Python 3.11+.
- PostgreSQL as the intended deployed system of record, with Alembic-managed schema migrations.
- SQLite support for local development and isolated tests.
- Encrypted birth-profile PII using AES-256-GCM; production requires a persistent, securely managed master key.
- IANA timezone handling and global city search through the Photon geocoder, with visible OpenStreetMap attribution.

### Astrology calculation conventions

- Vedic calculations use Lahiri sidereal positions and Whole Sign houses.
- Western calculations use tropical positions and Placidus houses by default.
- Vimshottari dasha uses an explicitly documented 365.2425-day year convention.
- Golden reference vectors are included in CI.

These are explicit product conventions, not a claim that every astrological tradition or school uses the same methods. Independent cross-validation and domain-expert sign-off remain release requirements. Panchang local sunrise/day-boundary adjustment is still outstanding.

### AI, privacy and abuse controls

- AI requests require authentication and use server-recomputed chart facts with an allowlisted context.
- Common direct identifiers are redacted before provider calls.
- Provider circuit breakers and configurable per-user daily request limits are implemented.
- API responses use a no-store cache policy; structured request logs include correlation IDs.
- Optional OpenTelemetry tracing and security headers are available.

### Payments and marketplace boundaries

- Stripe PaymentIntent and Razorpay order adapters, signed webhook verification and idempotent payment-event storage are present.
- Live payment processing remains disabled for the current zero-cost public-beta configuration; production-like merchant checkout, reconciliation and refund operations have not been validated.
- The Puja catalogue is preview data. Marketplace booking remains disabled pending provider verification, scheduling, notifications, payment operations, cancellations, refunds and support readiness.
- Muhurat ranking, birth-time rectification and ritual verification remain disabled until their methods and evidence requirements are validated.

### Platform and operations

- PWA manifest, app-shell service worker and installable web experience.
- Docker-based application packaging and PostgreSQL migration workflow.
- Azure Bicep staging infrastructure baseline, Key Vault references and managed-identity design.
- GitHub Actions CI for migrations, Python tests, container build, Bicep validation and browser/accessibility checks.
- GHCR image publishing and a manual Azure staging deployment workflow with immutable image tags and health-check steps.

**Infrastructure templates and deployment workflows are not evidence that cloud resources have been provisioned.** The current readiness record states that Azure staging resources have not yet been deployed.

## Architecture overview

```text
Web / PWA Client
      |
      v
FastAPI REST API
      |
      +---- Authentication, authorization and abuse controls
      |
      +---- Chart / ephemeris calculation services
      |
      +---- AI orchestration and provider boundary
      |
      +---- Guruji / marketplace and payment adapters
      |
      +---- Privacy, observability and operational services
      |
      v
PostgreSQL + Alembic migrations
      |
      +---- Encrypted birth-profile data
      +---- Accounts, sessions and usage records
      +---- Payment events and application records
```

Key implementation areas include `src/astro_ai/api.py`, `ephemeris.py`, `ai_orchestrator.py`, `security.py`, `payments.py` and `observability.py`.

## Local development

### Prerequisites

- Python 3.11+
- Node.js (for Playwright browser tests)
- Docker and Docker Compose (for the PostgreSQL stack)

### SQLite development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
PYTHONPATH=src uvicorn astro_ai.api:app --reload --port 8080
```

Without `DATABASE_URL`, local development uses SQLite. This mode is not the production deployment configuration.

### PostgreSQL development

1. Copy `.env.example` to `.env`.
2. Set a unique local database password and the required development secrets.
3. Start the stack:

```bash
docker compose up --build
```

The API container applies Alembic migrations before starting. For manual PostgreSQL setup:

```bash
export DATABASE_URL='postgresql://astro:your-password@localhost:5432/astro_ai'
alembic upgrade head
PYTHONPATH=src uvicorn astro_ai.api:app --host 0.0.0.0 --port 8080
```

Never commit real credentials or production personal data. See `.env.example` for the configuration surface and the security documentation for key-management requirements.

## Tests and CI

Run the Python test and branch-coverage suite:

```bash
PYTHONPATH=src python -m pytest -q --cov=src/astro_ai --cov-branch --cov-report=term-missing --cov-fail-under=75
```

Run the browser suite:

```bash
npm install
npx playwright install chromium
ENV=test PYTHONPATH=src uvicorn astro_ai.api:app --host 0.0.0.0 --port 8080
npm run test:e2e
```

The CI workflow provisions PostgreSQL, applies migrations, compiles source, builds the production container, validates Azure Bicep, runs Python tests with a 75% branch-coverage floor, and executes Playwright / accessibility checks against the built production image.

A passing CI run demonstrates the checks encoded in that workflow. It does not establish production security, regulatory compliance, merchant readiness, astrology accuracy sign-off or a successful cloud deployment.

## Current release gates

Before staging and commercial launch, the project must close the gates documented in [production readiness](docs/production-readiness.md) and the [global readiness audit](docs/global-readiness-audit-2026-12-24.md). Key areas include:

1. Provision and verify the Azure staging environment and its identity / secret configuration.
2. Complete security, session lifecycle and authorization review, including penetration and abuse testing.
3. Validate chart calculations against approved reference datasets and obtain domain-expert sign-off.
4. Complete merchant onboarding, payment reconciliation, refunds, notification delivery and financial operations before enabling live payments.
5. Complete privacy, retention, deletion, regional legal and data-residency reviews for target markets.
6. Prove backups, restore, incident response, monitoring and operational support.
7. Complete accessibility and multilingual product validation across core user journeys.

The zero-cost public-beta setup uses free-tier and public upstream services. These have quotas, cold starts and no production availability guarantees; they are appropriate for limited validation, not a commercial uptime commitment.

## Documentation

- [Global readiness audit](docs/global-readiness-audit-2026-12-24.md)
- [Production readiness and rollout gates](docs/production-readiness.md)
- [AI safety and privacy controls](docs/ai-safety-and-privacy.md)
- [Privacy data lifecycle](docs/privacy-data-lifecycle.md)
- [Authentication and abuse controls](docs/authentication-abuse-controls.md)
- [Astrology engine conventions](docs/astrology-engine.md)
- [Observability and operations](docs/observability-operations.md)
- [SQLite-to-PostgreSQL migration runbook](docs/sqlite-to-postgres.md)
- [Azure staging infrastructure](infra/azure/README.md)
- [Third-party notices and licences](THIRD_PARTY_NOTICES.md)

---

*Independent product and engineering initiative. Interpretive content is informational and should not be treated as medical, financial or other professional advice. Marketplace and payment features remain subject to the release gates above.*
