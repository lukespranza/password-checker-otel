"""OpenTelemetry setup shared by all services (one copy is baked into each image)."""
import os
import socket

from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor


def setup(service_name, views=()):
    """Configure tracing and metrics. Call once, before creating the Flask app.

    The exporter endpoint comes from OTEL_EXPORTER_OTLP_ENDPOINT (set in the
    Kubernetes manifest), so nothing is hard-coded here.
    """
    resource = Resource.create(
        {
            "service.name": service_name,
            # Unique per process, so pods and gunicorn workers do not overwrite
            # each other's metrics in the Collector/Prometheus.
            "service.instance.id": f"{socket.gethostname()}-{os.getpid()}",
        }
    )

    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(tracer_provider)

    reader = PeriodicExportingMetricReader(OTLPMetricExporter(), export_interval_millis=10000)
    metrics.set_meter_provider(
        MeterProvider(resource=resource, metric_readers=[reader], views=list(views))
    )
