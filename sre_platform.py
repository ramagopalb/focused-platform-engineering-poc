"""
SRE platform: SLI/SLO error budget engine with burn-rate alerting,
incident lifecycle management, and toil metric tracking.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any
import time
import math


# ── Enums ────────────────────────────────────────────────────────────────────

class SLOStatus(Enum):
    HEALTHY = "healthy"
    AT_RISK = "at_risk"
    BURNING = "burning"
    BREACHED = "breached"


class IncidentSeverity(Enum):
    P1 = "p1"   # Critical — full service outage
    P2 = "p2"   # High — major feature impacted
    P3 = "p3"   # Medium — partial degradation
    P4 = "p4"   # Low — minor/cosmetic


class IncidentStatus(Enum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    MITIGATED = "mitigated"
    RESOLVED = "resolved"
    POST_MORTEM = "post_mortem"


class AlertState(Enum):
    OK = "ok"
    FIRING = "firing"
    PENDING = "pending"


class ToilCategory(Enum):
    MANUAL_DEPLOYMENT = "manual_deployment"
    MANUAL_REMEDIATION = "manual_remediation"
    TICKET_TRIAGE = "ticket_triage"
    REPEATED_ALERT = "repeated_alert"
    CAPACITY_ADJUSTMENT = "capacity_adjustment"


# ── SLI / SLO ────────────────────────────────────────────────────────────────

@dataclass
class SLI:
    """Service Level Indicator — a specific metric measuring service behaviour."""
    name: str
    description: str
    unit: str = "ratio"   # ratio | ms | count
    _values: list[float] = field(default_factory=list)
    _timestamps: list[float] = field(default_factory=list)

    def record(self, value: float) -> None:
        self._values.append(value)
        self._timestamps.append(time.time())

    def current(self) -> float | None:
        return self._values[-1] if self._values else None

    def average(self, window: int | None = None) -> float | None:
        vals = self._values[-window:] if window else self._values
        return sum(vals) / len(vals) if vals else None

    def percentile(self, p: float) -> float | None:
        if not self._values:
            return None
        sorted_v = sorted(self._values)
        idx = max(0, int(math.ceil(p * len(sorted_v))) - 1)
        return sorted_v[idx]

    def observation_count(self) -> int:
        return len(self._values)


@dataclass
class SLO:
    """
    Service Level Objective wrapping an SLI with a target and error budget tracking.
    """
    name: str
    service: str
    sli: SLI
    target_pct: float = 99.9
    window_days: int = 30
    _total_requests: int = 0
    _error_requests: int = 0
    _budget_consumed_min: float = 0.0

    def record_request(self, success: bool) -> None:
        self._total_requests += 1
        if not success:
            self._error_requests += 1

    def availability_pct(self) -> float:
        if self._total_requests == 0:
            return 100.0
        return (1 - self._error_requests / self._total_requests) * 100.0

    def error_budget_minutes(self) -> float:
        """Total allowed downtime minutes in the rolling window."""
        window_min = self.window_days * 24 * 60
        return window_min * (1 - self.target_pct / 100.0)

    def budget_consumed_pct(self) -> float:
        budget = self.error_budget_minutes()
        if budget <= 0:
            return 100.0
        return min(100.0, (self._budget_consumed_min / budget) * 100.0)

    def remaining_budget_pct(self) -> float:
        return max(0.0, 100.0 - self.budget_consumed_pct())

    def burn_rate(self) -> float:
        """
        How fast the error budget is being consumed relative to the target rate.
        burn_rate = 1.0 → consuming budget exactly on pace.
        burn_rate > 1.0 → consuming faster than allowed.
        """
        if self._total_requests == 0:
            return 0.0
        actual_error_rate = self._error_requests / self._total_requests
        allowed_error_rate = 1 - self.target_pct / 100.0
        if allowed_error_rate <= 0:
            return float("inf") if actual_error_rate > 0 else 0.0
        return actual_error_rate / allowed_error_rate

    def status(self) -> SLOStatus:
        br = self.burn_rate()
        remaining = self.remaining_budget_pct()
        if remaining <= 0 or self.availability_pct() < self.target_pct:
            return SLOStatus.BREACHED
        if br >= 14.4:          # consumes 1h budget in 5min (fast burn)
            return SLOStatus.BURNING
        if br >= 1.0 or remaining < 10.0:
            return SLOStatus.AT_RISK
        return SLOStatus.HEALTHY

    def consume_budget(self, minutes: float) -> None:
        self._budget_consumed_min += minutes

    def reset_budget(self) -> None:
        self._total_requests = 0
        self._error_requests = 0
        self._budget_consumed_min = 0.0


# ── Burn-rate alerting ────────────────────────────────────────────────────────

@dataclass
class BurnRateAlert:
    """
    Multi-window burn-rate alert: fires when burn rate exceeds threshold
    in both a long window AND a short window (reduces false positives).
    """
    name: str
    slo: SLO
    long_window_hours: float = 1.0
    short_window_hours: float = 5 / 60.0   # 5 minutes
    burn_rate_threshold: float = 14.4      # consume 1h budget in 5 min
    severity: str = "page"   # page | ticket
    state: AlertState = AlertState.OK
    _firing_since: float | None = None
    _long_window_rate: float = 0.0
    _short_window_rate: float = 0.0

    def update_rates(self, long_rate: float, short_rate: float) -> None:
        self._long_window_rate = long_rate
        self._short_window_rate = short_rate

    def evaluate(self) -> AlertState:
        fires = (
            self._long_window_rate >= self.burn_rate_threshold
            and self._short_window_rate >= self.burn_rate_threshold
        )
        if fires:
            if self.state != AlertState.FIRING:
                self._firing_since = time.time()
            self.state = AlertState.FIRING
        else:
            if self.state == AlertState.FIRING:
                self.state = AlertState.OK
                self._firing_since = None
            elif self.state == AlertState.OK:
                pass
        return self.state

    def is_firing(self) -> bool:
        return self.state == AlertState.FIRING

    def firing_duration_s(self) -> float | None:
        if self._firing_since is None:
            return None
        return time.time() - self._firing_since

    def alert_message(self) -> str:
        return (
            f"[{self.severity.upper()}] {self.name}: "
            f"SLO '{self.slo.name}' burn rate {self._long_window_rate:.1f}x "
            f"(threshold {self.burn_rate_threshold}x) — "
            f"{self.slo.remaining_budget_pct():.1f}% error budget remaining"
        )


# ── Incident management ───────────────────────────────────────────────────────

@dataclass
class Incident:
    """Lifecycle-tracked incident from detection to post-mortem."""
    incident_id: str
    title: str
    service: str
    severity: IncidentSeverity
    status: IncidentStatus = IncidentStatus.OPEN
    description: str = ""
    on_call_responder: str = ""
    _opened_at: float = field(default_factory=time.time)
    _acknowledged_at: float | None = None
    _mitigated_at: float | None = None
    _resolved_at: float | None = None
    _timeline: list[dict] = field(default_factory=list)
    _action_items: list[str] = field(default_factory=list)

    def acknowledge(self, responder: str) -> None:
        if self.status != IncidentStatus.OPEN:
            raise ValueError(f"Cannot acknowledge incident in state {self.status}")
        self.on_call_responder = responder
        self.status = IncidentStatus.ACKNOWLEDGED
        self._acknowledged_at = time.time()
        self._timeline.append({"event": "acknowledged", "by": responder,
                                "ts": self._acknowledged_at})

    def mitigate(self, note: str = "") -> None:
        if self.status not in (IncidentStatus.OPEN, IncidentStatus.ACKNOWLEDGED):
            raise ValueError(f"Cannot mitigate incident in state {self.status}")
        self.status = IncidentStatus.MITIGATED
        self._mitigated_at = time.time()
        self._timeline.append({"event": "mitigated", "note": note,
                                "ts": self._mitigated_at})

    def resolve(self, note: str = "") -> None:
        if self.status not in (IncidentStatus.MITIGATED, IncidentStatus.ACKNOWLEDGED,
                                IncidentStatus.OPEN):
            raise ValueError(f"Cannot resolve incident in state {self.status}")
        self.status = IncidentStatus.RESOLVED
        self._resolved_at = time.time()
        self._timeline.append({"event": "resolved", "note": note,
                                "ts": self._resolved_at})

    def open_post_mortem(self) -> None:
        if self.status != IncidentStatus.RESOLVED:
            raise ValueError("Post-mortem requires resolved incident")
        self.status = IncidentStatus.POST_MORTEM
        self._timeline.append({"event": "post_mortem_opened", "ts": time.time()})

    def add_action_item(self, item: str) -> None:
        self._action_items.append(item)

    def add_timeline_note(self, note: str) -> None:
        self._timeline.append({"event": "note", "text": note, "ts": time.time()})

    def ttd_seconds(self) -> float | None:
        """Time to detect (opened_at is detection time by convention)."""
        return 0.0  # detection = open time

    def tta_seconds(self) -> float | None:
        """Time to acknowledge."""
        if self._acknowledged_at is None:
            return None
        return self._acknowledged_at - self._opened_at

    def ttm_seconds(self) -> float | None:
        """Time to mitigate."""
        if self._mitigated_at is None:
            return None
        return self._mitigated_at - self._opened_at

    def ttr_seconds(self) -> float | None:
        """Time to resolve (MTTR contribution)."""
        if self._resolved_at is None:
            return None
        return self._resolved_at - self._opened_at

    def is_active(self) -> bool:
        return self.status in (IncidentStatus.OPEN, IncidentStatus.ACKNOWLEDGED,
                                IncidentStatus.MITIGATED)

    def timeline_length(self) -> int:
        return len(self._timeline)

    def action_item_count(self) -> int:
        return len(self._action_items)


# ── Toil tracking ─────────────────────────────────────────────────────────────

@dataclass
class ToilRecord:
    """A single toil event with effort measurement."""
    toil_id: str
    category: ToilCategory
    description: str
    effort_minutes: float
    service: str = ""
    automatable: bool = True
    timestamp: float = field(default_factory=time.time)

    def is_high_effort(self, threshold_min: float = 30.0) -> bool:
        return self.effort_minutes >= threshold_min


@dataclass
class ToilTracker:
    """Tracks toil across services, measures toil ratio, identifies reduction targets."""
    team_capacity_hours_per_week: float = 40.0
    _records: list[ToilRecord] = field(default_factory=list)

    def record_toil(self, record: ToilRecord) -> None:
        self._records.append(record)

    def total_toil_hours(self, service: str | None = None) -> float:
        records = self._records
        if service:
            records = [r for r in records if r.service == service]
        return sum(r.effort_minutes for r in records) / 60.0

    def toil_ratio_pct(self) -> float:
        """SRE guideline: toil should be < 50% of team capacity."""
        weekly_toil_h = self.total_toil_hours()
        return min(100.0, (weekly_toil_h / self.team_capacity_hours_per_week) * 100.0)

    def is_toil_budget_exceeded(self) -> bool:
        return self.toil_ratio_pct() > 50.0

    def automatable_hours(self) -> float:
        return sum(r.effort_minutes for r in self._records
                   if r.automatable) / 60.0

    def top_categories(self, n: int = 3) -> list[tuple[ToilCategory, float]]:
        totals: dict[ToilCategory, float] = {}
        for r in self._records:
            totals[r.category] = totals.get(r.category, 0.0) + r.effort_minutes
        return sorted(totals.items(), key=lambda x: x[1], reverse=True)[:n]

    def record_count(self) -> int:
        return len(self._records)


# ── SRE Platform (orchestrator) ───────────────────────────────────────────────

class SREPlatform:
    """
    Coordinates SLOs, burn-rate alerts, incident management, and toil tracking
    for a service mesh.
    """

    def __init__(self) -> None:
        self.slos: dict[str, SLO] = {}
        self.burn_rate_alerts: dict[str, BurnRateAlert] = {}
        self.incidents: dict[str, Incident] = {}
        self.toil_tracker = ToilTracker()

    def register_slo(self, slo: SLO) -> None:
        self.slos[slo.name] = slo

    def register_burn_rate_alert(self, alert: BurnRateAlert) -> None:
        self.burn_rate_alerts[alert.name] = alert

    def open_incident(self, incident: Incident) -> None:
        self.incidents[incident.incident_id] = incident

    def active_incidents(self) -> list[Incident]:
        return [i for i in self.incidents.values() if i.is_active()]

    def firing_alerts(self) -> list[BurnRateAlert]:
        return [a for a in self.burn_rate_alerts.values() if a.is_firing()]

    def platform_health(self) -> dict:
        breached = [s.name for s in self.slos.values()
                    if s.status() == SLOStatus.BREACHED]
        burning = [s.name for s in self.slos.values()
                   if s.status() in (SLOStatus.BURNING, SLOStatus.AT_RISK)]
        return {
            "healthy": len(breached) == 0 and len(self.active_incidents()) == 0,
            "slo_breached": breached,
            "slo_at_risk": burning,
            "active_incidents": len(self.active_incidents()),
            "firing_alerts": len(self.firing_alerts()),
            "toil_ratio_pct": round(self.toil_tracker.toil_ratio_pct(), 1),
            "toil_budget_exceeded": self.toil_tracker.is_toil_budget_exceeded(),
        }

    def mttr_seconds(self) -> float | None:
        """Mean time to resolve for all resolved incidents."""
        resolved = [i.ttr_seconds() for i in self.incidents.values()
                    if i.ttr_seconds() is not None]
        if not resolved:
            return None
        return sum(resolved) / len(resolved)

    def slo_dashboard(self) -> list[dict]:
        return [
            {
                "name": slo.name,
                "service": slo.service,
                "availability_pct": round(slo.availability_pct(), 4),
                "target_pct": slo.target_pct,
                "burn_rate": round(slo.burn_rate(), 2),
                "remaining_budget_pct": round(slo.remaining_budget_pct(), 1),
                "status": slo.status().value,
            }
            for slo in self.slos.values()
        ]
