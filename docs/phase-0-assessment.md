# Phase 0 — Architecture and Readiness Assessment

**Repository:** `KulkarniSiddhesh/astro-ai-app`  
**Baseline branch:** `main`  
**Assessment branch:** `phase0/architecture-assessment`  
**Assessment type:** Source-level review. Runtime tests and deployment validation are pending.

## Executive assessment

The repository is a functional-looking MVP scaffold with a single FastAPI service, a single-page HTML frontend, SQLite persistence, a seeded puja catalog, basic account flows, and prototype astrology/AI/payment modules.

It is **not production-ready** for a global launch. The immediate blockers are not feature gaps; they are runtime packaging, persistence architecture, authorization boundaries, encryption-key lifecycle, payment correctness, and the accuracy/traceability of astrological calculations.

Do not connect real customers, payment credentials, production birth data, or verified Guruji operations until the P0 items below are addressed and tested.

## What exists today

- FastAPI application and REST routes in `src/astro_ai/api.py`.
- SQLite schema and connection wrapper in `src/astro_ai/db.py`.
- Password hashing and hand-built HS256 access tokens in `src/astro_ai/auth.py`.
- AES-GCM birth-profile encryption in `src/astro_ai/security.py`.
- Approximate chart calculations in `src/astro_ai/ephemeris.py`.
- LLM caller/fallback wrapper in `src/astro_ai/ai_orchestrator.py`.
- Puja catalog, Guruji onboarding, matching and booking logic in `src/astro_ai/guruji.py`.
- Payment order/signature scaffolding in `src/astro_ai/payments.py`.
- Habits, synastry, birth-profile and privacy services in `src/astro_ai/services.py`.
- Prediction journal in `src/astro_ai/journal.py`.
- Experimental consensus, calibration, decision-window, rectification and ritual-hash functions in `src/astro_ai/novel_engine.py`.
- One HTML frontend in `web/index.html`.
- One unittest module in `tests/test_all.py`.

## Confirmed P0 blockers

| ID | Area | Finding | Required outcome |
|---|---|---|---|
| P0-01 | Runtime packaging | `ai_orchestrator.py` imports `httpx`, but it is only in the optional dev dependencies. The Dockerfile installs production dependencies only. | Add required runtime dependencies and prove the production image starts. |
| P0-02 | Persistence | The repository uses SQLite only. Compose defines PostgreSQL and Redis, but application code does not use `DATABASE_URL` or `REDIS_URL`. | Implement PostgreSQL via SQLAlchemy/psycopg and Alembic; introduce Redis only for defined cache/session/rate-limit use cases. |
| P0-03 | Booking authorization | Authenticated users can call booking status and OTP routes without ownership or assigned-Guruji checks. | Enforce actor, booking ownership, assigned provider, and valid state-transition rules in the service layer. |
| P0-04 | Journal authorization | Outcome recording uses prediction ID without checking that it belongs to the authenticated user. | Enforce ownership in the data access/service query and add cross-user tests. |
| P0-05 | Payment authorization and lifecycle | Payment verification does not bind the booking to the authenticated user. Webhook verification only returns a verified response and does not update payment state. | Use provider-native signature verification, reconcile provider events idempotently, and enforce booking ownership. |
| P0-06 | Payment UX/integration | The browser creates an order but does not invoke Stripe Checkout/Payment Element or Razorpay Checkout. It displays order metadata and calls the booking confirmed. | Complete provider checkout, handle pending/success/failure/cancel states, and only confirm paid status from trusted provider evidence. |
| P0-07 | Encryption key lifecycle | `PIIVault` generates an ephemeral key when no environment key is present. Persisted ciphertext can become undecryptable after process restart. | Require managed production keys, persist key versions, support rotation, and fail startup when required secrets are absent. |
| P0-08 | Astrology correctness | Planet positions use simplified mean-motion approximations; ascendant, Navamsa, Dasha and Panchang logic are not production-grade astronomical calculations. | Adopt a licensed/approved ephemeris, document calculation conventions, and pass golden datasets across timezones and historical dates. |
| P0-09 | Frontend injection | User-entered questions and AI output are interpolated into `innerHTML`. | Render untrusted content as text or use a vetted sanitizer; add XSS regression tests. |
| P0-10 | Ritual evidence | The proof endpoint accepts caller-supplied hashes and labels a hash manifest as signed/tamper-evident without verifying source media or producing a digital signature. | Model evidence provenance, verify uploaded media, sign canonical manifests with managed keys, and use accurate product language. |
| P0-11 | Admin bootstrap | When `ADMIN_BOOTSTRAP_EMAIL` is configured, public self-registration of that email triggers admin promotion. There is no email verification before promotion. | Replace this with a one-time, out-of-band bootstrap process requiring a controlled secret or identity-provider authorization. |

## Additional P1 gaps

- No active CI workflow is present in the repository tree. The README's 100% coverage statement is not currently enforced by an active pipeline.
- Password policy is minimal; there is no login/register rate limiting, email verification, or account recovery flow.
- JWT validation is custom-built and has no revocation/session lifecycle. Account deletion does not invalidate already-issued tokens.
- The nearby-Guruji endpoint returns the full Guruji profile, including phone and precise coordinates.
- Privacy export omits birth profiles and Guruji records. Audit-log retention/deletion policy is undefined.
- Guruji booking allocation has no durable slot/calendar conflict model or concurrency-safe reservation mechanism. Status transitions are not constrained.
- Currency conversion uses static rates. VAT/GST, refunds, disputes, reconciliation and country-specific payment availability are not implemented.
- LLM calls have no rate/cost controls, observability, retry policy, or prompt-injection boundary. User questions themselves may contain personal data.
- Decision-window scores are weekday/seed heuristics, not calculations from actual transits or location-specific Muhurta.
- Birth-time rectification does not use the supplied milestone years in its scoring.
- Frontend is a responsive single HTML page, not yet a complete installable PWA. There is no manifest/service worker, localization framework, or accessibility test suite.
- Docker Compose requires a `.env` file and includes PostgreSQL/Redis services that the application currently ignores.
- Health check reports a static OK response rather than checking database and critical dependencies.

## Recommended target architecture

1. **API/application:** FastAPI with explicit service/repository boundaries, typed request validation, dependency injection, structured errors, rate limiting and observability.
2. **Data:** PostgreSQL as system of record; Alembic migrations; encrypted birth-profile payloads with key versioning; Redis only for deliberate cache, rate-limit and short-lived coordination use cases.
3. **Identity/security:** Mature JWT/OIDC implementation, verified email, secure refresh/session lifecycle, password policy, role and resource authorization, secrets manager/KMS, audit trail.
4. **Astrology domain:** A replaceable ephemeris adapter, versioned calculation settings (ayanamsha, house system, node model, timezone database), golden test vectors, and explicit confidence/limitations in user-facing output.
5. **AI:** Provider adapters, prompt/version management, input/output safety, PII minimization, usage budgets, timeouts, retries, fallback telemetry and grounded response evaluation.
6. **Marketplace:** Guruji verification workflow, availability calendar, atomic booking/slot reservation, lifecycle state machine, notification delivery, cancellations/refunds and dispute handling.
7. **Payments:** Provider-specific adapters, hosted/embedded checkout, signed webhook processing, idempotency, reconciliation and localized tax/invoice support.
8. **Frontend:** Componentized responsive PWA, secure auth storage, accessible navigation/forms, localization, analytics consent and automated accessibility checks.
9. **Operations:** CI gates, IaC, environment separation, secrets rotation, OpenTelemetry, dashboards/alerts, backup/restore drills, SLOs and canary releases.

## Execution order

### Gate 0 — Stabilize and prove the baseline
- Add CI and run existing tests.
- Fix production dependency/installability issues.
- Add a minimal API smoke test and container build/start test.
- Establish test coverage as a measured baseline; do not claim 100% until it is achieved.

### Gate 1 — Security and data integrity
- Close the booking, prediction, payment and Guruji authorization gaps.
- Protect PII and remove sensitive fields from public responses.
- Implement key management, token lifecycle, rate limits and audit controls.
- Add cross-user/abuse regression tests.

### Gate 2 — Core platform foundation
- Move to PostgreSQL and migrations.
- Introduce repository/service boundaries and transaction-safe booking allocation.
- Add observability, health/readiness checks, backups and deployment automation.

### Gate 3 — Domain correctness and commercial readiness
- Replace approximate chart calculations with a validated ephemeris.
- Rework payment checkout/webhooks and tax/currency handling.
- Implement actual Guruji scheduling, notifications, refunds and ritual-evidence provenance.

### Gate 4 — Global customer experience
- Build the installable accessible PWA, localization, OAuth and communication flows.
- Run security, performance, accessibility, privacy and regional launch-readiness reviews.

## Acceptance gates before production

- Reproducible clean build and passing CI.
- No unresolved critical/high security findings.
- Cross-user authorization tests pass for every user-owned resource.
- Birth data remains decryptable across restarts and key rotation.
- Payment state is derived from verified provider events and is idempotent.
- Astrology engine passes agreed golden datasets and calculation conventions.
- Backup restore and data deletion/export workflows are demonstrated.
- Accessibility, privacy, performance and operational SLOs are measured.
- Marketplace KYC, booking, cancellation and support operations are staffed and auditable.

## Scope note

This is a source-level architecture assessment based on the current repository. No production environment, external payment account, ephemeris license, deployment secret, or live Guruji workflow was exercised. Runtime and deployment conclusions remain pending the baseline CI run and a controlled staging environment.
