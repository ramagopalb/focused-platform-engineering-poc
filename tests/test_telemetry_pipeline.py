"""Tests for telemetry_pipeline.py — semantic conventions, cardinality, sampling."""
import pytest
from telemetry_pipeline import (
    SemanticConvention, ConventionViolation, SemanticConventionEnforcer,
    LabelSet, CardinalityManager, CardinalityRisk,
    ProbabilisticSampler, RateLimitingSampler, AdaptiveSampler,
    MetricBuffer, MetricAggregation, TelemetryPipeline,
)


# ── SemanticConventionEnforcer ────────────────────────────────────────────────

class TestSemanticConventionEnforcer:
    def test_no_violation_with_required_attrs(self):
        enc = SemanticConventionEnforcer()
        v = enc.validate_span("s1",
                               {"http.method": "GET", "http.url": "/api",
                                "http.status_code": "200"},
                               SemanticConvention.HTTP)
        assert v is None

    def test_violation_missing_attr(self):
        enc = SemanticConventionEnforcer()
        v = enc.validate_span("s1", {"http.method": "GET"}, SemanticConvention.HTTP)
        assert v is not None
        assert len(v.missing_attributes) > 0

    def test_violation_count_increments(self):
        enc = SemanticConventionEnforcer()
        enc.validate_span("s1", {}, SemanticConvention.HTTP)
        enc.validate_span("s2", {}, SemanticConvention.DB)
        assert enc.violation_count() == 2

    def test_violations_filtered_by_convention(self):
        enc = SemanticConventionEnforcer()
        enc.validate_span("s1", {}, SemanticConvention.HTTP)
        enc.validate_span("s2", {}, SemanticConvention.DB)
        assert len(enc.violations_for_convention(SemanticConvention.HTTP)) == 1

    def test_compliance_pct_100_no_violations(self):
        enc = SemanticConventionEnforcer()
        assert enc.compliance_pct(10) == 100.0

    def test_compliance_pct_decreases_with_violations(self):
        enc = SemanticConventionEnforcer()
        enc.validate_span("s1", {}, SemanticConvention.HTTP)
        pct = enc.compliance_pct(10)
        assert pct < 100.0

    def test_strict_mode_sets_error_severity(self):
        enc = SemanticConventionEnforcer(strict=True)
        v = enc.validate_span("s1", {}, SemanticConvention.K8S)
        assert v is not None
        assert v.severity == "error"

    def test_non_strict_sets_warn_severity(self):
        enc = SemanticConventionEnforcer(strict=False)
        v = enc.validate_span("s1", {}, SemanticConvention.K8S)
        assert v.severity == "warn"

    def test_is_critical_violation_multiple_missing(self):
        v = ConventionViolation("s1", SemanticConvention.HTTP,
                                ["http.method", "http.url", "http.status_code"])
        assert v.is_critical()

    def test_not_critical_single_missing(self):
        v = ConventionViolation("s1", SemanticConvention.HTTP, ["http.method"])
        assert not v.is_critical()


# ── LabelSet & CardinalityManager ────────────────────────────────────────────

class TestLabelSet:
    def test_fingerprint_consistent(self):
        ls = LabelSet("cpu", {"env": "prod", "service": "api"})
        assert ls.fingerprint() == ls.fingerprint()

    def test_fingerprint_differs_different_labels(self):
        ls1 = LabelSet("cpu", {"env": "prod"})
        ls2 = LabelSet("cpu", {"env": "dev"})
        assert ls1.fingerprint() != ls2.fingerprint()

    def test_label_count(self):
        ls = LabelSet("m", {"a": "1", "b": "2"})
        assert ls.label_count() == 2


class TestCardinalityManager:
    def test_accept_first_series(self):
        cm = CardinalityManager()
        ls = LabelSet("cpu", {"env": "prod"})
        assert cm.observe(ls) is True

    def test_accept_same_series_twice(self):
        cm = CardinalityManager()
        ls = LabelSet("cpu", {"env": "prod"})
        cm.observe(ls)
        assert cm.observe(ls) is True

    def test_drop_when_limit_exceeded(self):
        cm = CardinalityManager()
        cm.set_limit("cpu", 2)
        cm.observe(LabelSet("cpu", {"env": "prod"}))
        cm.observe(LabelSet("cpu", {"env": "dev"}))
        # Third unique series should be dropped
        assert cm.observe(LabelSet("cpu", {"env": "staging"})) is False
        assert cm.dropped_count() == 1

    def test_cardinality_count(self):
        cm = CardinalityManager()
        cm.observe(LabelSet("m", {"a": "1"}))
        cm.observe(LabelSet("m", {"a": "2"}))
        assert cm.cardinality("m") == 2

    def test_risk_low_below_threshold(self):
        cm = CardinalityManager()
        cm.observe(LabelSet("m", {"a": "1"}))
        assert cm.risk("m") == CardinalityRisk.LOW

    def test_risk_critical_at_high_threshold(self):
        cm = CardinalityManager()
        for i in range(10001):
            cm.observe(LabelSet("m", {"i": str(i)}))
        # If within limit (default 10000), count them
        assert cm.risk("m") in (CardinalityRisk.CRITICAL, CardinalityRisk.HIGH)

    def test_total_series_sums_across_metrics(self):
        cm = CardinalityManager()
        cm.observe(LabelSet("a", {"k": "1"}))
        cm.observe(LabelSet("b", {"k": "2"}))
        assert cm.total_series() == 2

    def test_metric_names_list(self):
        cm = CardinalityManager()
        cm.observe(LabelSet("cpu", {}))
        cm.observe(LabelSet("mem", {}))
        names = cm.metric_names()
        assert "cpu" in names
        assert "mem" in names


# ── ProbabilisticSampler ──────────────────────────────────────────────────────

class TestProbabilisticSampler:
    def test_always_sample_rate_1(self):
        ps = ProbabilisticSampler(sample_rate=1.0)
        for i in range(20):
            assert ps.should_sample(f"trace-{i}")

    def test_never_sample_rate_0(self):
        ps = ProbabilisticSampler(sample_rate=0.0)
        for i in range(20):
            assert not ps.should_sample(f"trace-{i}")

    def test_deterministic_for_same_trace(self):
        ps = ProbabilisticSampler(sample_rate=0.5)
        d1 = ps.should_sample("trace-abc")
        d2 = ps.should_sample("trace-abc")
        assert d1 == d2

    def test_effective_rate_approx_target(self):
        ps = ProbabilisticSampler(sample_rate=0.5)
        for i in range(1000):
            ps.should_sample(f"trace-{i:04d}")
        rate = ps.effective_rate()
        assert 0.3 <= rate <= 0.7


# ── RateLimitingSampler ───────────────────────────────────────────────────────

class TestRateLimitingSampler:
    def test_allows_up_to_limit(self):
        rls = RateLimitingSampler(max_traces_per_second=3)
        results = [rls.should_sample() for _ in range(5)]
        assert results[:3] == [True, True, True]
        assert results[3] is False

    def test_dropped_count_increments(self):
        rls = RateLimitingSampler(max_traces_per_second=1)
        rls.should_sample()
        rls.should_sample()  # over limit
        assert rls.dropped_count() >= 1

    def test_current_rate_within_window(self):
        rls = RateLimitingSampler(max_traces_per_second=10)
        rls.should_sample()
        rls.should_sample()
        assert rls.current_rate() == 2


# ── AdaptiveSampler ───────────────────────────────────────────────────────────

class TestAdaptiveSampler:
    def test_initial_rate_is_target(self):
        a = AdaptiveSampler(target_rate_pct=5.0)
        assert a.current_rate_pct() == 5.0

    def test_adjust_increases_rate_on_high_error(self):
        a = AdaptiveSampler(target_rate_pct=5.0, error_rate_threshold=5.0)
        new_rate = a.adjust(error_rate_pct=10.0, throughput_per_sec=100)
        assert new_rate > 5.0

    def test_adjust_increases_rate_on_low_throughput(self):
        a = AdaptiveSampler(target_rate_pct=5.0)
        new_rate = a.adjust(error_rate_pct=0.0, throughput_per_sec=5)
        assert new_rate >= 5.0

    def test_adjust_decreases_rate_on_high_throughput(self):
        a = AdaptiveSampler(target_rate_pct=10.0, max_rate_pct=50.0)
        # Push rate up first
        a._current_rate = 20.0
        new_rate = a.adjust(error_rate_pct=0.0, throughput_per_sec=2000)
        assert new_rate < 20.0

    def test_always_samples_error_traces_above_threshold(self):
        a = AdaptiveSampler(target_rate_pct=50.0, error_rate_threshold=5.0)
        a._current_rate = 50.0
        # Force sample error
        sampled = a.should_sample("trace-error", is_error=True)
        assert sampled is True

    def test_effective_rate_within_expected_range(self):
        a = AdaptiveSampler(target_rate_pct=50.0)
        a._current_rate = 50.0
        for i in range(200):
            a.should_sample(f"t-{i:04d}")
        rate = a.effective_rate_pct()
        assert 20.0 <= rate <= 80.0


# ── MetricBuffer ─────────────────────────────────────────────────────────────

class TestMetricBuffer:
    def test_last_aggregation(self):
        mb = MetricBuffer("m", MetricAggregation.LAST)
        mb.record(1.0)
        mb.record(5.0)
        assert mb.aggregate() == 5.0

    def test_sum_aggregation(self):
        mb = MetricBuffer("m", MetricAggregation.SUM)
        for v in [1.0, 2.0, 3.0]:
            mb.record(v)
        assert mb.aggregate() == pytest.approx(6.0)

    def test_min_aggregation(self):
        mb = MetricBuffer("m", MetricAggregation.MIN)
        for v in [5.0, 1.0, 3.0]:
            mb.record(v)
        assert mb.aggregate() == 1.0

    def test_max_aggregation(self):
        mb = MetricBuffer("m", MetricAggregation.MAX)
        for v in [5.0, 1.0, 3.0]:
            mb.record(v)
        assert mb.aggregate() == 5.0

    def test_avg_aggregation(self):
        mb = MetricBuffer("m", MetricAggregation.AVG)
        for v in [2.0, 4.0, 6.0]:
            mb.record(v)
        assert mb.aggregate() == pytest.approx(4.0)

    def test_count_aggregation(self):
        mb = MetricBuffer("m", MetricAggregation.COUNT)
        for _ in range(7):
            mb.record(1.0)
        assert mb.aggregate() == pytest.approx(7.0)

    def test_percentile_p99(self):
        mb = MetricBuffer("m", MetricAggregation.HISTOGRAM)
        for v in range(1, 101):
            mb.record(float(v))
        p99 = mb.percentile(0.99)
        assert 98 <= p99 <= 100

    def test_flush_clears_buffer(self):
        mb = MetricBuffer("m", MetricAggregation.SUM)
        mb.record(5.0)
        mb.flush()
        assert mb.observation_count() == 0

    def test_aggregate_none_when_empty(self):
        mb = MetricBuffer("m", MetricAggregation.LAST)
        assert mb.aggregate() is None


# ── TelemetryPipeline ─────────────────────────────────────────────────────────

class TestTelemetryPipeline:
    def test_receive_span_sampled(self):
        tp = TelemetryPipeline()
        tp.adaptive_sampler._current_rate = 100.0
        # All traces should be sampled at 100%
        sampled_count = sum(
            1 for i in range(20)
            if tp.receive_span(f"trace-{i:04d}", f"span-{i}", {})
        )
        assert sampled_count > 0

    def test_convention_validation_on_receive(self):
        tp = TelemetryPipeline()
        tp.receive_span("t1", "s1", {}, SemanticConvention.HTTP)
        assert tp.enforcer.violation_count() > 0

    def test_receive_metric_accepted(self):
        tp = TelemetryPipeline()
        ok = tp.receive_metric("cpu", 0.5, {"env": "prod"})
        assert ok is True

    def test_receive_metric_dropped_on_cardinality(self):
        tp = TelemetryPipeline()
        tp.cardinality_manager.set_limit("cpu", 1)
        tp.receive_metric("cpu", 0.5, {"env": "prod"})
        dropped = not tp.receive_metric("cpu", 0.6, {"env": "dev"})
        assert dropped

    def test_flush_metrics_returns_aggregated(self):
        tp = TelemetryPipeline()
        tp.receive_metric("rps", 10.0, {"service": "api"})
        result = tp.flush_metrics()
        assert len(result) >= 1

    def test_pipeline_stats_keys(self):
        tp = TelemetryPipeline()
        stats = tp.pipeline_stats()
        assert "spans_received" in stats
        assert "metrics_received" in stats
        assert "convention_violations" in stats

    def test_spans_received_increments(self):
        tp = TelemetryPipeline()
        tp.receive_span("t1", "s1", {})
        tp.receive_span("t2", "s2", {})
        assert tp.pipeline_stats()["spans_received"] == 2

    def test_metrics_received_increments(self):
        tp = TelemetryPipeline()
        tp.receive_metric("m", 1.0, {})
        assert tp.pipeline_stats()["metrics_received"] == 1
