"""Tests for otel_collector.py — OTel Collector processor/exporter/receiver engine."""
import pytest
import time
from otel_collector import (
    Span, MetricPoint, LogRecord, SignalType, ExporterType, SamplingDecision,
    BatchProcessor, MemoryLimiterProcessor, AttributesProcessor, FilterProcessor,
    TailSamplingProcessor, OTLPReceiver, HostMetricsReceiver,
    PrometheusExporter, HoneycombExporter, JaegerExporter,
    Pipeline, OTelCollector,
)


# ── Span ──────────────────────────────────────────────────────────────────────

class TestSpan:
    def _span(self, status=0):
        return Span("t1", "s1", "http.request", "api-svc", duration_ms=50.0,
                    status_code=status)

    def test_is_error_false_for_ok(self):
        assert not self._span(0).is_error()

    def test_is_error_true_for_error(self):
        assert self._span(1).is_error()

    def test_add_attribute(self):
        s = self._span()
        s.add_attribute("http.status_code", "200")
        assert s.attributes["http.status_code"] == "200"

    def test_add_event(self):
        s = self._span()
        s.add_event("db.query", {"sql": "SELECT 1"})
        assert len(s.events) == 1
        assert s.events[0]["name"] == "db.query"

    def test_span_has_timestamp(self):
        s = self._span()
        assert s.timestamp > 0


# ── MetricPoint ───────────────────────────────────────────────────────────────

class TestMetricPoint:
    def test_metric_defaults(self):
        m = MetricPoint("cpu.utilization", 0.45)
        assert m.name == "cpu.utilization"
        assert m.value == 0.45
        assert m.metric_type == "gauge"

    def test_metric_with_labels(self):
        m = MetricPoint("requests_total", 100.0, {"env": "prod"})
        assert m.labels["env"] == "prod"


# ── LogRecord ─────────────────────────────────────────────────────────────────

class TestLogRecord:
    def test_severity_level_info(self):
        log = LogRecord("message", severity="INFO")
        assert log.severity_level() == 1

    def test_severity_level_error(self):
        log = LogRecord("error", severity="ERROR")
        assert log.severity_level() == 3

    def test_severity_level_unknown(self):
        log = LogRecord("x", severity="TRACE")
        assert log.severity_level() == 1  # default


# ── BatchProcessor ────────────────────────────────────────────────────────────

class TestBatchProcessor:
    def test_buffer_accumulates(self):
        bp = BatchProcessor(max_batch_size=3)
        bp.process("a")
        bp.process("b")
        assert bp.pending() == 2

    def test_auto_flush_on_max(self):
        bp = BatchProcessor(max_batch_size=2)
        bp.process("a")
        batch = bp.process("b")
        assert len(batch) == 2
        assert bp.pending() == 0

    def test_explicit_flush(self):
        bp = BatchProcessor(max_batch_size=10)
        bp.process("x")
        batch = bp.flush()
        assert len(batch) == 1
        assert bp.pending() == 0

    def test_flush_count_increments(self):
        bp = BatchProcessor(max_batch_size=1)
        bp.process("x")
        assert bp._flushes == 1

    def test_empty_flush_does_not_increment(self):
        bp = BatchProcessor()
        bp.flush()
        assert bp._flushes == 0


# ── MemoryLimiterProcessor ────────────────────────────────────────────────────

class TestMemoryLimiterProcessor:
    def test_pass_below_limit(self):
        ml = MemoryLimiterProcessor(limit_mib=512)
        ml.set_memory_usage(100.0)
        result = ml.process("item")
        assert result is not None

    def test_drop_at_limit(self):
        ml = MemoryLimiterProcessor(limit_mib=256)
        ml.set_memory_usage(300.0)
        result = ml.process("item")
        assert result is None
        assert ml.dropped_count == 1

    def test_utilization_pct(self):
        ml = MemoryLimiterProcessor(limit_mib=100)
        ml.set_memory_usage(50.0)
        assert ml.utilization_pct() == pytest.approx(50.0)

    def test_utilization_caps_at_100(self):
        ml = MemoryLimiterProcessor(limit_mib=100)
        ml.set_memory_usage(200.0)
        assert ml.utilization_pct() == 100.0

    def test_should_drop_false_below_limit(self):
        ml = MemoryLimiterProcessor(limit_mib=512)
        ml.set_memory_usage(100.0)
        assert not ml.should_drop()


# ── AttributesProcessor ───────────────────────────────────────────────────────

class TestAttributesProcessor:
    def _span(self):
        return Span("t1", "s1", "op", "svc", 10.0, attributes={"env": "dev"})

    def test_insert_new_key(self):
        ap = AttributesProcessor()
        ap.add_action("insert", "team", "platform")
        s = ap.process_span(self._span())
        assert s.attributes["team"] == "platform"

    def test_insert_does_not_overwrite(self):
        ap = AttributesProcessor()
        ap.add_action("insert", "env", "prod")
        s = ap.process_span(self._span())
        assert s.attributes["env"] == "dev"   # unchanged

    def test_update_existing(self):
        ap = AttributesProcessor()
        ap.add_action("update", "env", "prod")
        s = ap.process_span(self._span())
        assert s.attributes["env"] == "prod"

    def test_upsert_new_key(self):
        ap = AttributesProcessor()
        ap.add_action("upsert", "region", "eu-west-1")
        s = ap.process_span(self._span())
        assert s.attributes["region"] == "eu-west-1"

    def test_delete_key(self):
        ap = AttributesProcessor()
        ap.add_action("delete", "env")
        s = ap.process_span(self._span())
        assert "env" not in s.attributes

    def test_hash_key(self):
        ap = AttributesProcessor()
        ap.add_action("hash", "env")
        s = ap.process_span(self._span())
        assert s.attributes["env"] != "dev"
        assert len(s.attributes["env"]) == 16

    def test_process_log_upsert(self):
        ap = AttributesProcessor()
        ap.add_action("upsert", "service", "api")
        log = LogRecord("test")
        log = ap.process_log(log)
        assert log.attributes["service"] == "api"


# ── FilterProcessor ───────────────────────────────────────────────────────────

class TestFilterProcessor:
    def _span(self, env="prod"):
        s = Span("t1", "s1", "op", "svc", 10.0)
        s.attributes["env"] = env
        return s

    def test_include_passes_matching_span(self):
        fp = FilterProcessor()
        fp.add_include("env", "prod")
        assert fp.should_keep_span(self._span("prod"))

    def test_include_drops_non_matching(self):
        fp = FilterProcessor()
        fp.add_include("env", "prod")
        assert not fp.should_keep_span(self._span("dev"))

    def test_exclude_drops_matching(self):
        fp = FilterProcessor()
        fp.add_exclude("env", "dev")
        assert not fp.should_keep_span(self._span("dev"))

    def test_exclude_passes_non_matching(self):
        fp = FilterProcessor()
        fp.add_exclude("env", "dev")
        assert fp.should_keep_span(self._span("prod"))

    def test_no_conditions_passes_all(self):
        fp = FilterProcessor()
        assert fp.should_keep_span(self._span("anything"))

    def test_dropped_count_increments(self):
        fp = FilterProcessor()
        fp.add_exclude("env", "dev")
        fp.should_keep_span(self._span("dev"))
        assert fp.dropped_count == 1

    def test_metric_filter(self):
        fp = FilterProcessor()
        fp.add_include("env", "prod")
        m = MetricPoint("cpu", 0.5, {"env": "prod"})
        assert fp.should_keep_metric(m)


# ── TailSamplingProcessor ─────────────────────────────────────────────────────

class TestTailSamplingProcessor:
    def test_error_span_always_sampled(self):
        ts = TailSamplingProcessor(error_policy_enabled=True)
        s = Span("trace-err", "s1", "op", "svc", 10.0, status_code=1)
        ts.add_span(s)
        assert ts.decide("trace-err") == SamplingDecision.SAMPLE

    def test_slow_trace_sampled(self):
        ts = TailSamplingProcessor(latency_threshold_ms=100.0,
                                    probabilistic_rate=0.0)
        s = Span("trace-slow", "s1", "op", "svc", duration_ms=200.0)
        ts.add_span(s)
        assert ts.decide("trace-slow") == SamplingDecision.SAMPLE

    def test_unknown_trace_drops(self):
        ts = TailSamplingProcessor(probabilistic_rate=0.0)
        assert ts.decide("nonexistent") == SamplingDecision.DROP

    def test_sampling_rate_increases_with_errors(self):
        ts = TailSamplingProcessor(probabilistic_rate=1.0)
        for i in range(10):
            s = Span(f"trace-{i}", f"s{i}", "op", "svc", 10.0)
            ts.add_span(s)
            ts.decide(f"trace-{i}")
        assert ts.sampling_rate() > 0

    def test_pending_traces_count(self):
        ts = TailSamplingProcessor()
        s = Span("t1", "s1", "op", "svc", 10.0)
        ts.add_span(s)
        assert ts.pending_traces() >= 1

    def test_drop_increments_counter(self):
        ts = TailSamplingProcessor(probabilistic_rate=0.0,
                                    latency_threshold_ms=1e9)
        s = Span("trace-normal", "s1", "op", "svc", 10.0, status_code=0)
        ts.add_span(s)
        ts.decide("trace-normal")
        assert ts._dropped >= 1


# ── OTLPReceiver ──────────────────────────────────────────────────────────────

class TestOTLPReceiver:
    def test_receive_spans(self):
        r = OTLPReceiver()
        spans = [Span(f"t{i}", f"s{i}", "op", "svc", 10.0) for i in range(5)]
        r.receive_spans(spans)
        assert r.stats()["spans"] == 5

    def test_receive_metrics(self):
        r = OTLPReceiver()
        r.receive_metrics([MetricPoint("cpu", 0.5)])
        assert r.stats()["metrics"] == 1

    def test_receive_logs(self):
        r = OTLPReceiver()
        r.receive_logs([LogRecord("msg"), LogRecord("msg2")])
        assert r.stats()["logs"] == 2

    def test_total_received(self):
        r = OTLPReceiver()
        r.receive_spans([Span("t", "s", "op", "svc", 1.0)])
        r.receive_metrics([MetricPoint("m", 1.0)])
        assert r.total_received == 2


# ── HostMetricsReceiver ───────────────────────────────────────────────────────

class TestHostMetricsReceiver:
    def test_scrape_returns_4_metrics(self):
        hr = HostMetricsReceiver()
        metrics = hr.scrape(cpu_pct=50.0, mem_pct=60.0,
                            disk_read_mbps=10.0, net_rx_mbps=5.0)
        assert len(metrics) == 4

    def test_cpu_metric_normalized(self):
        hr = HostMetricsReceiver()
        metrics = hr.scrape(cpu_pct=50.0, mem_pct=0.0, disk_read_mbps=0.0, net_rx_mbps=0.0)
        cpu = next(m for m in metrics if "cpu" in m.name)
        assert cpu.value == pytest.approx(0.5)

    def test_seconds_since_scrape_initially_infinite(self):
        hr = HostMetricsReceiver()
        assert hr.seconds_since_scrape() == float("inf")

    def test_seconds_since_scrape_after_call(self):
        hr = HostMetricsReceiver()
        hr.scrape(0, 0, 0, 0)
        assert hr.seconds_since_scrape() < 1.0


# ── PrometheusExporter ────────────────────────────────────────────────────────

class TestPrometheusExporter:
    def test_export_stores_metrics(self):
        pe = PrometheusExporter()
        pe.export([MetricPoint("http.requests", 100.0)])
        assert pe.metric_count() == 1

    def test_exposition_text_format(self):
        pe = PrometheusExporter()
        pe.export([MetricPoint("cpu.usage", 0.5, {})])
        text = pe.exposition_text()
        assert "cpu_usage" in text
        assert "0.5" in text

    def test_namespace_prefix(self):
        pe = PrometheusExporter(namespace="myapp")
        pe.export([MetricPoint("errors", 3.0)])
        assert "myapp_errors" in pe.exposition_text()

    def test_labels_in_exposition(self):
        pe = PrometheusExporter()
        pe.export([MetricPoint("rpc.calls", 1.0, {"service": "api"})])
        text = pe.exposition_text()
        assert 'service="api"' in text


# ── HoneycombExporter ─────────────────────────────────────────────────────────

class TestHoneycombExporter:
    def test_export_spans_returns_count(self):
        he = HoneycombExporter(api_key="key", dataset="prod")
        spans = [Span("t1", "s1", "op", "svc", 10.0)]
        result = he.export_spans(spans)
        assert result["exported"] == 1

    def test_export_increments_counter(self):
        he = HoneycombExporter()
        he.export_spans([Span("t1", "s1", "op", "svc", 1.0),
                         Span("t2", "s2", "op", "svc", 1.0)])
        assert he.exported_count() == 2

    def test_export_status_ok(self):
        he = HoneycombExporter()
        result = he.export_spans([Span("t", "s", "op", "svc", 1.0)])
        assert result["status"] == "ok"


# ── JaegerExporter ────────────────────────────────────────────────────────────

class TestJaegerExporter:
    def test_export_returns_true(self):
        je = JaegerExporter()
        result = je.export([Span("t1", "s1", "op", "svc", 10.0)])
        assert result is True

    def test_export_increments_count(self):
        je = JaegerExporter()
        je.export([Span("t1", "s1", "op", "svc", 1.0)])
        je.export([Span("t2", "s2", "op", "svc", 1.0)])
        assert je.exported_count() == 2


# ── Pipeline ──────────────────────────────────────────────────────────────────

class TestPipeline:
    def _pipeline(self):
        return Pipeline("traces-prod", SignalType.TRACES)

    def test_add_processor_and_exporter(self):
        p = self._pipeline()
        p.add_processor(BatchProcessor())
        p.add_exporter(PrometheusExporter())
        assert len(p.processors) == 1
        assert len(p.exporters) == 1

    def test_process_spans_with_filter_drops(self):
        p = self._pipeline()
        fp = FilterProcessor()
        fp.add_exclude("env", "dev")
        p.add_processor(fp)
        s = Span("t1", "s1", "op", "svc", 10.0)
        s.attributes["env"] = "dev"
        result = p.process_spans([s])
        assert len(result) == 0

    def test_process_spans_with_attrs(self):
        p = self._pipeline()
        ap = AttributesProcessor()
        ap.add_action("upsert", "region", "eu-west-1")
        p.add_processor(ap)
        s = Span("t1", "s1", "op", "svc", 10.0)
        result = p.process_spans([s])
        assert result[0].attributes["region"] == "eu-west-1"

    def test_stats_returns_dict(self):
        p = self._pipeline()
        stats = p.stats()
        assert "processed" in stats
        assert "dropped" in stats

    def test_memory_limiter_drops_when_over(self):
        p = self._pipeline()
        ml = MemoryLimiterProcessor(limit_mib=100)
        ml.set_memory_usage(200.0)
        p.add_processor(ml)
        s = Span("t1", "s1", "op", "svc", 10.0)
        result = p.process_spans([s])
        assert len(result) == 0


# ── OTelCollector ─────────────────────────────────────────────────────────────

class TestOTelCollector:
    def test_add_and_get_pipeline(self):
        col = OTelCollector()
        p = Pipeline("traces", SignalType.TRACES)
        col.add_pipeline(p)
        assert col.get_pipeline("traces") is p

    def test_route_spans_through_pipeline(self):
        col = OTelCollector()
        p = Pipeline("traces", SignalType.TRACES)
        col.add_pipeline(p)
        spans = [Span("t1", "s1", "op", "svc", 10.0)]
        result = col.route_spans(spans, "traces")
        assert len(result) == 1

    def test_route_to_unknown_pipeline_raises(self):
        col = OTelCollector()
        with pytest.raises(KeyError):
            col.route_spans([], "nonexistent")

    def test_health_healthy_initially(self):
        col = OTelCollector()
        h = col.health()
        assert h["status"] == "healthy"

    def test_set_unhealthy(self):
        col = OTelCollector()
        col.set_healthy(False)
        assert col.health()["status"] == "unhealthy"

    def test_aggregate_stats(self):
        col = OTelCollector()
        p = Pipeline("traces", SignalType.TRACES)
        col.add_pipeline(p)
        col.route_spans([Span("t1", "s1", "op", "svc", 1.0)], "traces")
        stats = col.aggregate_stats()
        assert stats["total_processed"] == 1

    def test_pipeline_names(self):
        col = OTelCollector()
        col.add_pipeline(Pipeline("traces", SignalType.TRACES))
        col.add_pipeline(Pipeline("metrics", SignalType.METRICS))
        assert set(col.pipeline_names()) == {"traces", "metrics"}
