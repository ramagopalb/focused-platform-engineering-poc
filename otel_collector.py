"""
OTel Collector engine: processor/exporter/receiver pipeline simulation.

Demonstrates deep OpenTelemetry Collector expertise — configuration,
processors, exporters, receivers, sampling, and multi-backend routing.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any
import hashlib
import time


# ── Enums & constants ────────────────────────────────────────────────────────

class SignalType(Enum):
    TRACES = "traces"
    METRICS = "metrics"
    LOGS = "logs"


class ExporterType(Enum):
    PROMETHEUS = "prometheus"
    HONEYCOMB = "honeycomb"
    JAEGER = "jaeger"
    OTLP = "otlp"
    LOGGING = "logging"


class ProcessorType(Enum):
    BATCH = "batch"
    MEMORY_LIMITER = "memory_limiter"
    ATTRIBUTES = "attributes"
    FILTER = "filter"
    TAIL_SAMPLER = "tail_sampler"
    SPAN_METRICS = "span_metrics"


class ReceiverType(Enum):
    OTLP = "otlp"
    PROMETHEUS = "prometheus"
    HOST_METRICS = "hostmetrics"
    JAEGER = "jaeger"
    ZIPKIN = "zipkin"


class SamplingDecision(Enum):
    SAMPLE = "sample"
    DROP = "drop"
    PENDING = "pending"


# ── Telemetry data models ────────────────────────────────────────────────────

@dataclass
class Span:
    trace_id: str
    span_id: str
    name: str
    service_name: str
    duration_ms: float
    status_code: int = 0          # 0=OK, 1=ERROR
    attributes: dict[str, Any] = field(default_factory=dict)
    events: list[dict] = field(default_factory=list)
    parent_span_id: str | None = None
    timestamp: float = field(default_factory=time.time)

    def is_error(self) -> bool:
        return self.status_code == 1

    def add_attribute(self, key: str, value: Any) -> None:
        self.attributes[key] = value

    def add_event(self, name: str, attrs: dict | None = None) -> None:
        self.events.append({"name": name, "timestamp": time.time(), "attributes": attrs or {}})


@dataclass
class MetricPoint:
    name: str
    value: float
    labels: dict[str, str] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    metric_type: str = "gauge"   # gauge | counter | histogram | summary


@dataclass
class LogRecord:
    body: str
    severity: str = "INFO"       # DEBUG | INFO | WARN | ERROR | FATAL
    service_name: str = ""
    trace_id: str = ""
    span_id: str = ""
    attributes: dict[str, Any] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)

    def severity_level(self) -> int:
        return {"DEBUG": 0, "INFO": 1, "WARN": 2, "ERROR": 3, "FATAL": 4}.get(self.severity, 1)


# ── Processors ───────────────────────────────────────────────────────────────

@dataclass
class BatchProcessor:
    """Accumulates telemetry and flushes in batches to reduce export calls."""
    max_batch_size: int = 512
    send_batch_timeout_ms: int = 200
    _buffer: list = field(default_factory=list)
    _flushes: int = 0

    def process(self, item: Any) -> list[Any]:
        self._buffer.append(item)
        if len(self._buffer) >= self.max_batch_size:
            return self.flush()
        return []

    def flush(self) -> list[Any]:
        batch = list(self._buffer)
        self._buffer.clear()
        if batch:
            self._flushes += 1
        return batch

    def pending(self) -> int:
        return len(self._buffer)


@dataclass
class MemoryLimiterProcessor:
    """Drops telemetry when memory pressure exceeds configured thresholds."""
    limit_mib: int = 512
    spike_limit_mib: int = 128
    _current_usage_mib: float = 0.0
    _dropped: int = 0

    def set_memory_usage(self, mib: float) -> None:
        self._current_usage_mib = mib

    def should_drop(self) -> bool:
        return self._current_usage_mib >= self.limit_mib

    def process(self, item: Any) -> Any | None:
        if self.should_drop():
            self._dropped += 1
            return None
        return item

    @property
    def dropped_count(self) -> int:
        return self._dropped

    def utilization_pct(self) -> float:
        return min(100.0, (self._current_usage_mib / self.limit_mib) * 100)


@dataclass
class AttributesProcessor:
    """Add, update, delete, or hash span/metric/log attributes."""
    actions: list[dict] = field(default_factory=list)  # [{action, key, value}]

    def add_action(self, action: str, key: str, value: str = "") -> None:
        self.actions.append({"action": action, "key": key, "value": value})

    def process_span(self, span: Span) -> Span:
        for a in self.actions:
            action, key, value = a["action"], a["key"], a.get("value", "")
            if action == "insert" and key not in span.attributes:
                span.attributes[key] = value
            elif action == "update":
                span.attributes[key] = value
            elif action == "upsert":
                span.attributes[key] = value
            elif action == "delete":
                span.attributes.pop(key, None)
            elif action == "hash" and key in span.attributes:
                span.attributes[key] = hashlib.sha256(
                    str(span.attributes[key]).encode()).hexdigest()[:16]
        return span

    def process_log(self, log: LogRecord) -> LogRecord:
        for a in self.actions:
            action, key, value = a["action"], a["key"], a.get("value", "")
            if action in ("insert", "upsert"):
                log.attributes[key] = value
            elif action == "delete":
                log.attributes.pop(key, None)
        return log


@dataclass
class FilterProcessor:
    """Include or exclude telemetry based on attribute conditions."""
    include_conditions: list[dict] = field(default_factory=list)
    exclude_conditions: list[dict] = field(default_factory=list)
    _dropped: int = 0

    def add_include(self, attr: str, value: str) -> None:
        self.include_conditions.append({"attr": attr, "value": value})

    def add_exclude(self, attr: str, value: str) -> None:
        self.exclude_conditions.append({"attr": attr, "value": value})

    def _matches(self, attrs: dict, conditions: list[dict]) -> bool:
        return any(attrs.get(c["attr"]) == c["value"] for c in conditions)

    def should_keep_span(self, span: Span) -> bool:
        if self.exclude_conditions and self._matches(span.attributes, self.exclude_conditions):
            self._dropped += 1
            return False
        if self.include_conditions and not self._matches(span.attributes, self.include_conditions):
            self._dropped += 1
            return False
        return True

    def should_keep_metric(self, metric: MetricPoint) -> bool:
        if self.exclude_conditions and self._matches(metric.labels, self.exclude_conditions):
            self._dropped += 1
            return False
        if self.include_conditions and not self._matches(metric.labels, self.include_conditions):
            self._dropped += 1
            return False
        return True

    @property
    def dropped_count(self) -> int:
        return self._dropped


@dataclass
class TailSamplingProcessor:
    """
    Tail-based sampler: buffers complete traces, then decides SAMPLE/DROP
    based on configurable policies (error, latency, probabilistic).
    """
    decision_wait_ms: int = 30000
    error_policy_enabled: bool = True
    latency_threshold_ms: float = 500.0
    probabilistic_rate: float = 0.1     # 10% base rate
    _traces: dict[str, list[Span]] = field(default_factory=dict)
    _decisions: dict[str, SamplingDecision] = field(default_factory=dict)
    _sampled: int = 0
    _dropped: int = 0

    def add_span(self, span: Span) -> None:
        self._traces.setdefault(span.trace_id, []).append(span)
        self._decisions[span.trace_id] = SamplingDecision.PENDING

    def decide(self, trace_id: str) -> SamplingDecision:
        spans = self._traces.get(trace_id, [])
        if not spans:
            return SamplingDecision.DROP
        # Error policy: always sample traces with errors
        if self.error_policy_enabled and any(s.is_error() for s in spans):
            self._decisions[trace_id] = SamplingDecision.SAMPLE
            self._sampled += 1
            return SamplingDecision.SAMPLE
        # Latency policy: sample slow traces
        total_duration = sum(s.duration_ms for s in spans)
        if total_duration >= self.latency_threshold_ms:
            self._decisions[trace_id] = SamplingDecision.SAMPLE
            self._sampled += 1
            return SamplingDecision.SAMPLE
        # Probabilistic policy
        trace_hash = int(hashlib.md5(trace_id.encode()).hexdigest(), 16)
        bucket = (trace_hash % 1000) / 1000.0
        if bucket < self.probabilistic_rate:
            self._decisions[trace_id] = SamplingDecision.SAMPLE
            self._sampled += 1
            return SamplingDecision.SAMPLE
        self._decisions[trace_id] = SamplingDecision.DROP
        self._dropped += 1
        return SamplingDecision.DROP

    def sampling_rate(self) -> float:
        total = self._sampled + self._dropped
        return self._sampled / total if total > 0 else 0.0

    def pending_traces(self) -> int:
        return sum(1 for d in self._decisions.values() if d == SamplingDecision.PENDING)


# ── Receivers ────────────────────────────────────────────────────────────────

@dataclass
class OTLPReceiver:
    """Accepts telemetry over gRPC and HTTP endpoints."""
    grpc_endpoint: str = "0.0.0.0:4317"
    http_endpoint: str = "0.0.0.0:4318"
    _received_spans: int = 0
    _received_metrics: int = 0
    _received_logs: int = 0

    def receive_spans(self, spans: list[Span]) -> int:
        self._received_spans += len(spans)
        return len(spans)

    def receive_metrics(self, metrics: list[MetricPoint]) -> int:
        self._received_metrics += len(metrics)
        return len(metrics)

    def receive_logs(self, logs: list[LogRecord]) -> int:
        self._received_logs += len(logs)
        return len(logs)

    @property
    def total_received(self) -> int:
        return self._received_spans + self._received_metrics + self._received_logs

    def stats(self) -> dict:
        return {
            "spans": self._received_spans,
            "metrics": self._received_metrics,
            "logs": self._received_logs,
            "total": self.total_received,
        }


@dataclass
class HostMetricsReceiver:
    """Scrapes host-level metrics: CPU, memory, disk, network."""
    collection_interval_s: int = 10
    scrapers: list[str] = field(default_factory=lambda: ["cpu", "memory", "disk", "network"])
    _last_scraped: float = 0.0

    def scrape(self, cpu_pct: float, mem_pct: float,
               disk_read_mbps: float, net_rx_mbps: float) -> list[MetricPoint]:
        now = time.time()
        self._last_scraped = now
        return [
            MetricPoint("system.cpu.utilization", cpu_pct / 100.0,
                        {"state": "user"}, now),
            MetricPoint("system.memory.utilization", mem_pct / 100.0,
                        {"state": "used"}, now),
            MetricPoint("system.disk.io", disk_read_mbps,
                        {"device": "sda", "direction": "read"}, now),
            MetricPoint("system.network.io", net_rx_mbps,
                        {"device": "eth0", "direction": "receive"}, now),
        ]

    def seconds_since_scrape(self) -> float:
        if self._last_scraped == 0:
            return float("inf")
        return time.time() - self._last_scraped


# ── Exporters ────────────────────────────────────────────────────────────────

@dataclass
class PrometheusExporter:
    """Exposes metrics in Prometheus exposition format."""
    endpoint: str = "0.0.0.0:8889"
    namespace: str = ""
    _metrics: dict[str, MetricPoint] = field(default_factory=dict)
    _export_count: int = 0

    def export(self, metrics: list[MetricPoint]) -> int:
        for m in metrics:
            self._metrics[m.name] = m
        self._export_count += len(metrics)
        return len(metrics)

    def exposition_text(self) -> str:
        lines = []
        for name, m in self._metrics.items():
            prom_name = name.replace(".", "_").replace("-", "_")
            if self.namespace:
                prom_name = f"{self.namespace}_{prom_name}"
            label_str = ",".join(f'{k}="{v}"' for k, v in m.labels.items())
            if label_str:
                lines.append(f"{prom_name}{{{label_str}}} {m.value}")
            else:
                lines.append(f"{prom_name} {m.value}")
        return "\n".join(lines)

    def metric_count(self) -> int:
        return len(self._metrics)


@dataclass
class HoneycombExporter:
    """Exports traces and metrics to Honeycomb via OTLP."""
    api_key: str = ""
    dataset: str = "production"
    endpoint: str = "https://api.honeycomb.io"
    _exported_spans: int = 0
    _exported_events: int = 0

    def export_spans(self, spans: list[Span]) -> dict:
        self._exported_spans += len(spans)
        self._exported_events += sum(len(s.events) for s in spans)
        return {
            "exported": len(spans),
            "dataset": self.dataset,
            "status": "ok",
        }

    def exported_count(self) -> int:
        return self._exported_spans


@dataclass
class JaegerExporter:
    """Exports traces to Jaeger via gRPC."""
    endpoint: str = "jaeger-collector:14250"
    _exported_spans: int = 0
    _export_errors: int = 0

    def export(self, spans: list[Span]) -> bool:
        self._exported_spans += len(spans)
        return True

    def exported_count(self) -> int:
        return self._exported_spans


# ── Pipeline ──────────────────────────────────────────────────────────────────

@dataclass
class Pipeline:
    """A named signal pipeline: receiver → processors → exporters."""
    name: str
    signal_type: SignalType
    receivers: list = field(default_factory=list)
    processors: list = field(default_factory=list)
    exporters: list = field(default_factory=list)
    _processed: int = 0
    _dropped: int = 0

    def add_receiver(self, receiver: Any) -> None:
        self.receivers.append(receiver)

    def add_processor(self, processor: Any) -> None:
        self.processors.append(processor)

    def add_exporter(self, exporter: Any) -> None:
        self.exporters.append(exporter)

    def process_spans(self, spans: list[Span]) -> list[Span]:
        result = []
        for span in spans:
            current = span
            for proc in self.processors:
                if isinstance(proc, MemoryLimiterProcessor):
                    current = proc.process(current)
                    if current is None:
                        self._dropped += 1
                        break
                elif isinstance(proc, AttributesProcessor):
                    current = proc.process_span(current)
                elif isinstance(proc, FilterProcessor):
                    if not proc.should_keep_span(current):
                        self._dropped += 1
                        current = None
                        break
                elif isinstance(proc, TailSamplingProcessor):
                    proc.add_span(current)
                    decision = proc.decide(current.trace_id)
                    if decision == SamplingDecision.DROP:
                        self._dropped += 1
                        current = None
                        break
            if current is not None:
                result.append(current)
                self._processed += 1
        return result

    def stats(self) -> dict:
        return {
            "name": self.name,
            "signal": self.signal_type.value,
            "processed": self._processed,
            "dropped": self._dropped,
        }


# ── Collector ────────────────────────────────────────────────────────────────

class OTelCollector:
    """
    Simulates an OpenTelemetry Collector with multiple pipelines,
    health-check endpoint, and per-pipeline routing.
    """

    def __init__(self) -> None:
        self.pipelines: dict[str, Pipeline] = {}
        self._start_time = time.time()
        self._healthy = True

    def add_pipeline(self, pipeline: Pipeline) -> None:
        self.pipelines[pipeline.name] = pipeline

    def get_pipeline(self, name: str) -> Pipeline | None:
        return self.pipelines.get(name)

    def pipeline_names(self) -> list[str]:
        return list(self.pipelines.keys())

    def route_spans(self, spans: list[Span], pipeline_name: str) -> list[Span]:
        pipeline = self.pipelines.get(pipeline_name)
        if pipeline is None:
            raise KeyError(f"Pipeline '{pipeline_name}' not found")
        return pipeline.process_spans(spans)

    def health(self) -> dict:
        return {
            "status": "healthy" if self._healthy else "unhealthy",
            "uptime_s": round(time.time() - self._start_time, 2),
            "pipelines": len(self.pipelines),
        }

    def set_healthy(self, value: bool) -> None:
        self._healthy = value

    def is_healthy(self) -> bool:
        return self._healthy

    def aggregate_stats(self) -> dict:
        total_processed = sum(p._processed for p in self.pipelines.values())
        total_dropped = sum(p._dropped for p in self.pipelines.values())
        return {
            "total_processed": total_processed,
            "total_dropped": total_dropped,
            "pipeline_count": len(self.pipelines),
            "drop_rate_pct": round(
                total_dropped / (total_processed + total_dropped) * 100, 2
            ) if (total_processed + total_dropped) > 0 else 0.0,
        }
