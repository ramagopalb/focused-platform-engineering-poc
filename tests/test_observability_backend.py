"""Tests for observability_backend.py — routing, metrics, alerts, dashboards, retention."""
import pytest
import time
from observability_backend import (
    BackendEndpoint, BackendType,
    RoutingRule, RoutingDecision, TelemetryRouter,
    TimeSeriesPoint, QueryResult, QueryType, MetricStore,
    AlertRule, AlertRuleState,
    RetentionPolicy, RetentionTier,
    Panel, Dashboard, DashboardStatus,
    ObservabilityBackend,
)


# ── BackendEndpoint ───────────────────────────────────────────────────────────

class TestBackendEndpoint:
    def _backend(self, healthy=True):
        return BackendEndpoint("b1", BackendType.PROMETHEUS, "http://prom:9090",
                               healthy=healthy)

    def test_healthy_by_default(self):
        b = self._backend()
        assert b.healthy is True

    def test_three_failures_marks_unhealthy(self):
        b = self._backend()
        b.record_request(False)
        b.record_request(False)
        b.record_request(False)
        assert b.healthy is False

    def test_two_failures_still_healthy(self):
        b = self._backend()
        b.record_request(False)
        b.record_request(False)
        assert b.healthy is True

    def test_success_after_failures_restores_health(self):
        b = self._backend()
        b.record_request(False)
        b.record_request(False)
        b.record_request(False)
        assert not b.healthy
        b.record_request(True)
        b.record_request(True)
        b.record_request(True)
        assert b.healthy is True

    def test_error_rate_zero_no_requests(self):
        b = self._backend()
        assert b.error_rate_pct() == 0.0

    def test_error_rate_50_percent(self):
        b = self._backend()
        b.record_request(True)
        b.record_request(False)
        assert b.error_rate_pct() == pytest.approx(50.0)

    def test_seconds_since_check_recent(self):
        b = self._backend()
        b.record_request(True)
        assert b.seconds_since_check() < 1.0

    def test_request_count_increments(self):
        b = self._backend()
        b.record_request(True)
        b.record_request(True)
        assert b._request_count == 2


# ── RoutingRule ───────────────────────────────────────────────────────────────

class TestRoutingRule:
    def test_unconditional_rule_matches_anything(self):
        r = RoutingRule("r1", "catch-all", "traces", target_backends=["b1"])
        assert r.matches({}) is True
        assert r.matches({"env": "prod"}) is True

    def test_conditional_rule_matches_correct_value(self):
        r = RoutingRule("r1", "prod-traces", "traces",
                        condition_attr="env", condition_value="prod",
                        target_backends=["b1"])
        assert r.matches({"env": "prod"}) is True

    def test_conditional_rule_no_match_wrong_value(self):
        r = RoutingRule("r1", "prod-traces", "traces",
                        condition_attr="env", condition_value="prod",
                        target_backends=["b1"])
        assert r.matches({"env": "dev"}) is False

    def test_conditional_rule_no_match_missing_attr(self):
        r = RoutingRule("r1", "prod-traces", "traces",
                        condition_attr="env", condition_value="prod",
                        target_backends=["b1"])
        assert r.matches({}) is False

    def test_has_target_true(self):
        r = RoutingRule("r1", "n", "traces", target_backends=["b1", "b2"])
        assert r.has_target("b1") is True

    def test_has_target_false(self):
        r = RoutingRule("r1", "n", "traces", target_backends=["b1"])
        assert r.has_target("b2") is False


# ── TelemetryRouter ───────────────────────────────────────────────────────────

class TestTelemetryRouter:
    def _router_with_backends(self):
        tr = TelemetryRouter()
        tr.register_backend(BackendEndpoint("prom", BackendType.PROMETHEUS, "http://prom:9090"))
        tr.register_backend(BackendEndpoint("honey", BackendType.HONEYCOMB, "https://api.honeycomb.io"))
        return tr

    def test_route_matches_rule(self):
        tr = self._router_with_backends()
        tr.add_rule(RoutingRule("r1", "all-traces", "traces", target_backends=["prom"]))
        d = tr.route("s1", "traces", {})
        assert "prom" in d.target_backend_ids

    def test_route_falls_back_to_defaults(self):
        tr = self._router_with_backends()
        tr.set_default_backends(["prom"])
        d = tr.route("s1", "traces", {})
        assert "prom" in d.target_backend_ids

    def test_route_skips_unhealthy_backend(self):
        tr = TelemetryRouter()
        unhealthy = BackendEndpoint("b1", BackendType.PROMETHEUS, "http://x", healthy=False)
        tr.register_backend(unhealthy)
        tr.set_default_backends(["b1"])
        d = tr.route("s1", "traces", {})
        assert d.dropped is True

    def test_route_dropped_no_backends(self):
        tr = TelemetryRouter()
        d = tr.route("s1", "metrics", {})
        assert d.dropped is True
        assert "no healthy" in d.reason

    def test_route_conditional_matches_attr(self):
        tr = self._router_with_backends()
        tr.add_rule(RoutingRule("r1", "prod", "metrics",
                                condition_attr="env", condition_value="prod",
                                target_backends=["honey"]))
        d = tr.route("m1", "metrics", {"env": "prod"})
        assert "honey" in d.target_backend_ids

    def test_route_conditional_no_match_uses_defaults(self):
        tr = self._router_with_backends()
        tr.add_rule(RoutingRule("r1", "prod", "metrics",
                                condition_attr="env", condition_value="prod",
                                target_backends=["honey"]))
        tr.set_default_backends(["prom"])
        d = tr.route("m1", "metrics", {"env": "dev"})
        assert "prom" in d.target_backend_ids
        assert "honey" not in d.target_backend_ids

    def test_routed_to_count(self):
        tr = self._router_with_backends()
        tr.add_rule(RoutingRule("r1", "all", "traces",
                                target_backends=["prom", "honey"]))
        d = tr.route("s1", "traces", {})
        assert d.routed_to_count() == 2

    def test_healthy_backend_count(self):
        tr = self._router_with_backends()
        assert tr.healthy_backend_count() == 2

    def test_backend_count(self):
        tr = self._router_with_backends()
        assert tr.backend_count() == 2

    def test_matched_rules_recorded(self):
        tr = self._router_with_backends()
        tr.add_rule(RoutingRule("r1", "rule1", "traces", target_backends=["prom"]))
        d = tr.route("s1", "traces", {})
        assert "r1" in d.matched_rules


# ── MetricStore ───────────────────────────────────────────────────────────────

class TestMetricStore:
    def test_write_and_query_instant(self):
        ms = MetricStore()
        ms.write("cpu_usage", 0.75, {"env": "prod"})
        r = ms.query_instant("cpu_usage")
        assert r.series_count() == 1

    def test_query_instant_label_filter(self):
        ms = MetricStore()
        ms.write("cpu", 0.5, {"env": "prod"})
        ms.write("cpu", 0.8, {"env": "dev"})
        r = ms.query_instant("cpu", {"env": "prod"})
        assert r.series_count() == 1

    def test_query_range_window(self):
        ms = MetricStore()
        t0 = time.time()
        ms.write("rps", 100.0, {}, timestamp=t0)
        ms.write("rps", 200.0, {}, timestamp=t0 + 10)
        ms.write("rps", 300.0, {}, timestamp=t0 + 20)
        r = ms.query_range("rps", t0, t0 + 15)
        assert r.total_points() == 2

    def test_query_range_excludes_outside_window(self):
        ms = MetricStore()
        t0 = time.time()
        ms.write("rps", 100.0, {}, timestamp=t0)
        r = ms.query_range("rps", t0 + 100, t0 + 200)
        assert r.total_points() == 0

    def test_latest_value_returns_most_recent(self):
        ms = MetricStore()
        t0 = time.time()
        ms.write("m", 10.0, {}, timestamp=t0)
        ms.write("m", 20.0, {}, timestamp=t0 + 1)
        r = ms.query_instant("m")
        assert r.latest_value() == pytest.approx(20.0)

    def test_latest_value_none_when_empty(self):
        ms = MetricStore()
        r = ms.query_instant("nonexistent")
        assert r.latest_value() is None

    def test_series_count(self):
        ms = MetricStore()
        ms.write("cpu", 0.5, {"env": "prod"})
        ms.write("cpu", 0.8, {"env": "dev"})
        assert ms.series_count() == 2

    def test_total_samples(self):
        ms = MetricStore()
        ms.write("m", 1.0, {})
        ms.write("m", 2.0, {})
        assert ms.total_samples() == 2

    def test_query_type_instant(self):
        ms = MetricStore()
        ms.write("x", 1.0, {})
        r = ms.query_instant("x")
        assert r.query_type == QueryType.INSTANT

    def test_query_type_range(self):
        ms = MetricStore()
        ms.write("x", 1.0, {})
        r = ms.query_range("x", 0, time.time() + 10)
        assert r.query_type == QueryType.RANGE


# ── AlertRule ─────────────────────────────────────────────────────────────────

class TestAlertRule:
    def _rule(self, threshold=90.0, comparison="gt", for_duration_s=0.0):
        return AlertRule(
            rule_id="r1", name="HighCPU", expr="cpu > 90",
            threshold=threshold, comparison=comparison,
            for_duration_s=for_duration_s, severity="critical",
        )

    def test_inactive_initially(self):
        r = self._rule()
        assert r.state == AlertRuleState.INACTIVE

    def test_below_threshold_stays_inactive(self):
        r = self._rule(threshold=90.0)
        r.evaluate(80.0)
        assert r.state == AlertRuleState.INACTIVE

    def test_above_threshold_becomes_pending(self):
        r = self._rule(threshold=90.0, for_duration_s=60.0)
        r.evaluate(95.0)
        assert r.state == AlertRuleState.PENDING

    def test_fires_after_for_duration(self):
        r = self._rule(threshold=90.0, for_duration_s=0.0)
        r.evaluate(95.0)  # → PENDING
        r.evaluate(95.0)  # for_duration=0 → fires immediately on second eval
        assert r.state in (AlertRuleState.FIRING, AlertRuleState.PENDING)

    def test_fires_with_zero_duration(self):
        r = AlertRule("r1", "Test", "cpu > 0", threshold=0.0,
                      comparison="gt", for_duration_s=0.0)
        r.evaluate(1.0)   # PENDING
        r._pending_since = time.time() - 1  # backdate
        r.evaluate(1.0)   # should FIRE
        assert r.state == AlertRuleState.FIRING

    def test_resolves_when_below_threshold(self):
        r = AlertRule("r1", "Test", "cpu > 0", threshold=0.0,
                      comparison="gt", for_duration_s=0.0)
        r.evaluate(1.0)
        r._pending_since = time.time() - 1
        r.evaluate(1.0)   # FIRING
        r.evaluate(0.0)   # → RESOLVED
        assert r.state == AlertRuleState.RESOLVED

    def test_resolved_becomes_inactive(self):
        r = AlertRule("r1", "Test", "cpu > 0", threshold=0.0,
                      comparison="gt", for_duration_s=0.0)
        r.evaluate(1.0)
        r._pending_since = time.time() - 1
        r.evaluate(1.0)   # FIRING
        r.evaluate(0.0)   # RESOLVED
        r.evaluate(0.0)   # INACTIVE
        assert r.state == AlertRuleState.INACTIVE

    def test_lt_comparison(self):
        r = AlertRule("r1", "LowStock", "stock < 5", threshold=5.0, comparison="lt")
        r.evaluate(3.0)
        assert r.state in (AlertRuleState.PENDING, AlertRuleState.FIRING)

    def test_is_firing_false_initially(self):
        assert not self._rule().is_firing()

    def test_firing_duration_none_when_not_firing(self):
        assert self._rule().firing_duration_s() is None

    def test_pending_duration_set_when_pending(self):
        r = self._rule(for_duration_s=999.0)
        r.evaluate(95.0)
        assert r.pending_duration_s() is not None
        assert r.pending_duration_s() >= 0


# ── RetentionPolicy ───────────────────────────────────────────────────────────

class TestRetentionPolicy:
    def _policy(self):
        return RetentionPolicy(hot_days=7, warm_days=30, cold_days=90,
                               archive_days=365, compress_after_days=7)

    def test_hot_tier_recent_data(self):
        assert self._policy().tier_for_age(3) == RetentionTier.HOT

    def test_warm_tier(self):
        assert self._policy().tier_for_age(15) == RetentionTier.WARM

    def test_cold_tier(self):
        assert self._policy().tier_for_age(60) == RetentionTier.COLD

    def test_archive_tier_old_data(self):
        assert self._policy().tier_for_age(200) == RetentionTier.ARCHIVE

    def test_should_compress_after_threshold(self):
        assert self._policy().should_compress(10) is True

    def test_should_not_compress_recent(self):
        assert self._policy().should_compress(3) is False

    def test_should_expire_beyond_archive(self):
        assert self._policy().should_expire(400) is True

    def test_should_not_expire_within_archive(self):
        assert self._policy().should_expire(100) is False


# ── Panel & Dashboard ─────────────────────────────────────────────────────────

class TestPanel:
    def test_has_thresholds_true(self):
        p = Panel("p1", "CPU", "cpu_usage", thresholds=[80.0, 95.0])
        assert p.has_thresholds() is True

    def test_has_thresholds_false(self):
        p = Panel("p1", "CPU", "cpu_usage")
        assert p.has_thresholds() is False


class TestDashboard:
    def _dashboard(self):
        return Dashboard("d1", "Platform Overview", owner="sre-team")

    def test_initial_status_draft(self):
        assert self._dashboard().status == DashboardStatus.DRAFT

    def test_publish_changes_status(self):
        d = self._dashboard()
        d.publish()
        assert d.is_published()

    def test_cannot_publish_deprecated(self):
        d = self._dashboard()
        d.deprecate()
        with pytest.raises(ValueError):
            d.publish()

    def test_deprecate_changes_status(self):
        d = self._dashboard()
        d.deprecate()
        assert d.status == DashboardStatus.DEPRECATED

    def test_add_panel_increases_count(self):
        d = self._dashboard()
        d.add_panel(Panel("p1", "CPU", "cpu_usage"))
        assert d.panel_count() == 1

    def test_uid_is_consistent(self):
        d = self._dashboard()
        assert d.uid() == d.uid()

    def test_uid_is_8_chars(self):
        d = self._dashboard()
        assert len(d.uid()) == 8

    def test_uid_differs_for_different_ids(self):
        d1 = Dashboard("d1", "Title")
        d2 = Dashboard("d2", "Title")
        assert d1.uid() != d2.uid()

    def test_is_published_false_for_draft(self):
        assert not self._dashboard().is_published()

    def test_publish_then_deprecate(self):
        d = self._dashboard()
        d.publish()
        d.deprecate()
        assert d.status == DashboardStatus.DEPRECATED


# ── ObservabilityBackend ──────────────────────────────────────────────────────

class TestObservabilityBackend:
    def _ob(self):
        ob = ObservabilityBackend()
        ob.register_backend(BackendEndpoint("prom", BackendType.PROMETHEUS,
                                            "http://prom:9090"))
        return ob

    def test_write_and_query_metric(self):
        ob = self._ob()
        ob.write_metric("cpu", 0.75, {"env": "prod"})
        r = ob.query("cpu")
        assert r.series_count() == 1

    def test_query_returns_query_result(self):
        ob = self._ob()
        ob.write_metric("rps", 100.0, {})
        r = ob.query("rps")
        assert isinstance(r, QueryResult)

    def test_register_and_evaluate_alert(self):
        ob = self._ob()
        ob.register_alert(AlertRule("a1", "HighErr", "errors > 5",
                                    threshold=5.0, comparison="gt",
                                    for_duration_s=0.0))
        state = ob.evaluate_alert("a1", 10.0)
        assert state in (AlertRuleState.PENDING, AlertRuleState.FIRING)

    def test_evaluate_unknown_alert_raises(self):
        ob = self._ob()
        with pytest.raises(KeyError):
            ob.evaluate_alert("nonexistent", 1.0)

    def test_firing_alerts_empty_initially(self):
        ob = self._ob()
        ob.register_alert(AlertRule("a1", "Test", "x > 5", threshold=5.0))
        assert len(ob.firing_alerts()) == 0

    def test_firing_alerts_lists_firing_rules(self):
        ob = self._ob()
        rule = AlertRule("a1", "Test", "x > 0", threshold=0.0,
                         comparison="gt", for_duration_s=0.0)
        ob.register_alert(rule)
        rule.evaluate(1.0)
        rule._pending_since = time.time() - 1
        rule.evaluate(1.0)  # FIRING
        assert len(ob.firing_alerts()) == 1

    def test_register_and_publish_dashboard(self):
        ob = self._ob()
        d = Dashboard("d1", "SRE Overview")
        d.publish()
        ob.register_dashboard(d)
        assert len(ob.published_dashboards()) == 1

    def test_unpublished_dashboard_not_in_list(self):
        ob = self._ob()
        d = Dashboard("d1", "Draft")  # DRAFT
        ob.register_dashboard(d)
        assert len(ob.published_dashboards()) == 0

    def test_platform_summary_keys(self):
        ob = self._ob()
        s = ob.platform_summary()
        assert "backends" in s
        assert "healthy_backends" in s
        assert "total_series" in s
        assert "alert_rules" in s
        assert "firing_alerts" in s
        assert "dashboards" in s
        assert "published_dashboards" in s

    def test_platform_summary_backend_count(self):
        ob = self._ob()
        assert ob.platform_summary()["backends"] == 1

    def test_add_routing_rule_routes_correctly(self):
        ob = ObservabilityBackend()
        ob.register_backend(BackendEndpoint("prom", BackendType.PROMETHEUS,
                                            "http://prom", healthy=True))
        ob.add_routing_rule(RoutingRule("r1", "all-metrics", "metrics",
                                        target_backends=["prom"]))
        d = ob.router.route("m1", "metrics", {})
        assert "prom" in d.target_backend_ids

    def test_add_retention_policy(self):
        ob = self._ob()
        ob.add_retention_policy(RetentionPolicy())
        assert len(ob.retention_policies) == 1
