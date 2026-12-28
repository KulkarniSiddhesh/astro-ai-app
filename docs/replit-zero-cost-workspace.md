# Replit workspace setup — zero-cost constraint

## Decision

Replit is the preferred development workspace for AstroAI Global. The GitHub repository remains the source of truth. The hard commercial constraint is **₹0 out-of-pocket until the first paying customer**.

This configuration is for running the app inside the Replit workspace against its included development PostgreSQL database. It does **not** publish the app or create a production database.

## Import the GitHub repository

1. Sign in to the user's existing Replit account.
2. Choose **Create App** / **Import from GitHub**.
3. Import `https://github.com/KulkarniSiddhesh/astro-ai-app`.
4. Select the `main` branch.
5. Keep the Replit App private while configuring it.
6. Do not start a paid trial, choose a paid plan, add a payment method, buy credits, or enable top-ups.

## Run inside the workspace

- Replit should provision its included development PostgreSQL database for the imported App.
- The workspace should expose `DATABASE_URL` automatically. Do not paste database credentials into chat or commit them.
- The `.replit` run command applies Alembic migrations and starts FastAPI on port 3000.
- Open the Replit web preview and verify `/` and `/healthz`.
- This is a development/preview environment. It may stop when the workspace sleeps and is not a dependable public customer endpoint.

## Do not publish yet

Replit documentation states:
- Development databases are included free with each Replit App.
- Production databases incur compute and storage usage charges.
- Publishing can incur usage-based deployment charges; Autoscale, Reserved VM and Scheduled deployments are billed, and static hosting is only for static assets.
- Replit's Starter plan is no longer available to new builders as of November 2026. Existing Starter users may have limited monthly cloud credits, but these credits and the account's current entitlement must be checked.

Official documentation:
- Development vs production databases: https://docs.replit.com/features/data-and-storage/development-and-production
- Publishing and database billing: https://docs.repl.it/billing/about-usage-based-billing
- Publishing types and costs: https://docs.replit.com/features/publishing/deployment-types
- Starter plan: https://docs.replit.com/billing/plans/starter-plan

Do not click Publish until the account's plan, remaining monthly credits, publishing cost estimate, production database charges, and payment-method requirements are confirmed to be zero. Do not assume an included development database means the published app's production database is free.

## Customer-facing zero-cost pilot gate

Before public launch, establish whether the Replit account has sufficient included credits to publish the FastAPI service and create a separate customer-facing database without:
- a paid subscription;
- a payment method;
- a trial that converts to paid;
- credit top-ups or pay-as-you-go charges;
- overage billing.

If not, do not publish from Replit. Keep the app in private workspace preview and evaluate a separate genuinely free host/database combination. Never connect development and customer-facing traffic to the same database just to bypass production database billing.

## Safety restrictions for the pilot

- Use synthetic/test data until production hosting and data protection are validated.
- Keep Stripe and Razorpay live mode disabled.
- Do not collect government IDs, payment card data, or Guruji KYC documents.
- Keep persistent JWT, OTP HMAC and PII encryption secrets in Replit Secrets; never commit them.
- Do not expose secret values in logs, screenshots, chat or GitHub.
- Keep GitHub CI as the required validation gate before changes are promoted.
