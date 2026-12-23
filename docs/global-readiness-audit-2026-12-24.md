# AstroAI Global Readiness Audit

**Audit date:** 2026-12-24  
**Repository:** `KulkarniSiddhesh/astro-ai-app`  
**Working branch:** `feature/global-readiness-and-automation`  
**Release status:** Not yet merged or deployed

## Executive assessment

The initial public-beta audit found that the application could generate a chart using a hardcoded birth date, time and fallback city. The browser tests did not exercise that journey. The deeper audit also found unvalidated astrology scoring and placeholder marketplace integrations.

The immediate defects have been corrected or the affected functionality has been disabled so that the application does not present fabricated results as real services. The current branch is a safer global beta foundation, **not a declaration of global commercial readiness**.

## Remediations in this branch

| Area | Remediation |
|---|---|
| Birth details | Removed default birth date and time; chart generation no longer runs on initial page load. |
| City search | Removed the 10-city static list. Added server-side global Photon search with settlement filtering, coordinates, country and IANA timezone resolution. |
| Timezone | Chart requests and new account/Guruji registration require explicit IANA timezones; UTC is no longer silently substituted for missing input. |
| Location service safety | Added per-IP rate limiting, one-request-per-second upstream throttling, six-hour in-process caching and visible OpenStreetMap attribution. |
| Currency rates | Removed baked-in exchange-rate values. Rates are refreshed from Frankfurter reference data and cached; USD remains available if the provider is unavailable. |
| Currency precision | Uses ISO 4217 minor-unit precision, including zero-decimal and three-decimal currencies; display formatting uses the browser's locale. |
| Stale chart state | Changing birth date, time or city invalidates the previously calculated chart. |
| Muhurat ranking | Removed the weekday-weighted scoring and fixed time slots. API remains disabled pending astronomical and local Panchang validation. |
| Birth-time rectification | Removed the heuristic that did not use milestone years. API remains disabled pending an independently validated method. |
| Ritual verification | Removed the false signed-verification label. The public verification endpoint remains disabled pending media provenance, consent and trusted signing. |
| Guruji/temple | Removed fabricated video/temple meeting URLs and the automatic Kashi fallback. |
| Marketplace | Production booking is disabled by default. Catalog is explicitly preview-only until provider, scheduling, notification, payment, refund and support operations exist. |
| AI disclosure | UI distinguishes a configured LLM provider from the deterministic chart-based fallback. Current zero-cost Render configuration has no LLM credentials. |
| API protection | Added rate limits for city search and chart computation; API docs are disabled in production. |
| CI | Runs on PRs and direct pushes to main, avoiding duplicate feature-branch runs; browser tests target the real FastAPI app, not a static file server. |
| Test coverage | CI enforces a 75% branch-coverage floor and includes city-search, timezone and birth-chart browser journey tests. |

## Second-pass hardcoding audit

The second source scan confirms the following are no longer present in the production UI/API path:

- Static 10-city list and first-city fallback.
- Hardcoded sample birth date/time.
- Automatic chart generation at page load.
- Baked-in INR/GBP/EUR/CAD/AUD/SGD/AED exchange rates.
- Hardcoded currency-symbol formatting.
- Silent UTC fallback for chart, registration or Guruji timezone input.
- Fabricated Guruji and temple meeting URLs.
- Hardcoded weekday Muhurat time slots exposed through the API.
- Hardcoded Jupiter habit focus.
- Unsupported "verified puja" marketing claims.

The Puja catalogue still contains seeded names, descriptions and base USD prices in source code. It is clearly preview-only and must move to an administrable product/catalogue source before commercial rollout. USD remains the safe initial display currency; users can select from currencies returned by the live reference-rate provider.

## Remaining release blockers

| Priority | Gap | Required work |
|---|---|---|
| P0 for commercial launch | Live AI inference | Configure a genuinely free provider allowance or keep the deterministic fallback clearly disclosed. No paid provider is assumed. |
| P0 for commercial launch | Marketplace operations | Real provider verification, availability, scheduling, notifications, cancellations, refunds, support and live payment reconciliation. Booking remains disabled. |
| P0 for astrology trust | Muhurat and rectification | Expert-reviewed calculation specification, independent reference vectors, historical timezone tests and accuracy sign-off. |
| P0 for evidence claims | Ritual verification | Trusted capture, consent, media provenance, signer identity, key management and independent verification. |
| P1 | Geocoding availability | Photon public demo is best-effort and can throttle or change. For meaningful scale, use a contracted service or operate a maintained geocoder. |
| P1 | FX and pricing | Frankfurter/ECB reference rates are indicative, not settlement rates. Add timestamp/age visibility, regional price policy and provider-specific currency support before enabling payments. |
| P1 | Localization | UI is English-only. Add translation resources, locale-aware date/time/number formats, regional content and accessibility review. |
| P1 | Security lifecycle | Add verified email, password recovery, account/session management and a documented key-rotation procedure. |
| P1 | Data operations | Demonstrate automated backups, restore tests, retention/deletion policy and incident recovery on the chosen free database tier. |
| P1 | Observability | Add actionable health, latency, error-rate, upstream dependency and quota alerts; the free hosting tier has cold starts and no production SLA. |
| P1 | Release governance | Protect `main`, require PR review and successful CI checks, and prevent direct untested merges. |
| P2 | Automated journey coverage | Extend browser coverage for privacy export/delete, account recovery, Guruji onboarding, payment sandbox, mobile browsers and accessibility. Booking/payment journeys cannot be fully exercised until their real providers are enabled. |

## Zero-cost deployment constraints

The Render Free + Neon Free architecture is retained. Photon and Frankfurter are free public upstreams, but neither is a production availability guarantee. Render Free can sleep and cold-start. The current setup is appropriate for a limited public beta and engineering validation, not an uptime or scale commitment.

## Release gate

Do not merge this branch until the latest PR checks pass. After merge, verify Render deployment, `/healthz`, city search from multiple regions, chart generation with DST/historical birth dates, USD-only fallback during FX outage, and that marketplace booking remains disabled in production.
