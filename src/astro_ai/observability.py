import json
import logging
import os
from datetime import datetime, timezone

_otel_configured = False


class JsonLogFormatter(logging.Formatter):
    """Emit structured logs without request bodies, query strings or user identifiers."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for field in ("request_id", "http_method", "http_route", "status_code", "duration_ms", "exception_type"):
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            payload["exception_type"] = record.exc_info[0].__name__
        return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


def configure_logging() -> None:
    root = logging.getLogger()
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        root.addHandler(handler)
    root.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())


def configure_tracing(application) -> None:
    """Enable OTLP tracing only when an explicit collector endpoint is configured."""
    global _otel_configured
    endpoint = os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    if not endpoint:
        return

    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased

    if not _otel_configured:
        resource = Resource.create({
            "service.name": os.environ.get("OTEL_SERVICE_NAME", "astroai-api"),
            "deployment.environment": os.environ.get("ENV", "development"),
        })
        provider = TracerProvider(
            resource=resource,
            sampler=ParentBased(TraceIdRatioBased(float(os.environ.get("OTEL_TRACE_SAMPLE_RATIO", "0.1")))),
        )
        exporter_endpoint = endpoint.rstrip("/")
        if not exporter_endpoint.endswith("/v1/traces"):
            exporter_endpoint += "/v1/traces"
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=exporter_endpoint)))
        trace.set_tracer_provider(provider)
        HTTPXClientInstrumentor().instrument()
        _otel_configured = True

    FastAPIInstrumentor.instrument_app(application)
