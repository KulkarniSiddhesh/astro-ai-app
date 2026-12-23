# Azure staging infrastructure

This Bicep template provisions a **single-region staging baseline**:

- Azure Container Apps Environment with VNet integration.
- Azure Container App with HTTPS ingress, readiness/liveness probes and managed identity.
- Azure Database for PostgreSQL Flexible Server with private delegated subnet and public access disabled.
- Key Vault with RBAC, purge protection, private endpoint and private DNS.
- User-assigned managed identity with Key Vault Secrets User access.
- Log Analytics workspace for Container Apps logs.
- API environment configured for PostgreSQL, persistent PII encryption key, JWT secret, test-mode payments and bounded AI usage.

## Before deployment

1. Build and publish the application container to GHCR. The image must include the Alembic migrations and the runtime starts with `alembic upgrade head`.
2. Create an Azure resource group in the selected region.
3. Create a GHCR read-only package token for the Container Apps registry pull.
4. Generate separate high-entropy JWT and booking OTP HMAC secrets, plus a persistent 32-byte PII key encoded as URL-safe Base64.
5. Choose a unique PostgreSQL admin password.
6. Review quotas and regional availability for Container Apps, PostgreSQL Flexible Server, private endpoints and private DNS.

The example parameter file contains placeholders only. **Never put passwords, tokens, JWT keys or PII encryption keys in the parameter file or source control.** Supply secure parameters from a protected shell/secret manager.

## Validate the template

```bash
az bicep build --file infra/azure/main.bicep
```

## Deploy staging

```bash
az group create --name rg-astroai-staging --location centralindia

az deployment group create \
  --resource-group rg-astroai-staging \
  --template-file infra/azure/main.bicep \
  --parameters @infra/azure/parameters.staging.example.json \
  --parameters \
    registryPassword="$GHCR_READ_PACKAGES_TOKEN" \
    dbAdminPassword="$ASTROAI_DB_ADMIN_PASSWORD" \
    jwtSecretKey="$ASTROAI_JWT_SECRET" \
    piiMasterKeyB64="$ASTROAI_PII_MASTER_KEY_B64"
```

Review deployment outputs for the Container App FQDN, PostgreSQL server and Key Vault. The app runs with `ENV=staging`; live Stripe/Razorpay flags remain disabled.

## Important architecture limits

This is not a production multi-region topology. Before production:

- Put Azure Front Door Premium and WAF in front of the app; restrict origin access so traffic cannot bypass the WAF.
- Add zone-redundant PostgreSQL HA, geo-redundant backups and tested point-in-time restore.
- Define regional data-residency boundaries and separate data planes where required by law/customer contracts.
- Add private ingress or approved edge-origin restrictions, private outbound dependencies and network egress policy.
- Configure production payment and LLM secrets in Key Vault only after provider/legal review.
- Add autoscaling based on CPU, HTTP concurrency and queue depth; validate SLOs and failover.
- Run database restore, secret rotation, incident response and regional disaster-recovery exercises.

No Azure resources have been deployed by this repository change. The template must be validated against the target subscription's quotas, policy assignments and regional feature availability before use.

## GitHub Actions deployment (recommended)

The repository includes a manual, OIDC-based workflow at `.github/workflows/deploy-azure-staging.yml`. It deploys an **immutable GHCR commit-SHA image** and waits for `/healthz` to become healthy.

### One-time Azure setup

1. Create the resource group `rg-astroai-staging` in the target subscription and region.
2. Create an Entra application/service principal and configure a federated credential with subject:
   `repo:KulkarniSiddhesh/astro-ai-app:ref:refs/heads/main`
   and issuer `https://token.actions.githubusercontent.com`.
3. Grant that deployment identity **Contributor** and **User Access Administrator** on `rg-astroai-staging`. The second role is required because the template grants the runtime managed identity access to Key Vault.
4. Ensure the subscription has quota for Container Apps, PostgreSQL Flexible Server, private endpoints and the required network resources.
5. Ensure the GHCR package is readable using a dedicated read-only package token.

### GitHub repository secrets

Configure these secrets before running the workflow:

- `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`
- `GHCR_REGISTRY_USERNAME`, `GHCR_READ_PACKAGES_TOKEN` (PAT with `read:packages`)
- `ASTROAI_DB_ADMIN_PASSWORD`
- `ASTROAI_JWT_SECRET`
- `ASTROAI_OTP_HMAC_SECRET` (separate high-entropy secret)
- `ASTROAI_PII_MASTER_KEY_B64` (persistent 32-byte key encoded as URL-safe Base64)

Never put these values in workflow YAML, parameter files or source control. Back up the PII key securely: losing it makes encrypted birth profiles unreadable.

### Run deployment

1. Confirm the required GHCR image was published by the main-branch build workflow.
2. Open **Actions → Deploy AstroAI staging to Azure → Run workflow**.
3. Supply the exact 40-character commit SHA used as the GHCR image tag (not the moving `main` tag).
4. Keep the default `centralindia` region unless a reviewed residency/latency decision requires another region.
5. Confirm the deployment output and successful `/healthz` check.

The workflow does not deploy automatically on every push. It is manual by design so a staging rollout is an explicit release decision. It does not deploy production.
