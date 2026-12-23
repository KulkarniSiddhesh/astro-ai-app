# Free staging deployment (Render + Neon)

This is the no-Azure, no-credit-card path for a personal/demo staging environment.

## Hosting layout

- **Application:** Render free Docker web service, deployed from this GitHub repository.
- **Database:** Neon Free PostgreSQL. Use Neon rather than Render's free Postgres: Render's free database expires after 30 days.
- **Region:** Render Singapore is the closest supported Render region to India. Select the nearest Neon region available to your account.
- **Cost target:** $0/month while usage remains inside both providers' free allowances.

This is for development, demos and controlled acceptance testing only. It is not production hosting.

## One-time setup

1. Create a free account at https://render.com/ using GitHub. Render's documented free Docker service does not require a credit card.
2. Create a free PostgreSQL project at https://neon.com/. Copy its connection string and ensure it includes sslmode=require.
3. In Render, choose **New → Blueprint**, connect `KulkarniSiddhesh/astro-ai-app`, select branch `main`, and apply the repository's `render.yaml`.
4. In the Render service environment settings, set the four values marked `sync: false`:
   - `DATABASE_URL`: Neon PostgreSQL connection string (keep it private).
   - `JWT_SECRET_KEY`: generate a unique random secret of at least 32 bytes.
   - `PII_MASTER_KEY_B64`: generate 32 random bytes and URL-safe Base64 encode them. Back this key up securely; losing it makes encrypted birth profiles unreadable.
   - `OTP_HMAC_SECRET`: generate a separate random secret of at least 32 bytes.
5. Trigger the first deploy. The container applies Alembic migrations before starting Uvicorn.
6. Verify the service's `/healthz` endpoint returns HTTP 200 and `{"status":"ok","version":"2.0.0"}`.

Do not paste secrets into GitHub issues, source files or chat. Enter them only in the provider's secret/environment-variable UI.

## Free-tier constraints

- Render free web services use 512 MB RAM, share 750 free instance hours per workspace each month, and spin down after 15 minutes without inbound traffic. The next request can take about a minute to wake the service.
- Render's free service filesystem is ephemeral. Do not store user uploads or SQLite data there.
- Neon Free currently includes 100 compute-hours per project/month, 1 GB database storage per project and 5 GB monthly public network transfer. Compute scales to zero after inactivity; the first database request may have a cold start.
- Render's free PostgreSQL is deliberately not used here because it expires after 30 days and has no backups.
- Free allowances and provider terms can change. Monitor usage in both dashboards and do not add a paid resource or payment method.
- Email delivery, SMS/OTP delivery, live payments, background workers and reliable always-on availability are not part of this free deployment.

## Security and operational boundaries

- Use synthetic/test data only. Do not onboard real customers or store real birth details, identity documents, payment data or Guruji KYC information on this free staging environment.
- Keep Stripe/Razorpay live flags disabled. Do not configure production payment credentials.
- Back up the PII encryption key separately from the database. A changed key cannot decrypt data encrypted by the old key.
- A free service can be suspended, restarted or become unavailable; no uptime SLA or production backup guarantee is provided.

## Future migration

The app remains a Dockerized FastAPI service using PostgreSQL and Alembic. Moving from Render/Neon to Azure Container Apps or another container platform should require environment/infrastructure configuration changes, not an application rewrite.
