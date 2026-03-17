"""
Telemetry pipeline: multi-signal collection, cardinality management,
adaptive sampling, and semantic convention enforcement.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any
import hashlib
import math
import time


# ── Enums ────────────────────────────────────────────────────────────────────

class SemanticConvention(Enum):
    HTTP = "http"
    DB = "db"
    RPC = "rpc"
    MESSAGING = "messaging"
    FaaS = "faas"
    CLOUD = "cloud"
    K8S = "k8s"


class CardinalityRisk(Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class SamplingStrategy(Enum):
    ALWAYS_ON = "always_on"
    ALWAYS_OFF = "always_off"
    PROBABILISTIC = "probabilistic"
    RATE_LIMITING = "rate_limiting"
    TAIL_BASED = "tail_based"
    ADAPTIVE = "adaptive"


class MetricAggregation(Enum):
    LAST = "last"
    SUM = "sum"
    MIN = "min"
    MAX = "max"
    AVG = "avg"
    COUNT = "count"
    HISTOGRAM = "histogram"


# ── Semantic conventions ──────────────────────────────────────────────────────

# Required attribute keys per OTel semantic convention
SEMANTIC_REQUIRED: dict[SemanticConvention, list[str]] = {
    SemanticConvention.HTTP: ["http.method", "http.url", "http.status_code"],
    SemanticConvention.DB: ["db.system", "db.name", "db.operation"],
    SemanticConvention.RPC: ["rpc.system", "rpc.method"],
    SemanticConvention.MESSAGING: ["messaging.system", "messaging.destination"],
    SemanticConvention.K8S: ["k8s.pod.name", "k8s.namespace.name"],
    SemanticConvention.CLOUD: ["cloud.provider", "cloud.region"],
    SemanticConvention.FaaS: ["faas.name", "faas.trigger"],
}


@dataclass
class ConventionViolation:
    """A semantic convention violation for a span or metric."""
    span_id: str
    convention: SemanticConvention
    missing_attributes: list[str]
    severity: str = "warn"

    def is_critical(self) -> bool:
        return len(self.missing_attributes) >= 2


class SemanticConventionEnforcer:
    """Validates telemetry attributes against OTel semantic conventions."""

    def __init__(self, strict: bool = False) -> None:
        self.strict = strict
        self._violations: list[ConventionViolation] = []

    def validate_span(self, span_id: str, attributes: dict[str, Any],
                      convention: SemanticConvention) -> ConventionViolation | None:
        required = SEMANTIC_REQUIRED.get(convention, [])
        missing = [k for k in required if k not in attributes]
        if missing:
            v = ConventionViolation(
                span_id=span_id,
                convention=convention,
                missing_attributes=missing,
                severity="error" if self.strict else "warn",
            )
            self._violations.append(v)
            return v
        return None

    def violation_count(self) -> int:
        return len(self._violations)

    def violations_for_convention(self,
                                   convention: SemanticConvention) -> list[ConventionViolation]:
        return [v for v in self._violations if v.convention == convention]

    def compliance_pct(self, total_spans: int) -> float:
        if total_spans == 0:
            return 100.0
        return max(0.0, (1 - len(self._violations) / total_spans) * 100.0)


# ── Cardinality management ────────────────────────────────────────────────────

@dataclass
class LabelSet:
    """A metric label combination with cardinality tracking."""
    metric_name: str
    labels: dict[str, str] = field(default_factory=dict)

    def fingerprint(self) -> str:
        key = self.metric_name + str(sorted(self.labels.items()))
        return hashlib.md5(key.encode()).hexdigest()[:12]

    def label_count(self) -> int:
        return len(self.labels)


class CardinalityManager:
    """
    Tracks unique label combinations per metric to detect cardinality explosions.
    High cardinality → excessive time series → memory/storage pressure.
    """
    LOW_THRESHOLD = 100
    MEDIUM_THRESHOLD = 1_000
    HIGH_THRESHOLD = 10_000

    def __init__(self) -> None:
        self._series: dict[str, set[str]] = {}   # metric_name → set of fingerprints
        self._dropped: int = 0
        self._limits: dict[str, int] = {}         # metric_name → hard limit

    def set_limit(self, metric_name: str, limit: int) -> None:
        self._limits[metric_name] = limit

    def observe(self, label_set: LabelSet) -> bool:
        """Returns True if accepted, False if cardinality limit exceeded."""
        name = label_set.metric_name
        fp = label_set.fingerprint()
        if name not in self._series:
            self._series[name] = set()
        limit = self._limits.get(name, self.HIGH_THRESHOLD)
        if fp in self._series[name]:
            return True
        if len(self._series[name]) >= limit:
            self._dropped += 1
            return False
        self._series[name].add(fp)
        return True

    def cardinality(self, metric_name: str) -> int:
        return len(self._series.get(metric_name, set()))

    def risk(self, metric_name: str) -> CardinalityRisk:
        n = self.cardinality(metric_name)
        if n >= self.HIGH_THRESHOLD:
            return CardinalityRisk.CRITICAL
        if n >= self.MEDIUM_THRESHOLD:
            return CardinalityRisk.HIGH
        if n >= self.LOW_THRESHOLD:
            return CardinalityRisk.MEDIUM
        return CardinalityRisk.LOW

    def total_series(self) -> int:
        return sum(len(v) for v in self._series.values())

    def dropped_count(self) -> int:
        return self._dropped

    def metric_names(self) -> list[str]:
        return list(self._series.keys())


# ── Sampling strategies ───────────────────────────────────────────────────────

@dataclass
class ProbabilisticSampler:
    """Samples a fixed percentage of traces."""
    sample_rate: float = 0.1   # 0.0 – 1.0
    _sampled: int = 0
    _dropped: int = 0

    def should_sample(self, trace_id: str) -> bool:
        bucket = (int(hashlib.md5(trace_id.encode()).hexdigest(), 16) % 1000) / 1000.0
        decision = bucket < self.sample_rate
        if decision:
            self._sampled += 1
        else:
            self._dropped += 1
        return decision

    def effective_rate(self) -> float:
        total = self._sampled + self._dropped
        return self._sampled / total if total > 0 else 0.0


@dataclass
class RateLimitingSampler:
    """Allows at most N traces per second."""
    max_traces_per_second: int = 100
    _window_start: float = field(default_factory=time.time)
    _count_in_window: int = 0
    _dropped: int = 0

    def should_sample(self) -> bool:
        now = time.time()
        if now - self._window_start >= 1.0:
            self._window_start = now
            self._count_in_window = 0
        if self._count_in_window < self.max_traces_per_second:
            self._count_in_window += 1
            return True
        self._dropped += 1
        return False

    def current_rate(self) -> int:
        return self._count_in_window

    def dropped_count(self) -> int:
        return self._dropped


@dataclass
class AdaptiveSampler:
    """
    Dynamically adjusts sample rate based on error rate and throughput
    to maintain signal while controlling volume.
    """
    target_rate_pct: float = 5.0       # default 5% base rate
    min_rate_pct: float = 1.0
    max_rate_pct: float = 50.0
    error_rate_threshold: float = 5.0  # % — above this, always sample errors
    _current_rate: float = 5.0
    _total_seen: int = 0
    _total_sampled: int = 0
    _error_traces: int = 0

    def adjust(self, error_rate_pct: float, throughput_per_sec: float) -> float:
        """Recalculate sample rate based on current conditions."""
        # High error rate: increase sampling to capture more context
        if error_rate_pct >= self.error_rate_threshold:
            self._current_rate = min(self.max_rate_pct,
                                     self._current_rate * 1.5)
        # Low throughput: can afford higher sampling
        elif throughput_per_sec < 10:
            self._current_rate = min(self.max_rate_pct,
                                     self._current_rate * 1.2)
        # High throughput: reduce to control volume
        elif throughput_per_sec > 1000:
            self._current_rate = max(self.min_rate_pct,
                                     self._current_rate * 0.8)
        else:
            # Drift back to target
            self._current_rate = (
                self._current_rate * 0.9 + self.target_rate_pct * 0.1
            )
        return round(self._current_rate, 2)

    def should_sample(self, trace_id: str, is_error: bool = False) -> bool:
        self._total_seen += 1
        if is_error and self._current_rate >= self.error_rate_threshold:
            self._error_traces += 1
            self._total_sampled += 1
            return True
        bucket = (int(hashlib.md5(trace_id.encode()).hexdigest(), 16) % 10000) / 10000.0
        if bucket < (self._current_rate / 100.0):
            self._total_sampled += 1
            return True
        return False

    def current_rate_pct(self) -> float:
        return self._current_rate

    def effective_rate_pct(self) -> float:
        if self._total_seen == 0:
            return 0.0
        return (self._total_sampled / self._total_seen) * 100.0


# ── Metric aggregation pipeline ───────────────────────────────────────────────

@dataclass
class MetricBuffer:
    """Buffers raw metric observations for aggregation."""
    metric_name: str
    aggregation: MetricAggregation
    _values: list[float] = field(default_factory=list)
    _labels: dict[str, str] = field(default_factory=dict)

    def record(self, value: float) -> None:
        self._values.append(value)

    def aggregate(self) -> float | None:
        if not self._values:
            return None
        agg = self.aggregation
        if agg == MetricAggregation.LAST:
            return self._values[-1]
        if agg == MetricAggregation.SUM:
            return sum(self._values)
        if agg == MetricAggregation.MIN:
            return min(self._values)
        if agg == MetricAggregation.MAX:
            return max(self._values)
        if agg == MetricAggregation.AVG:
            return sum(self._values) / len(self._values)
        if agg == MetricAggregation.COUNT:
            return float(len(self._values))
        return None

    def percentile(self, p: float) -> float | None:
        if not self._values:
            return None
        sorted_v = sorted(self._values)
        idx = max(0, int(math.ceil(p * len(sorted_v))) - 1)
        return sorted_v[idx]

    def flush(self) -> list[float]:
        values = list(self._values)
        self._values.clear()
        return values

    def observation_count(self) -> int:
        return len(self._values)


# ── Telemetry Pipeline orchestrator ──────────────────────────────────────────

class TelemetryPipeline:
    """
    End-to-end telemetry pipeline: semantic convention enforcement,
    cardinality management, adaptive sampling, and metric aggregation.
    """

    def __init__(self) -> None:
        self.enforcer = SemanticConventionEnforcer()
        self.cardinality_manager = CardinalityManager()
        self.adaptive_sampler = AdaptiveSampler()
        self.rate_limiter = RateLimitingSampler()
        self._metric_buffers: dict[str, MetricBuffer] = {}
        self._spans_received: int = 0
        self._spans_sampled: int = 0
        self._metrics_received: int = 0

    def receive_span(self, trace_id: str, span_id: str,
                     attributes: dict[str, Any],
                     convention: SemanticConvention | None = None,
                     is_error: bool = False) -> bool:
        """Returns True if span is sampled and should be exported."""
        self._spans_received += 1
        if convention:
            self.enforcer.validate_span(span_id, attributes, convention)
        sampled = self.adaptive_sampler.should_sample(trace_id, is_error)
        if sampled:
            self._spans_sampled += 1
        return sampled

    def receive_metric(self, metric_name: str, value: float,
                       labels: dict[str, str],
                       aggregation: MetricAggregation = MetricAggregation.LAST) -> bool:
        """Returns True if metric was accepted (not dropped for cardinality)."""
        self._metrics_received += 1
        ls = LabelSet(metric_name=metric_name, labels=labels)
        if not self.cardinality_manager.observe(ls):
            return False
        key = ls.fingerprint()
        if key not in self._metric_buffers:
            self._metric_buffers[key] = MetricBuffer(metric_name, aggregation, _labels=labels)
        self._metric_buffers[key].record(value)
        return True

    def flush_metrics(self) -> dict[str, float | None]:
        """Flush all metric buffers and return aggregated values."""
        result = {}
        for key, buf in self._metric_buffers.items():
            result[f"{buf.metric_name}:{key}"] = buf.aggregate()
            buf.flush()
        return result

    def pipeline_stats(self) -> dict:
        return {
            "spans_received": self._spans_received,
            "spans_sampled": self._spans_sampled,
            "span_sample_rate_pct": round(
                self.adaptive_sampler.effective_rate_pct(), 2),
            "metrics_received": self._metrics_received,
            "total_time_series": self.cardinality_manager.total_series(),
            "cardinality_dropped": self.cardinality_manager.dropped_count(),
            "convention_violations": self.enforcer.violation_count(),
        }
