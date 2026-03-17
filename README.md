# focused-otel-platform-poc

A production-grade observability platform POC demonstrating OpenTelemetry pipeline engineering, SRE practices, Infrastructure-as-Code automation, and multi-backend telemetry routing — built to align with the Staff Platform Engineer role requirements at Focused.

## Modules

| Module | Description | Key Concepts |
|---|---|---|
| `otel_collector.py` | OTel Collector engine with processors, receivers, exporters, and pipeline routing | BatchProcessor, MemoryLimiter, TailSampling, OTLP/HostMetrics receivers, Prometheus/Honeycomb/Jaeger exporters |
| `sre_platform.py` | SRE platform: SLI/SLO error budgets, burn-rate alerting, incident lifecycle, toil tracking | Multi-window burn-rate alerts, error budget consumption, MTTR calculation |
| `iac_automation.py` | Terraform plan parsing, drift detection, compliance policy engine, cost estimation | ResourceChange, DriftDetector, PolicyEngine (CIS/SOC2), CostEstimator |
| `telemetry_pipeline.py` | End-to-end telemetry pipeline: semantic convention enforcement, cardinality management, adaptive sampling | ProbabilisticSampler, RateLimitingSampler, AdaptiveSampler, MetricBuffer aggregations |
| `observability_backend.py` | Multi-backend observability platform: routing, query API, alert evaluation, dashboard management, retention | TelemetryRouter with health-aware routing, MetricStore, AlertRule state machine, RetentionPolicy tiers |

## Tech Stack Alignment

| JD Requirement | Implementation |
|---|---|
| OpenTelemetry SDK & Collector | `otel_collector.py` — full OTel Collector pipeline with batch/memory/attribute/filter/tail-sampling processors |
| SLI/SLO & error budgets | `sre_platform.py` — SLO class with error_budget_minutes(), burn_rate(), multi-window BurnRateAlert |
| Terraform / IaC | `iac_automation.py` — TerraformPlan parser, DriftDetector, CIS compliance enforcement |
| Prometheus / Grafana / Honeycomb | `observability_backend.py` & `otel_collector.py` — PrometheusExporter, HoneycombExporter, multi-backend routing |
| Kubernetes / multi-cloud | `iac_automation.py` — CloudProvider.AWS/GCP/AZURE resource change tracking |
| Incident management | `sre_platform.py` — Incident lifecycle: OPEN→ACKNOWLEDGED→MITIGATED→RESOLVED→POST_MORTEM |
| Cardinality control | `telemetry_pipeline.py` — CardinalityManager with per-metric limits and CardinalityRisk levels |

## Running Tests

```bash
pip install -r requirements.txt
pytest tests/ -v
```

Expected: ~250 tests across 5 test files, all passing.

## Architecture

```
OTLP Receivers ──► Processor Chain ──► Exporters
                   (Batch, Memory,      (Prometheus,
                    Attributes,          Honeycomb,
                    Filter,              Jaeger)
                    TailSampling)
                        │
                        ▼
               TelemetryPipeline
               (Semantic validation,
                Cardinality control,
                Adaptive sampling)
                        │
                        ▼
              ObservabilityBackend
              (Multi-backend routing,
               MetricStore, Alerts,
               Dashboards, Retention)
```
