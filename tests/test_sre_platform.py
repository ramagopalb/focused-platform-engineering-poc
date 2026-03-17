"""Tests for sre_platform.py — SLI/SLO, burn-rate alerting, incidents, toil."""
import pytest
import time
from sre_platform import (
    SLI, SLO, SLOStatus, BurnRateAlert, AlertState,
    Incident, IncidentSeverity, IncidentStatus,
    ToilRecord, ToilTracker, ToilCategory,
    SREPlatform,
)


# ── SLI ───────────────────────────────────────────────────────────────────────

class TestSLI:
    def _sli(self):
        return SLI("availability", "Service availability ratio", unit="ratio")

    def test_current_none_when_empty(self):
        assert self._sli().current() is None

    def test_current_returns_last_value(self):
        s = self._sli()
        s.record(0.995)
        s.record(0.999)
        assert s.current() == pytest.approx(0.999)

    def test_average_single_value(self):
        s = self._sli()
        s.record(0.99)
        assert s.average() == pytest.approx(0.99)

    def test_average_multiple_values(self):
        s = self._sli()
        for v in [0.99, 0.995, 1.0]:
            s.record(v)
        assert s.average() == pytest.approx(0.995)

    def test_average_window(self):
        s = self._sli()
        for v in [0.9, 0.99, 0.999]:
            s.record(v)
        # last 2 values
        assert s.average(2) == pytest.approx((0.99 + 0.999) / 2)

    def test_percentile_p50(self):
        s = self._sli()
        for v in range(1, 101):
            s.record(float(v))
        p50 = s.percentile(0.50)
        assert 49 <= p50 <= 51

    def test_observation_count(self):
        s = self._sli()
        for _ in range(5):
            s.record(1.0)
        assert s.observation_count() == 5


# ── SLO ───────────────────────────────────────────────────────────────────────

class TestSLO:
    def _slo(self, target=99.9, total=0, errors=0, window_days=30):
        sli = SLI("avail", "availability")
        slo = SLO("uptime", "api-svc", sli, target_pct=target,
                  window_days=window_days)
        slo._total_requests = total
        slo._error_requests = errors
        return slo

    def test_availability_100_no_requests(self):
        assert self._slo().availability_pct() == 100.0

    def test_availability_99_percent(self):
        slo = self._slo(total=1000, errors=10)
        assert slo.availability_pct() == pytest.approx(99.0)

    def test_error_budget_positive(self):
        slo = self._slo(target=99.9)
        assert slo.error_budget_minutes() > 0

    def test_error_budget_30_day_window(self):
        slo = self._slo(target=99.9, window_days=30)
        expected = 30 * 24 * 60 * 0.001
        assert slo.error_budget_minutes() == pytest.approx(expected)

    def test_remaining_budget_100_no_errors(self):
        assert self._slo().remaining_budget_pct() == 100.0

    def test_remaining_budget_decreases_after_consume(self):
        slo = self._slo()
        slo.consume_budget(10.0)
        assert slo.remaining_budget_pct() < 100.0

    def test_burn_rate_zero_no_requests(self):
        assert self._slo().burn_rate() == 0.0

    def test_burn_rate_high_many_errors(self):
        slo = self._slo(target=99.9, total=100, errors=50)
        assert slo.burn_rate() > 10.0

    def test_healthy_status_no_errors(self):
        assert self._slo(total=1000, errors=0).status() == SLOStatus.HEALTHY

    def test_breached_or_burning_many_errors(self):
        slo = self._slo(target=99.9, total=1000, errors=200)
        assert slo.status() in (SLOStatus.BREACHED, SLOStatus.BURNING)

    def test_record_request_updates_totals(self):
        slo = self._slo()
        slo.record_request(success=True)
        slo.record_request(success=False)
        assert slo._total_requests == 2
        assert slo._error_requests == 1

    def test_reset_budget_clears_state(self):
        slo = self._slo(total=100, errors=10)
        slo.reset_budget()
        assert slo._total_requests == 0
        assert slo._error_requests == 0

    def test_at_risk_when_low_budget(self):
        slo = self._slo(target=99.9)
        slo.consume_budget(slo.error_budget_minutes() * 0.95)  # 95% consumed
        assert slo.status() in (SLOStatus.AT_RISK, SLOStatus.BREACHED, SLOStatus.BURNING)


# ── BurnRateAlert ─────────────────────────────────────────────────────────────

class TestBurnRateAlert:
    def _alert(self, threshold=14.4):
        sli = SLI("avail", "availability")
        slo = SLO("uptime", "svc", sli, target_pct=99.9)
        return BurnRateAlert("fast-burn", slo, burn_rate_threshold=threshold)

    def test_fires_when_both_windows_exceed_threshold(self):
        a = self._alert(threshold=5.0)
        a.update_rates(long_rate=6.0, short_rate=7.0)
        state = a.evaluate()
        assert state == AlertState.FIRING
        assert a.is_firing()

    def test_does_not_fire_when_only_long_exceeds(self):
        a = self._alert(threshold=5.0)
        a.update_rates(long_rate=6.0, short_rate=1.0)
        state = a.evaluate()
        assert state != AlertState.FIRING

    def test_resolves_when_rates_drop(self):
        a = self._alert(threshold=5.0)
        a.update_rates(long_rate=6.0, short_rate=6.0)
        a.evaluate()
        a.update_rates(long_rate=1.0, short_rate=1.0)
        state = a.evaluate()
        assert state == AlertState.OK

    def test_firing_since_set_on_fire(self):
        a = self._alert(threshold=5.0)
        a.update_rates(long_rate=10.0, short_rate=10.0)
        a.evaluate()
        assert a._firing_since is not None

    def test_firing_duration_nonzero(self):
        a = self._alert(threshold=5.0)
        a.update_rates(long_rate=10.0, short_rate=10.0)
        a.evaluate()
        assert a.firing_duration_s() is not None
        assert a.firing_duration_s() >= 0

    def test_alert_message_contains_name(self):
        a = self._alert(threshold=5.0)
        a.update_rates(long_rate=10.0, short_rate=10.0)
        a.evaluate()
        msg = a.alert_message()
        assert "fast-burn" in msg
        assert "uptime" in msg


# ── Incident ──────────────────────────────────────────────────────────────────

class TestIncident:
    def _incident(self):
        return Incident("inc-001", "Database latency spike", "db-svc",
                        IncidentSeverity.P2)

    def test_initial_status_open(self):
        assert self._incident().status == IncidentStatus.OPEN

    def test_acknowledge_transitions_state(self):
        i = self._incident()
        i.acknowledge("on-call-engineer")
        assert i.status == IncidentStatus.ACKNOWLEDGED
        assert i.on_call_responder == "on-call-engineer"

    def test_acknowledge_sets_tta(self):
        i = self._incident()
        i.acknowledge("responder")
        assert i.tta_seconds() is not None
        assert i.tta_seconds() >= 0

    def test_cannot_acknowledge_already_acknowledged(self):
        i = self._incident()
        i.acknowledge("a")
        with pytest.raises(ValueError):
            i.acknowledge("b")

    def test_mitigate_after_acknowledge(self):
        i = self._incident()
        i.acknowledge("responder")
        i.mitigate("rolled back deployment")
        assert i.status == IncidentStatus.MITIGATED

    def test_resolve_after_mitigate(self):
        i = self._incident()
        i.acknowledge("r")
        i.mitigate()
        i.resolve("fixed root cause")
        assert i.status == IncidentStatus.RESOLVED

    def test_ttr_set_on_resolve(self):
        i = self._incident()
        i.acknowledge("r")
        i.mitigate()
        i.resolve()
        assert i.ttr_seconds() is not None
        assert i.ttr_seconds() >= 0

    def test_post_mortem_requires_resolved(self):
        i = self._incident()
        with pytest.raises(ValueError):
            i.open_post_mortem()

    def test_post_mortem_after_resolve(self):
        i = self._incident()
        i.acknowledge("r")
        i.mitigate()
        i.resolve()
        i.open_post_mortem()
        assert i.status == IncidentStatus.POST_MORTEM

    def test_add_timeline_note(self):
        i = self._incident()
        i.add_timeline_note("Rollback initiated")
        assert i.timeline_length() == 1

    def test_add_action_item(self):
        i = self._incident()
        i.add_action_item("Add circuit breaker")
        assert i.action_item_count() == 1

    def test_is_active_open(self):
        assert self._incident().is_active()

    def test_is_not_active_after_resolve(self):
        i = self._incident()
        i.acknowledge("r")
        i.mitigate()
        i.resolve()
        assert not i.is_active()

    def test_resolve_directly_from_open(self):
        i = self._incident()
        i.resolve("false alarm")
        assert i.status == IncidentStatus.RESOLVED


# ── ToilRecord & ToilTracker ──────────────────────────────────────────────────

class TestToilRecord:
    def test_is_high_effort_above_threshold(self):
        r = ToilRecord("t1", ToilCategory.MANUAL_DEPLOYMENT, "Deploy manually",
                       effort_minutes=60.0)
        assert r.is_high_effort(30.0)

    def test_is_not_high_effort_below_threshold(self):
        r = ToilRecord("t1", ToilCategory.TICKET_TRIAGE, "Triage tickets",
                       effort_minutes=10.0)
        assert not r.is_high_effort(30.0)


class TestToilTracker:
    def _tracker(self):
        t = ToilTracker(team_capacity_hours_per_week=40.0)
        t.record_toil(ToilRecord("t1", ToilCategory.MANUAL_DEPLOYMENT, "desc",
                                  effort_minutes=60.0, service="api", automatable=True))
        t.record_toil(ToilRecord("t2", ToilCategory.REPEATED_ALERT, "desc",
                                  effort_minutes=30.0, service="db", automatable=False))
        return t

    def test_total_toil_hours(self):
        t = self._tracker()
        assert t.total_toil_hours() == pytest.approx(1.5)

    def test_toil_hours_filtered_by_service(self):
        t = self._tracker()
        assert t.total_toil_hours("api") == pytest.approx(1.0)

    def test_toil_ratio_not_exceeded(self):
        t = ToilTracker(team_capacity_hours_per_week=40.0)
        t.record_toil(ToilRecord("t1", ToilCategory.MANUAL_DEPLOYMENT, "x",
                                  effort_minutes=60.0))
        assert not t.is_toil_budget_exceeded()

    def test_toil_ratio_exceeded(self):
        t = ToilTracker(team_capacity_hours_per_week=2.0)
        t.record_toil(ToilRecord("t1", ToilCategory.MANUAL_DEPLOYMENT, "x",
                                  effort_minutes=120.0))
        assert t.is_toil_budget_exceeded()

    def test_automatable_hours(self):
        t = self._tracker()
        assert t.automatable_hours() == pytest.approx(1.0)

    def test_top_categories(self):
        t = self._tracker()
        top = t.top_categories(2)
        assert len(top) == 2
        assert top[0][0] == ToilCategory.MANUAL_DEPLOYMENT

    def test_record_count(self):
        t = self._tracker()
        assert t.record_count() == 2


# ── SREPlatform ───────────────────────────────────────────────────────────────

class TestSREPlatform:
    def _platform(self):
        return SREPlatform()

    def _slo(self, name="uptime", target=99.9):
        sli = SLI("avail", "availability")
        return SLO(name, "svc", sli, target_pct=target)

    def test_register_slo(self):
        p = self._platform()
        p.register_slo(self._slo())
        assert "uptime" in p.slos

    def test_platform_health_healthy_initially(self):
        p = self._platform()
        p.register_slo(self._slo())
        health = p.platform_health()
        assert health["healthy"]

    def test_platform_health_detects_breach(self):
        p = self._platform()
        slo = self._slo(target=99.9)
        slo._total_requests = 100
        slo._error_requests = 50
        p.register_slo(slo)
        health = p.platform_health()
        assert not health["healthy"]

    def test_open_incident_tracked(self):
        p = self._platform()
        inc = Incident("i1", "Latency spike", "api", IncidentSeverity.P2)
        p.open_incident(inc)
        assert len(p.active_incidents()) == 1

    def test_active_incidents_excludes_resolved(self):
        p = self._platform()
        inc = Incident("i1", "Outage", "api", IncidentSeverity.P1)
        p.open_incident(inc)
        inc.acknowledge("r")
        inc.mitigate()
        inc.resolve()
        assert len(p.active_incidents()) == 0

    def test_mttr_returns_none_no_resolved(self):
        p = self._platform()
        assert p.mttr_seconds() is None

    def test_mttr_calculated_for_resolved(self):
        p = self._platform()
        inc = Incident("i1", "Outage", "api", IncidentSeverity.P1)
        p.open_incident(inc)
        inc.acknowledge("r")
        inc.mitigate()
        inc.resolve()
        assert p.mttr_seconds() is not None
        assert p.mttr_seconds() >= 0

    def test_slo_dashboard_includes_all(self):
        p = self._platform()
        p.register_slo(self._slo("uptime"))
        p.register_slo(self._slo("latency"))
        dashboard = p.slo_dashboard()
        assert len(dashboard) == 2

    def test_slo_dashboard_has_required_fields(self):
        p = self._platform()
        p.register_slo(self._slo())
        row = p.slo_dashboard()[0]
        assert "status" in row
        assert "burn_rate" in row
        assert "remaining_budget_pct" in row

    def test_firing_alerts_list(self):
        p = self._platform()
        slo = self._slo()
        p.register_slo(slo)
        alert = BurnRateAlert("fb", slo, burn_rate_threshold=5.0)
        alert.update_rates(6.0, 6.0)
        alert.evaluate()
        p.register_burn_rate_alert(alert)
        assert len(p.firing_alerts()) == 1

    def test_toil_tracker_accessible(self):
        p = self._platform()
        p.toil_tracker.record_toil(
            ToilRecord("t1", ToilCategory.TICKET_TRIAGE, "x", effort_minutes=20.0))
        assert p.toil_tracker.record_count() == 1
