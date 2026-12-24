# Zero-cost customer pilot: Render + Neon

## Decision and hard budget constraint

The launch constraint is **₹0 recurring infrastructure spend until the first paying customer**. Do not add a paid service, paid plan, card-backed usage, or an overage-capable resource to this deployment.

This setup is a **public early-access pilot**, not a production-grade service with an uptime or recovery SLA. Render explicitly says its Free instances should not be used for production applications. Use this only while the product is pre-revenue and users accept intermittent availability and cold starts. Do not process live payments or collect high-risk identity/KYC documents.

## Architecture

- **Source of truth:** GitHub `main`.
- **Development workspace:** Replit can be used as an editor/preview workspace. Import this GitHub repository; do not rely on Replit's production database or paid publishing for the zero-cost deployment.
- **Application host:** Render Free Docker web service in Singapore.
- **Database:** Neon Free PostgreSQL. Create two independent Neon projects:
  - one for development;
  - one for the customer-facing pilot.
- **Database isolation:** The pilot service receives only the pilot project's connection string. Never point it at the development database.
- **Location search:** OpenStreetMap-derived Photon geocoding plus the `timezonefinder` package; no paid API key is required. Keep attribution visible, cache lookups and treat the public geocoder as best-effort with no uptime guarantee.
- **FX reference data:** Frankfurter's free reference-rate API; cache rates and fall back to USD-only display if the feed is unavailable.
- **AI inference:** The current Render configuration has no LLM provider credentials. The app therefore uses a deterministic chart-based fallback and explicitly labels it; it does not provide live generative-AI readings until a provider with a usable free allowance is configured. Do not add a paid provider under the ₹0 constraint.
- **Secrets:** Render environment settings only. Never commit or paste secret values into GitHub.

## Verified free-tier constraints (recheck before provisioning)

- Render Free web services provide 750 shared instance-hours per workspace/month, use 512 MB RAM, spin down after 15 minutes without inbound traffic, and can take about a minute to wake. The filesystem is ephemeral; local SQLite and uploaded files are not persistent. Render may restart free services at any time. Render states that Free instances are not for production applications.
- Neon Free currently advertises 100 compute-hours per project/month, 1 GB storage per project, 5 GB monthly public network transfer, and scale-to-zero behavior. These are quotas, not an uptime guarantee.
- Free-tier quotas and terms can change. Keep usage alerts visible and do not enable paid overages.

Official references:
- Render free limits: https://render.com/docs/free
- Render pricing: https://render.com/pricing
- Neon plans: https://neon.com/docs/introduction/plans
- Replit development/production database behavior: https://docs.replit.com/features/data-and-storage/development-and-production

## Provisioning

1. Create a free Render account using GitHub. Select only the Free compute plan. Do not add a payment method or select paid add-ons.
2. Create a Neon Free project for the development database.
3. Create a second, independent Neon Free project for the pilot database. Choose a region close to the Render service (Singapore if offered).
4. Copy the pilot database connection string. Require TLS/SSL (use Neon's SSL-enabled connection string).
5. In Render, create a Blueprint from this repository after this branch is merged. Select the `main` branch and apply `render.yaml`.
6. Set the four secret values in the Render service's environment settings:
   - `DATABASE_URL`: pilot Neon connection string only.
   - `JWT_SECRET_KEY`: unique random secret, at least 32 bytes.
   - `PII_MASTER_KEY_B64`: 32 random bytes encoded as URL-safe Base64. Back it up securely; losing it makes encrypted birth profiles unreadable.
   - `OTP_HMAC_SECRET`: separate unique random secret, at least 32 bytes.
7. Deploy and verify `/healthz` returns HTTP 200. The container applies Alembic migrations before starting FastAPI.
8. Confirm the application is using the pilot database and that the development database contains no customer records.

## Required application safeguards

- Keep Stripe and Razorpay live-mode flags set to `0`. Do not add live payment credentials.
- Keep `MARKETPLACE_BOOKING_ENABLED=0`. The Puja catalog is preview-only until provider, scheduling, notification, payment, cancellation/refund and support operations are actually available.
- Use low AI request limits until external AI providers and their data-processing terms are reviewed.
- Do not store payment card data, government IDs, Guruji KYC documents, or other high-risk identity records.
- Birth details are sensitive personal data: retain encryption, least-privilege access, deletion/export controls, and a documented manual database export/restore rehearsal before inviting external testers.
- Do not use the Render container filesystem for uploads, SQLite, or durable application state.
- Do not add a keep-alive ping to defeat Render sleep; it consumes the shared free hours and undermines the provider's free-tier model.
- Monitor Render instance hours and Neon compute/storage/egress. Stop the service if it approaches quota rather than allowing an overage.
- Make the beta status and expected availability clear to users.

## Recovery and rollback

- Keep the pilot database separate from development.
- Before each schema-changing release, take a Neon-supported export/backup and test migrations against the development project first.
- If a deployment fails, roll back the application commit in GitHub; do not reset or replace the pilot database.
- Test restore from an export before collecting meaningful customer data.

## Replit-specific note

Replit development databases are included free, but Replit production databases are usage-billed for compute and storage. Replit publishing uses usage-based deployment resources and may ask for a payment method. Therefore Replit is not the selected zero-cost public host. Use it as the development workspace only; keep GitHub as source of truth.

## Exit criteria for paid infrastructure

Only after the first paying customer and explicit approval:
- move the API to an always-on production host;
- enable managed backups and recovery objectives;
- add monitoring/alerting and incident response;
- enable payments only after end-to-end reconciliation and legal/tax readiness.
