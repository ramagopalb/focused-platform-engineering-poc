"""
Observability backend: multi-backend routing, query API, dashboard management,
alert evaluation, and retention policy enforcement for observability data.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any
import hashlib
import math
import time


# ── Enums ────────────────────────────────────────────────────────────────────

class BackendType(Enum):
    HONEYCOMB = "honeycomb"
    PROMETHEUS = "prometheus"
    JAEGER = "jaeger"
    GRAFANA = "grafana"
    ELASTICSEARCH = "elasticsearch"
    LOKI = "loki"


class QueryType(Enum):
    INSTANT = "instant"
    RANGE = "range"
    EXEMPLAR = "exemplar"


class AlertRuleState(Enum):
    INACTIVE = "inactive"
    PENDING = "pending"
    FIRING = "firing"
    RESOLVED = "resolved"


class RetentionTier(Enum):
    HOT = "hot"       # fast query, high cost
    WARM = "warm"     # medium query, medium cost
    COLD = "cold"     # slow query, low cost
    ARCHIVE = "archive"


class DashboardStatus(Enum):
    DRAFT = "draft"
    PUBLISHED = "published"
    DEPRECATED = "deprecated"


# ── Backend registration & health ─────────────────────────────────────────────

@dataclass
class BackendEndpoint:
    """Registered observability backend with health tracking."""
    backend_id: str
    backend_type: BackendType
    endpoint: str
    api_key: str = ""
    dataset: str = ""
    healthy: bool = True
    _last_check: float = field(default_factory=time.time)
    _error_count: int = 0
    _request_count: int = 0

    def record_request(self, success: bool) -> None:
        self._request_count += 1
        if not success:
            self._error_count += 1
            if self._error_count >= 3:
                self.healthy = False
        else:
            self._error_count = max(0, self._error_count - 1)
            if self._error_count == 0:
                self.healthy = True
        self._last_check = time.time()

    def error_rate_pct(self) -> float:
        if self._request_count == 0:
            return 0.0
        return (self._error_count / self._request_count) * 100.0

    def seconds_since_check(self) -> float:
        return time.time() - self._last_check


# ── Routing ───────────────────────────────────────────────────────────────────

@dataclass
class RoutingRule:
    """Route telemetry signals to specific backends based on conditions."""
    rule_id: str
    name: str
    signal_type: str   # traces | metrics | logs
    condition_attr: str = ""
    condition_value: str = ""
    target_backends: list[str] = field(default_factory=list)  # backend_ids

    def matches(self, signal_attrs: dict[str, str]) -> bool:
        if not self.condition_attr:
            return True  # unconditional — matches all
        return signal_attrs.get(self.condition_attr) == self.condition_value

    def has_target(self, backend_id: str) -> bool:
        return backend_id in self.target_backends


@dataclass
class RoutingDecision:
    """Result of routing evaluation for a telemetry signal."""
    signal_id: str
    matched_rules: list[str]
    target_backend_ids: list[str]
    dropped: bool = False
    reason: str = ""

    def routed_to_count(self) -> int:
        return len(self.target_backend_ids)


class TelemetryRouter:
    """Routes telemetry to multiple backends based on configurable rules."""

    def __init__(self) -> None:
        self._backends: dict[str, BackendEndpoint] = {}
        self._rules: list[RoutingRule] = []
        self._default_backends: list[str] = []

    def register_backend(self, backend: BackendEndpoint) -> None:
        self._backends[backend.backend_id] = backend

    def add_rule(self, rule: RoutingRule) -> None:
        self._rules.append(rule)

    def set_default_backends(self, backend_ids: list[str]) -> None:
        self._default_backends = backend_ids

    def route(self, signal_id: str, signal_type: str,
              signal_attrs: dict[str, str]) -> RoutingDecision:
        matched: list[str] = []
        targets: set[str] = set()
        for rule in self._rules:
            if rule.signal_type == signal_type and rule.matches(signal_attrs):
                matched.append(rule.rule_id)
                targets.update(rule.target_backends)
        if not targets:
            targets.update(self._default_backends)
        # Filter to healthy backends
        healthy_targets = [t for t in targets
                           if self._backends.get(t, BackendEndpoint("", BackendType.PROMETHEUS, "")).healthy]
        return RoutingDecision(
            signal_id=signal_id,
            matched_rules=matched,
            target_backend_ids=list(healthy_targets),
            dropped=len(healthy_targets) == 0,
            reason="no healthy backends" if not healthy_targets else "",
        )

    def healthy_backend_count(self) -> int:
        return sum(1 for b in self._backends.values() if b.healthy)

    def backend_count(self) -> int:
        return len(self._backends)


# ── Query API ─────────────────────────────────────────────────────────────────

@dataclass
class TimeSeriesPoint:
    timestamp: float
    value: float
    labels: dict[str, str] = field(default_factory=dict)


@dataclass
class QueryResult:
    """Result from an instant or range query."""
    query: str
    query_type: QueryType
    series: list[list[TimeSeriesPoint]] = field(default_factory=list)
    execution_time_ms: float = 0.0
    from_cache: bool = False

    def series_count(self) -> int:
        return len(self.series)

    def total_points(self) -> int:
        return sum(len(s) for s in self.series)

    def latest_value(self) -> float | None:
        flat = [p for s in self.series for p in s]
        if not flat:
            return None
        return max(flat, key=lambda p: p.timestamp).value


class MetricStore:
    """In-memory time series store simulating a Prometheus-compatible backend."""

    def __init__(self) -> None:
        self._series: dict[str, list[TimeSeriesPoint]] = {}
        self._query_count: int = 0

    def write(self, metric_name: str, value: float, labels: dict[str, str],
              timestamp: float | None = None) -> None:
        key = self._series_key(metric_name, labels)
        if key not in self._series:
            self._series[key] = []
        self._series[key].append(TimeSeriesPoint(
            timestamp=timestamp or time.time(),
            value=value,
            labels=labels,
        ))

    def query_instant(self, metric_name: str,
                      label_filter: dict[str, str] | None = None) -> QueryResult:
        start = time.time()
        self._query_count += 1
        result = QueryResult(query=metric_name, query_type=QueryType.INSTANT)
        for key, series in self._series.items():
            if metric_name not in key:
                continue
            if label_filter:
                if not series or not all(
                    series[-1].labels.get(k) == v for k, v in label_filter.items()
                ):
                    continue
            if series:
                result.series.append([series[-1]])
        result.execution_time_ms = (time.time() - start) * 1000
        return result

    def query_range(self, metric_name: str, start_ts: float,
                    end_ts: float) -> QueryResult:
        self._query_count += 1
        start = time.time()
        result = QueryResult(query=metric_name, query_type=QueryType.RANGE)
        for key, series in self._series.items():
            if metric_name not in key:
                continue
            window = [p for p in series if start_ts <= p.timestamp <= end_ts]
            if window:
                result.series.append(window)
        result.execution_time_ms = (time.time() - start) * 1000
        return result

    def series_count(self) -> int:
        return len(self._series)

    def total_samples(self) -> int:
        return sum(len(s) for s in self._series.values())

    def _series_key(self, metric_name: str, labels: dict[str, str]) -> str:
        return metric_name + str(sorted(labels.items()))


# ── Alert rules ───────────────────────────────────────────────────────────────

@dataclass
class AlertRule:
    """Prometheus-style alert rule with for-duration and annotations."""
    rule_id: str
    name: str
    expr: str                       # human-readable expression
    threshold: float
    comparison: str = "gt"          # gt | lt | gte | lte | eq
    for_duration_s: float = 60.0    # must be firing for this long before alerting
    severity: str = "warning"
    annotations: dict[str, str] = field(default_factory=dict)
    state: AlertRuleState = AlertRuleState.INACTIVE
    _pending_since: float | None = None
    _firing_since: float | None = None

    def _compare(self, value: float) -> bool:
        ops = {"gt": value > self.threshold, "lt": value < self.threshold,
               "gte": value >= self.threshold, "lte": value <= self.threshold,
               "eq": value == self.threshold}
        return ops.get(self.comparison, False)

    def evaluate(self, value: float) -> AlertRuleState:
        now = time.time()
        condition_met = self._compare(value)
        if condition_met:
            if self.state == AlertRuleState.INACTIVE:
                self.state = AlertRuleState.PENDING
                self._pending_since = now
            elif self.state == AlertRuleState.PENDING:
                if self._pending_since and (now - self._pending_since) >= self.for_duration_s:
                    self.state = AlertRuleState.FIRING
                    self._firing_since = now
        else:
            if self.state in (AlertRuleState.FIRING, AlertRuleState.PENDING):
                self.state = AlertRuleState.RESOLVED
                self._pending_since = None
            elif self.state == AlertRuleState.RESOLVED:
                self.state = AlertRuleState.INACTIVE
        return self.state

    def is_firing(self) -> bool:
        return self.state == AlertRuleState.FIRING

    def firing_duration_s(self) -> float | None:
        if self._firing_since is None:
            return None
        return time.time() - self._firing_since

    def pending_duration_s(self) -> float | None:
        if self._pending_since is None:
            return None
        return time.time() - self._pending_since


# ── Retention management ──────────────────────────────────────────────────────

@dataclass
class RetentionPolicy:
    """Defines how long data lives in each tier."""
    metric_name_pattern: str = "*"
    hot_days: int = 7
    warm_days: int = 30
    cold_days: int = 90
    archive_days: int = 365
    compress_after_days: int = 7

    def tier_for_age(self, age_days: float) -> RetentionTier:
        if age_days <= self.hot_days:
            return RetentionTier.HOT
        if age_days <= self.warm_days:
            return RetentionTier.WARM
        if age_days <= self.cold_days:
            return RetentionTier.COLD
        return RetentionTier.ARCHIVE

    def should_compress(self, age_days: float) -> bool:
        return age_days >= self.compress_after_days

    def should_expire(self, age_days: float) -> bool:
        return age_days > self.archive_days


# ── Dashboard ─────────────────────────────────────────────────────────────────

@dataclass
class Panel:
    """A single dashboard panel (graph, stat, table)."""
    panel_id: str
    title: str
    query: str
    panel_type: str = "graph"   # graph | stat | table | heatmap
    thresholds: list[float] = field(default_factory=list)

    def has_thresholds(self) -> bool:
        return len(self.thresholds) > 0


@dataclass
class Dashboard:
    """A Grafana-style dashboard with panels."""
    dashboard_id: str
    title: str
    owner: str = ""
    status: DashboardStatus = DashboardStatus.DRAFT
    panels: list[Panel] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    _uid: str = ""

    def __post_init__(self) -> None:
        self._uid = hashlib.md5(
            self.dashboard_id.encode()).hexdigest()[:8]

    def add_panel(self, panel: Panel) -> None:
        self.panels.append(panel)

    def publish(self) -> None:
        if self.status == DashboardStatus.DEPRECATED:
            raise ValueError("Cannot publish a deprecated dashboard")
        self.status = DashboardStatus.PUBLISHED

    def deprecate(self) -> None:
        self.status = DashboardStatus.DEPRECATED

    def panel_count(self) -> int:
        return len(self.panels)

    def is_published(self) -> bool:
        return self.status == DashboardStatus.PUBLISHED

    def uid(self) -> str:
        return self._uid


# ── ObservabilityBackend (orchestrator) ──────────────────────────────────────

class ObservabilityBackend:
    """
    Central observability platform: routing, querying, alerting, dashboards,
    and retention management across multiple backends.
    """

    def __init__(self) -> None:
        self.router = TelemetryRouter()
        self.metric_store = MetricStore()
        self.alert_rules: dict[str, AlertRule] = {}
        self.dashboards: dict[str, Dashboard] = {}
        self.retention_policies: list[RetentionPolicy] = []

    def register_backend(self, backend: BackendEndpoint) -> None:
        self.router.register_backend(backend)

    def add_routing_rule(self, rule: RoutingRule) -> None:
        self.router.add_rule(rule)

    def register_alert(self, rule: AlertRule) -> None:
        self.alert_rules[rule.rule_id] = rule

    def register_dashboard(self, dashboard: Dashboard) -> None:
        self.dashboards[dashboard.dashboard_id] = dashboard

    def add_retention_policy(self, policy: RetentionPolicy) -> None:
        self.retention_policies.append(policy)

    def write_metric(self, name: str, value: float, labels: dict[str, str]) -> None:
        self.metric_store.write(name, value, labels)

    def query(self, metric_name: str,
              label_filter: dict[str, str] | None = None) -> QueryResult:
        return self.metric_store.query_instant(metric_name, label_filter)

    def evaluate_alert(self, rule_id: str, value: float) -> AlertRuleState:
        rule = self.alert_rules.get(rule_id)
        if rule is None:
            raise KeyError(f"Alert rule '{rule_id}' not found")
        return rule.evaluate(value)

    def firing_alerts(self) -> list[AlertRule]:
        return [r for r in self.alert_rules.values() if r.is_firing()]

    def published_dashboards(self) -> list[Dashboard]:
        return [d for d in self.dashboards.values() if d.is_published()]

    def platform_summary(self) -> dict:
        return {
            "backends": self.router.backend_count(),
            "healthy_backends": self.router.healthy_backend_count(),
            "total_series": self.metric_store.series_count(),
            "total_samples": self.metric_store.total_samples(),
            "alert_rules": len(self.alert_rules),
            "firing_alerts": len(self.firing_alerts()),
            "dashboards": len(self.dashboards),
            "published_dashboards": len(self.published_dashboards()),
        }
