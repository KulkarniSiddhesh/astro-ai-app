# AstroAI Global — production readiness and rollout gates

**Current status: staging deployment is prepared; production launch is not approved.**

## Delivered in the repository

- Authorization hardening, account-role controls and encrypted birth-profile PII.
- PostgreSQL persistence and Alembic migrations, with a dry-run-first SQLite migration utility.
- Signed Stripe/Razorpay webhook reconciliation and payment-state validation.
- XALEN-based Vedic sidereal and Western tropical chart calculations with golden reference tests.
- AI input allowlisting, provider circuit breakers, per-user usage controls and safe fallback behavior.
- Installable PWA shell, API no-cache policy, accessible authentication dialog and automated Playwright/axe smoke checks.
- Hashed rate-limit buckets, structured request logs, request IDs, security headers and optional OpenTelemetry.
- Azure staging Bicep baseline, Key Vault references, managed identity, private PostgreSQL networking and GHCR image publishing.
- Authenticated privacy export/account erasure and one-time booking OTP verification with HMAC at rest, payment gating and consumption.
- Manual Azure OIDC staging deployment workflow with immutable image-tag validation and post-deploy health check.

## Verified release evidence

- The main branch CI passed on the integrated PRs, including PostgreSQL migrations, Python tests, Docker build, Bicep compilation and browser accessibility/PWA checks.
- GHCR published the main image for commit `74a197398cfcc5edfc1f097cb9ddd6a3ef1dcce3`:
  `ghcr.io/kulkarnisiddhesh/astro-ai-app:74a197398cfcc5edfc1f097cb9ddd6a3ef1dcce3`
- A main-branch image was successfully published for commit `74a197398cfcc5edfc1f097cb9ddd6a3ef1dcce3`. Subsequent main-branch commits are also published with immutable commit-SHA tags; use the current approved SHA recorded in [staging deployment issue #22](https://github.com/KulkarniSiddhesh/astro-ai-app/issues/22). No Azure resources have been deployed yet.
- The uploaded ZIP archive and temporary extraction workflow are no longer in `main`.

## P0 — required before staging deployment

1. Create `rg-astroai-staging` in the approved Azure subscription and region.
2. Configure an Entra service principal with GitHub OIDC federation for `repo:KulkarniSiddhesh/astro-ai-app:ref:refs/heads/main`.
3. Grant Contributor and User Access Administrator on the staging resource group.
4. Configure the required GitHub secrets listed in [the Azure deployment runbook](../infra/azure/README.md).
5. Run **Actions → Deploy AstroAI staging to Azure** with the immutable image SHA above.
6. Complete staging acceptance: health, registration/login, PII encryption/decryption, chart golden vectors, payment test mode/webhooks, privacy export/erasure, OTP payment gating/consumption, backup/restore and log/trace visibility.

## P0 — required before public commercial launch

- Complete live Stripe/Razorpay merchant onboarding, secrets, webhook registration, refunds/cancellations, reconciliation and finance sign-off.
- Implement and verify customer notification delivery (Twilio/SendGrid or approved providers). The current arrival OTP is displayed in the customer booking UI; external SMS/email delivery is not yet integrated.
- Complete tax treatment (VAT/GST/sales tax), FX source/refresh policy, invoices and accounting reconciliation for each target market.
- Complete privacy/legal review for GDPR, UK GDPR, applicable US state privacy laws, India DPDP, data residency, retention, processor agreements and deletion propagation.
- Obtain ephemeris licensing/legal approval and astrology-domain expert sign-off for representative chart vectors.
- Run security assessment, penetration testing, abuse testing and a full WCAG 2.2 AA audit across booking, Guruji, payment, errors and mobile states.
- Establish production SLOs, alerting, incident response, support escalation, backup retention, tested point-in-time restore and disaster recovery.

## P1 — scale and product differentiation

- Add Redis for distributed caching and rate limiting with explicit cache boundaries; never cache raw birth PII or authenticated responses.
- Add Google/Apple OAuth with account-linking and recovery controls.
- Add multilingual mantra co-pilot with reviewed translations, safe prompt boundaries and audio quality controls.
- Implement ritual evidence with consent, provenance, anti-fraud review and privacy-preserving proof. A Merkle hash alone must not be marketed as proof that a ritual physically occurred.
- Define a canary rollout strategy, autoscaling thresholds, regional data-residency boundaries and multi-region recovery.

## Release decision

Do not enable live payments or open public Guruji dispatch until the P0 commercial, legal, notification and operational gates are signed off. Passing CI demonstrates code/build validation; it does not establish production readiness, legal compliance, provider readiness or successful Azure deployment.
