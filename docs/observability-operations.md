# Observability and operational baseline

## Application instrumentation

- Every HTTP request receives an `X-Request-ID`. A caller-supplied value is accepted only when it matches a bounded safe character set; otherwise a UUID is generated.
- JSON request logs include timestamp, level, method, route template, status, duration and request ID. They do not include request bodies, query strings, email addresses or user IDs.
- API responses use `Cache-Control: no-store`.
- Security response headers include `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy` and a restrictive `Permissions-Policy`.
- `/healthz` checks database connectivity.
- Optional OpenTelemetry tracing instruments FastAPI and HTTPX and exports OTLP HTTP traces when `OTEL_EXPORTER_OTLP_ENDPOINT` is configured. The default sampling ratio is 10%.

## Configuration

- `OTEL_EXPORTER_OTLP_ENDPOINT`: collector endpoint; the API appends `/v1/traces` if absent.
- `OTEL_SERVICE_NAME`: defaults to `astroai-api`.
- `OTEL_TRACE_SAMPLE_RATIO`: defaults to `0.1`.
- `LOG_LEVEL`: defaults to `INFO`.

## Production operations still required

- Deploy an OTLP collector and configure secure transport/credentials appropriate to the hosting network.
- Create dashboards for API latency/error rate, DB pool health, LLM latency/fallbacks, payment webhook outcomes, booking conversion and rate-limit activity.
- Define customer-facing SLOs and paging thresholds.
- Configure WAF/edge rate limiting for registration, login, password recovery, OTP and payment endpoints. Application throttles are keyed by hashed email or user/booking identity and do not replace IP/device reputation controls.
- Configure HSTS, TLS policy, CSP and trusted-proxy settings at the edge. HSTS is intentionally not asserted by the application behind an unknown proxy.
- Add distributed metrics and token/cost telemetry before enabling paid LLM traffic at scale.
- Validate logs/traces for PII before connecting a production collector.
