"""
Tests for Focused — Staff Platform Engineer POC
Internal Developer Platform: Paved-Road Engineering
"""

import pytest
from main import (
    PavedRoadPlatform,
    PulumiTerraformOrchestrator,
    OpenTelemetryPlatform,
    DeveloperExperienceDashboard,
    ArgoApplicationManager,
)


# ============================================================
# PavedRoadPlatform Tests
# ============================================================

class TestPavedRoadPlatform:

    def setup_method(self):
        self.platform = PavedRoadPlatform()

    def test_scaffold_service_go(self):
        result = self.platform.scaffold_service("order-service", "go-service", "payments")
        assert result["service_name"] == "order-service"
        assert result["language"] == "go-service"
        assert result["team"] == "payments"
        assert result["golden_path_compliant"] is True
        assert "Dockerfile" in result["artifacts"]
        assert "helm_chart" in result["artifacts"]
        assert "github_workflow" in result["artifacts"]
        assert "otel_instrumentation" in result["artifacts"]

    def test_scaffold_service_python(self):
        result = self.platform.scaffold_service("ml-service", "python-service", "data")
        assert result["language"] == "python-service"
        assert result["artifacts"]["otel_instrumentation"]["service_name"] == "ml-service"

    def test_scaffold_service_unsupported_language(self):
        with pytest.raises(ValueError, match="Unsupported language"):
            self.platform.scaffold_service("my-service", "cobol-service", "legacy")

    def test_dockerfile_has_non_root_user(self):
        result = self.platform.scaffold_service("api-service", "go-service", "platform")
        assert result["artifacts"]["Dockerfile"]["non_root_user"] is True

    def test_dockerfile_has_security_scan_required(self):
        result = self.platform.scaffold_service("api-service", "go-service", "platform")
        assert result["artifacts"]["Dockerfile"]["security_scan_required"] is True

    def test_helm_chart_has_network_policy(self):
        result = self.platform.scaffold_service("api-service", "go-service", "platform")
        assert result["artifacts"]["helm_chart"]["network_policy"] == "default-deny"

    def test_helm_chart_has_resource_limits(self):
        result = self.platform.scaffold_service("api-service", "go-service", "platform")
        resources = result["artifacts"]["helm_chart"]["values"]["resources"]
        assert "requests" in resources
        assert "limits" in resources

    def test_provision_namespace_standard(self):
        ns = self.platform.provision_namespace("payments-prod", "payments")
        assert ns["namespace"] == "payments-prod"
        assert ns["quota_tier"] == "standard"
        assert ns["network_policy"]["default_deny"] is True
        assert "rbac" in ns
        assert "payments-prod" in self.platform.namespaces

    def test_provision_namespace_quota_tiers(self):
        small = self.platform.provision_namespace("small-ns", "team-a", "small")
        large = self.platform.provision_namespace("large-ns", "team-b", "large")
        assert small["resource_quota"]["cpu"] == "2"
        assert large["resource_quota"]["cpu"] == "32"

    def test_provision_namespace_invalid_tier(self):
        with pytest.raises(ValueError, match="Unknown quota tier"):
            self.platform.provision_namespace("ns", "team", "xl")

    def test_get_upgrade_path(self):
        path = self.platform.get_upgrade_path("go-service", "1.0.0")
        assert "1.0.0" in path
        latest = self.platform.TEMPLATE_VERSIONS["go-service"]
        assert latest in path

    def test_get_upgrade_path_invalid_language(self):
        with pytest.raises(ValueError, match="Unknown language template"):
            self.platform.get_upgrade_path("cobol-service", "1.0.0")

    def test_check_golden_path_compliance_pass(self):
        service = self.platform.scaffold_service("compliant-svc", "go-service", "platform")
        result = self.platform.check_golden_path_compliance(service)
        assert result["compliant"] is True
        assert result["score"] == 1.0

    def test_check_golden_path_compliance_fail(self):
        result = self.platform.check_golden_path_compliance({"artifacts": {}, "team": "team", "language": "go-service"})
        assert result["compliant"] is False
        assert result["score"] < 1.0

    def test_otel_instrumentation_required_attributes(self):
        result = self.platform.scaffold_service("svc", "go-service", "platform")
        otel = result["artifacts"]["otel_instrumentation"]
        assert "service.name" in otel["required_attributes"]
        assert "team" in otel["required_attributes"]
        assert "environment" in otel["required_attributes"]


# ============================================================
# PulumiTerraformOrchestrator Tests
# ============================================================

class TestPulumiTerraformOrchestrator:

    def setup_method(self):
        self.orchestrator = PulumiTerraformOrchestrator()

    def test_create_pulumi_stack_aws(self):
        stack = self.orchestrator.create_pulumi_stack("prod", "myapp", "aws", {"region": "eu-west-1"})
        assert stack["stack_name"] == "prod"
        assert stack["cloud"] == "aws"
        assert "s3://" in stack["state_backend"]
        assert stack["runtime"] == "python"

    def test_create_pulumi_stack_gcp(self):
        stack = self.orchestrator.create_pulumi_stack("staging", "myapp", "gcp", {})
        assert "gs://" in stack["state_backend"]
        assert stack["secrets_provider"] == "gcpkms"

    def test_create_pulumi_stack_unsupported_cloud(self):
        with pytest.raises(ValueError, match="Unsupported cloud"):
            self.orchestrator.create_pulumi_stack("dev", "myapp", "digitalocean", {})

    def test_generate_terraform_hcl(self):
        hcl = self.orchestrator.generate_terraform_hcl("network-module", "aws", ["vpc", "subnet"])
        assert hcl["module_name"] == "network-module"
        assert "aws" in hcl["provider"]
        assert hcl["backend"]["type"] == "s3"
        assert "vpc_id" in hcl["outputs"]
        assert "subnet_id" in hcl["outputs"]

    def test_detect_drift_no_drift(self):
        state = {"vpc": {"cidr": "10.0.0.0/16"}}
        report = self.orchestrator.detect_drift("prod", state, state)
        assert report["drift_detected"] is False
        assert report["drifted_count"] == 0

    def test_detect_drift_with_drift(self):
        desired = {"vpc": {"cidr": "10.0.0.0/16"}}
        actual = {"vpc": {"cidr": "172.16.0.0/12"}}
        report = self.orchestrator.detect_drift("prod", desired, actual)
        assert report["drift_detected"] is True
        assert report["drifted_count"] == 1
        assert report["drifted_resources"][0]["resource"] == "vpc"

    def test_summarize_plan_diff_no_destroy(self):
        plan = {"add": ["aws_instance"], "change": ["aws_security_group"], "destroy": []}
        summary = self.orchestrator.summarize_plan_diff(plan)
        assert summary["summary"]["add"] == 1
        assert summary["summary"]["destroy"] == 0
        assert summary["risk_level"] == "low"
        assert summary["requires_approval"] is False

    def test_summarize_plan_diff_with_destroy(self):
        plan = {"add": [], "change": [], "destroy": ["aws_rds"]}
        summary = self.orchestrator.summarize_plan_diff(plan)
        assert summary["risk_level"] == "high"
        assert summary["requires_approval"] is True
        assert "aws_rds" in summary["destructive_resources"]

    def test_resolve_dependency_graph(self):
        resources = {
            "vpc": [],
            "subnet": ["vpc"],
            "eks": ["subnet"],
            "app": ["eks"],
        }
        order = self.orchestrator.resolve_dependency_graph(resources)
        assert order.index("vpc") < order.index("subnet")
        assert order.index("subnet") < order.index("eks")
        assert order.index("eks") < order.index("app")

    def test_resolve_dependency_graph_cycle(self):
        resources = {"a": ["b"], "b": ["a"]}
        with pytest.raises(ValueError, match="Circular dependency"):
            self.orchestrator.resolve_dependency_graph(resources)

    def test_export_stack_state(self):
        self.orchestrator.create_pulumi_stack("prod", "app", "aws", {})
        export = self.orchestrator.export_stack_state("prod")
        assert export["stack_name"] == "prod"
        assert "checksum" in export
        assert len(export["checksum"]) == 64  # SHA-256 hex

    def test_export_stack_not_found(self):
        with pytest.raises(KeyError):
            self.orchestrator.export_stack_state("nonexistent")


# ============================================================
# OpenTelemetryPlatform Tests
# ============================================================

class TestOpenTelemetryPlatform:

    def setup_method(self):
        self.otel = OpenTelemetryPlatform()

    def test_generate_collector_config_tail_based(self):
        config = self.otel.generate_collector_config(
            "main-collector", "honeycomb", "prometheus", "loki", "tail-based"
        )
        assert config["name"] == "main-collector"
        assert config["sampling_strategy"] == "tail-based"
        assert "traces" in config["pipelines"]
        assert "metrics" in config["pipelines"]
        assert "logs" in config["pipelines"]

    def test_generate_collector_config_always_on(self):
        config = self.otel.generate_collector_config(
            "dev-collector", "jaeger", "prometheus", "loki", "always-on"
        )
        assert config["processors"]["sampling"]["type"] == "always_on"

    def test_generate_collector_config_probabilistic(self):
        config = self.otel.generate_collector_config(
            "perf-collector", "otlp", "prometheus", "cloudwatch", "probabilistic"
        )
        assert config["processors"]["sampling"]["type"] == "probabilistic"
        assert config["processors"]["sampling"]["sampling_percentage"] == 10.0

    def test_generate_collector_config_invalid_strategy(self):
        with pytest.raises(ValueError, match="Invalid sampling strategy"):
            self.otel.generate_collector_config("c", "h", "p", "l", "random-sampling")

    def test_tail_based_sampling_has_policies(self):
        config = self.otel.generate_collector_config("c", "honeycomb", "prometheus", "loki", "tail-based")
        policies = config["processors"]["sampling"]["policies"]
        assert len(policies) >= 2

    def test_honeycomb_exporter_has_api_key(self):
        config = self.otel.generate_collector_config("c", "honeycomb", "prometheus", "loki")
        exporter = config["exporters"]["traces"]
        assert "HONEYCOMB_API_KEY" in exporter["headers"]["x-honeycomb-team"]

    def test_select_instrumentation_library_go(self):
        result = self.otel.select_instrumentation_library("order-svc", "go")
        assert result["auto_instrumentation_supported"] is True
        assert result["operator_injection"] is True
        assert "go.opentelemetry.io" in result["library"]["library"]

    def test_select_instrumentation_library_rust(self):
        result = self.otel.select_instrumentation_library("perf-svc", "rust")
        assert result["auto_instrumentation_supported"] is False
        assert result["manual_sdk_required"] is True

    def test_validate_trace_attributes_pass(self):
        trace = {
            "trace_id": "abc123",
            "attributes": {"service.name": "order-svc", "team": "payments", "environment": "production"},
        }
        result = self.otel.validate_trace_attributes(trace)
        assert result["compliant"] is True
        assert result["validation_result"] == "PASS"
        assert result["missing_attributes"] == []

    def test_validate_trace_attributes_fail_missing(self):
        trace = {
            "trace_id": "xyz",
            "attributes": {"service.name": "svc"},
        }
        result = self.otel.validate_trace_attributes(trace)
        assert result["compliant"] is False
        assert result["validation_result"] == "FAIL"
        assert "team" in result["missing_attributes"]
        assert "environment" in result["missing_attributes"]

    def test_collector_summary(self):
        self.otel.generate_collector_config("c1", "honeycomb", "prometheus", "loki")
        self.otel.generate_collector_config("c2", "jaeger", "prometheus", "cloudwatch", "always-on")
        summary = self.otel.get_collector_summary()
        assert summary["total_collectors"] == 2

    def test_instrumented_services_tracked(self):
        self.otel.select_instrumentation_library("svc-a", "python")
        self.otel.select_instrumentation_library("svc-b", "go")
        assert "svc-a" in self.otel.instrumented_services
        assert "svc-b" in self.otel.instrumented_services


# ============================================================
# DeveloperExperienceDashboard Tests
# ============================================================

class TestDeveloperExperienceDashboard:

    def setup_method(self):
        self.dashboard = DeveloperExperienceDashboard()

    def test_record_deployment(self):
        event = self.dashboard.record_deployment("order-svc", True, 4.5, "payments")
        assert event["service"] == "order-svc"
        assert event["success"] is True
        assert event["lead_time_hours"] == 4.5
        assert len(self.dashboard.deployments) == 1

    def test_calculate_dora_metrics_basic(self):
        for _ in range(30):
            self.dashboard.record_deployment("svc", True, 20.0, "team")
        metrics = self.dashboard.calculate_dora_metrics(30)
        assert metrics["deployment_frequency_per_day"] == 1.0
        assert metrics["total_deployments"] == 30
        assert metrics["change_failure_rate"] == 0.0

    def test_dora_performance_level_elite(self):
        for _ in range(60):
            self.dashboard.record_deployment("svc", True, 10.0, "team")
        self.dashboard.record_incident("svc", 0.5, True)
        metrics = self.dashboard.calculate_dora_metrics(30)
        assert metrics["performance_level"] in ("elite", "high")

    def test_change_failure_rate_calculation(self):
        self.dashboard.record_deployment("svc", True, 1.0, "team")
        self.dashboard.record_deployment("svc", False, 1.0, "team")
        metrics = self.dashboard.calculate_dora_metrics(30)
        assert metrics["change_failure_rate"] == pytest.approx(0.5)

    def test_record_adoption_event(self):
        event = self.dashboard.record_adoption_event("team-a", True, True, False)
        assert event["golden_path_compliant"] is True
        assert event["self_service"] is True

    def test_score_platform_adoption_high(self):
        for _ in range(10):
            self.dashboard.record_adoption_event("team-a", True, True, False)
        score = self.dashboard.score_platform_adoption()
        assert score["golden_path_compliance_rate"] == 1.0
        assert score["adoption_score"] > 80

    def test_score_platform_adoption_empty(self):
        score = self.dashboard.score_platform_adoption()
        assert score["total_events"] == 0
        assert score["adoption_score"] == 0.0

    def test_track_onboarding_time_on_target(self):
        result = self.dashboard.track_onboarding_time("alice", "platform", 3.0)
        assert result["on_target"] is True
        assert result["happiness_signal"] == "positive"

    def test_track_onboarding_time_off_target(self):
        result = self.dashboard.track_onboarding_time("bob", "legacy", 15.0)
        assert result["on_target"] is False
        assert result["happiness_signal"] == "negative"

    def test_categorize_support_ticket_deployment(self):
        result = self.dashboard.categorize_support_ticket("ArgoCD sync failing", "helm deploy not working")
        assert result["category"] == "deployment"

    def test_categorize_support_ticket_observability(self):
        result = self.dashboard.categorize_support_ticket("Missing metrics", "grafana dashboard shows no trace data")
        assert result["category"] == "observability"

    def test_categorize_support_ticket_onboarding_toil(self):
        result = self.dashboard.categorize_support_ticket("Onboarding a new service", "scaffold template help")
        assert result["toil_candidate"] is True

    def test_empty_metrics_no_error(self):
        metrics = self.dashboard.calculate_dora_metrics(30)
        assert metrics["total_deployments"] == 0
        assert metrics["deployment_frequency_per_day"] == 0.0


# ============================================================
# ArgoApplicationManager Tests
# ============================================================

class TestArgoApplicationManager:

    def setup_method(self):
        self.argo = ArgoApplicationManager()

    def test_generate_app_of_apps(self):
        app = self.argo.generate_app_of_apps("myplatform", ["svc-a", "svc-b"], ["prod-eu", "prod-us"])
        assert app["metadata"]["name"] == "myplatform-app-of-apps"
        assert app["total_services"] == 2
        assert "prod-eu" in app["target_clusters"]
        assert "myplatform-app-of-apps" in self.argo.applications

    def test_generate_app_of_apps_sync_policy(self):
        app = self.argo.generate_app_of_apps("platform", ["svc"], ["prod"])
        assert app["spec"]["syncPolicy"]["automated"]["prune"] is True
        assert app["spec"]["syncPolicy"]["automated"]["selfHeal"] is True

    def test_generate_application_set(self):
        app_set = self.argo.generate_application_set("microservices", ["api", "worker", "scheduler"], ["staging", "prod"])
        assert app_set["kind"] == "ApplicationSet"
        assert app_set["total_applications"] == 6  # 3 services × 2 environments

    def test_application_set_has_matrix_generator(self):
        app_set = self.argo.generate_application_set("fleet", ["svc"], ["prod"])
        generators = app_set["spec"]["generators"]
        assert len(generators) == 1
        assert "matrix" in generators[0]

    def test_configure_canary_rollout(self):
        rollout = self.argo.configure_canary_rollout("order-svc", 10, ["error_rate", "latency_p99"])
        assert rollout["service"] == "order-svc"
        assert rollout["initial_canary_weight"] == 10
        assert len(rollout["spec"]["strategy"]["canary"]["steps"]) > 0

    def test_canary_rollout_analysis_templates(self):
        rollout = self.argo.configure_canary_rollout("svc", 5, ["error_rate", "success_rate"])
        templates = rollout["spec"]["analysis_templates"]
        assert len(templates) == 2
        assert all("query" in t for t in templates)

    def test_canary_rollout_invalid_weight(self):
        with pytest.raises(ValueError, match="Canary weight"):
            self.argo.configure_canary_rollout("svc", 0, [])

    def test_canary_rollout_invalid_weight_too_high(self):
        with pytest.raises(ValueError, match="Canary weight"):
            self.argo.configure_canary_rollout("svc", 51, [])

    def test_build_multi_cluster_matrix(self):
        matrix = self.argo.build_multi_cluster_matrix(["api", "worker"], ["prod-eu", "prod-us"])
        assert matrix["total_deployments"] == 4
        assert "prod-eu" in matrix["matrix"]
        assert "api" in matrix["matrix"]["prod-eu"]

    def test_generate_health_check_template(self):
        template = self.argo.generate_health_check_template("order-svc", "/health")
        assert template["service"] == "order-svc"
        assert "/health" in template["health_check"]["endpoint"]
        assert template["automated_pruning"] is True

    def test_get_sync_wave_order(self):
        resources = ["platform-operator", "services-api", "ingress-nginx", "monitoring-stack"]
        ordered = self.argo.get_sync_wave_order(resources)
        waves = [w for w, _ in ordered]
        assert waves == sorted(waves)

    def test_rollout_analyses_tracked(self):
        self.argo.configure_canary_rollout("svc-a", 10, ["error_rate"])
        self.argo.configure_canary_rollout("svc-b", 20, ["success_rate"])
        assert len(self.argo.rollout_analyses) == 2
