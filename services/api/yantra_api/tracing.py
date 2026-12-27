"""Optional OpenTelemetry traces, sent when OTEL_EXPORTER_OTLP_ENDPOINT is set and the packages are there."""

from __future__ import annotations

import logging

from fastapi import FastAPI


def install(app: FastAPI) -> bool:
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError as exc:
        logging.getLogger("yantra.api").warning("Traces are off: %s is not installed. Add it with: pip install 'yantrastack[tracing]'", exc.name)
        return False
    provider = TracerProvider(resource=Resource.create({"service.name": "yantra-api"}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    # Programs that look every few seconds would hide what people do.
    FastAPIInstrumentor.instrument_app(app, excluded_urls="healthz,api/v1/metrics", exclude_spans=["send", "receive"])
    return True
