"""
Focused — Staff Platform Engineer POC
Internal Developer Platform: Paved-Road Engineering

Demonstrates:
- PavedRoadPlatform: Golden path template engine with service scaffolding
- PulumiTerraformOrchestrator: Multi-IaC manager (Pulumi + Terraform)
- OpenTelemetryPlatform: OTel collector config generator and instrumentation
- DeveloperExperienceDashboard: DORA metrics and platform adoption tracking
- ArgoApplicationManager: App-of-Apps pattern and progressive delivery
"""

import json
import hashlib
from datetime import datetime, timezone
from typing import Any


# ---------------------------------------------------------------------------
# PavedRoadPlatform — Golden path template engine
# ---------------------------------------------------------------------------

class PavedRoadPlatform:
    """
    Paved-road platform: golden path templates for service scaffolding.
    Provides pre-configured Dockerfile, Helm chart, GitHub Actions workflow,
    and OpenTelemetry instrumentation. Manages namespace provisioning, RBAC,
    NetworkPolicy, resource quotas, and template versioning.
    """

    TEMPLATE_VERSIONS = {
        "go-service": "1.4.0",
        "python-service": "1.3.2",
        "node-service": "1.2.1",
        "java-service": "1.1.0",
    }

    def __init__(self):
        self.templates: dict[str, dict] = {}
        self.namespaces: dict[str, dict] = {}
        self.upgrade_paths: dict[str, list[str]] = {}
        self._init_default_templates()

    def _init_default_templates(self):
        for lang, version in self.TEMPLATE_VERSIONS.items():
            self.templates[lang] = {
                "version": version,
                "language": lang,
                "created_at": datetime(2025, 1, 1, tzinfo=timezone.utc).isoformat(),
            }
            self.upgrade_paths[lang] = self._build_upgrade_path(version)

    def _build_upgrade_path(self, version: str) -> list[str]:
        major, minor, patch = (int(x) for x in version.split("."))
        path = []
        for m in range(0, minor + 1):
            for p in range(0, patch + 1):
                v = f"{major}.{m}.{p}"
                if v not in path:
                    path.append(v)
        return path

    def scaffold_service(self, service_name: str, language: str, team: str) -> dict:
        """Generate a golden-path service scaffold."""
        if language not in self.TEMPLATE_VERSIONS:
            raise ValueError(f"Unsupported language: {language}. Supported: {list(self.TEMPLATE_VERSIONS)}")
        version = self.TEMPLATE_VERSIONS[language]
        dockerfile = self._generate_dockerfile(language, service_name)
        helm_chart = self._generate_helm_chart(service_name, team)
        github_workflow = self._generate_github_workflow(service_name, language)
        otel_config = self._generate_otel_instrumentation(service_name, team, language)
        return {
            "service_name": service_name,
            "language": language,
            "template_version": version,
            "team": team,
            "artifacts": {
                "Dockerfile": dockerfile,
                "helm_chart": helm_chart,
                "github_workflow": github_workflow,
                "otel_instrumentation": otel_config,
            },
            "golden_path_compliant": True,
            "scaffolded_at": datetime.now(timezone.utc).isoformat(),
        }

    def _generate_dockerfile(self, language: str, service_name: str) -> dict:
        base_images = {
            "go-service": "golang:1.22-alpine AS builder",
            "python-service": "python:3.12-slim",
            "node-service": "node:20-alpine",
            "java-service": "eclipse-temurin:21-jre-alpine",
        }
        return {
            "base_image": base_images.get(language, "alpine:3.19"),
            "service": service_name,
            "non_root_user": True,
            "health_check": f"HEALTHCHECK CMD wget -qO- http://localhost:8080/health || exit 1",
            "security_scan_required": True,
        }

    def _generate_helm_chart(self, service_name: str, team: str) -> dict:
        return {
            "chart_name": service_name,
            "chart_version": "0.1.0",
            "values": {
                "replicaCount": 2,
                "image": {"pullPolicy": "IfNotPresent"},
                "resources": {
                    "requests": {"cpu": "100m", "memory": "128Mi"},
                    "limits": {"cpu": "500m", "memory": "512Mi"},
                },
                "labels": {"team": team, "golden-path": "true"},
                "podDisruptionBudget": {"minAvailable": 1},
                "serviceAccount": {"create": True, "name": f"{service_name}-sa"},
            },
            "network_policy": "default-deny",
        }

    def _generate_github_workflow(self, service_name: str, language: str) -> dict:
        return {
            "name": f"CI/CD — {service_name}",
            "triggers": ["push", "pull_request"],
            "jobs": {
                "build": {
                    "steps": ["checkout", "setup-language", "lint", "test", "security-scan"],
                },
                "deploy": {
                    "steps": ["helm-deploy", "argocd-sync", "smoke-test"],
                    "environment": "production",
                    "requires": "build",
                },
            },
            "otel_instrumented": True,
        }

    def _generate_otel_instrumentation(self, service_name: str, team: str, language: str) -> dict:
        return {
            "service_name": service_name,
            "required_attributes": {
                "service.name": service_name,
                "team": team,
                "environment": "production",
            },
            "auto_instrumentation": language in ("go-service", "python-service", "node-service"),
            "exporter": "otlp-grpc",
            "endpoint": "otel-collector.platform.svc.cluster.local:4317",
        }

    def provision_namespace(self, namespace: str, team: str, quota_tier: str = "standard") -> dict:
        """Provision a Kubernetes namespace with RBAC, NetworkPolicy, and resource quotas."""
        quota_profiles = {
            "small": {"cpu": "2", "memory": "4Gi", "pods": "10"},
            "standard": {"cpu": "8", "memory": "16Gi", "pods": "50"},
            "large": {"cpu": "32", "memory": "64Gi", "pods": "200"},
        }
        if quota_tier not in quota_profiles:
            raise ValueError(f"Unknown quota tier: {quota_tier}")
        quota = quota_profiles[quota_tier]
        ns = {
            "namespace": namespace,
            "team": team,
            "quota_tier": quota_tier,
            "resource_quota": quota,
            "rbac": {
                "role": f"{namespace}-developer",
                "binding": f"{team}-{namespace}-binding",
                "service_account": f"{namespace}-default-sa",
            },
            "network_policy": {
                "default_deny": True,
                "allowed_ingress": ["platform-system", "monitoring"],
            },
            "labels": {"team": team, "managed-by": "platform"},
            "provisioned_at": datetime.now(timezone.utc).isoformat(),
        }
        self.namespaces[namespace] = ns
        return ns

    def get_upgrade_path(self, language: str, from_version: str) -> list[str]:
        """Return the upgrade path from a given version to the latest."""
        if language not in self.upgrade_paths:
            raise ValueError(f"Unknown language template: {language}")
        full_path = self.upgrade_paths[language]
        try:
            idx = full_path.index(from_version)
            return full_path[idx:]
        except ValueError:
            return full_path

    def check_golden_path_compliance(self, service_config: dict) -> dict:
        """Validate a service configuration against golden-path requirements."""
        checks = {
            "has_dockerfile": "Dockerfile" in service_config.get("artifacts", {}),
            "has_helm_chart": "helm_chart" in service_config.get("artifacts", {}),
            "has_github_workflow": "github_workflow" in service_config.get("artifacts", {}),
            "has_otel_instrumentation": "otel_instrumentation" in service_config.get("artifacts", {}),
            "team_label_set": bool(service_config.get("team")),
            "valid_language": service_config.get("language") in self.TEMPLATE_VERSIONS,
        }
        compliant = all(checks.values())
        return {"compliant": compliant, "checks": checks, "score": sum(checks.values()) / len(checks)}


# ---------------------------------------------------------------------------
# PulumiTerraformOrchestrator — Multi-IaC manager
# ---------------------------------------------------------------------------

class PulumiTerraformOrchestrator:
    """
    Multi-IaC orchestrator supporting both Pulumi Python stacks and Terraform HCL.
    Manages state backends, drift detection, plan diff summarization,
    and dependency graph resolution.
    """

    def __init__(self):
        self.stacks: dict[str, dict] = {}
        self.terraform_configs: dict[str, dict] = {}
        self.drift_reports: list[dict] = []

    def create_pulumi_stack(self, stack_name: str, project: str, cloud: str, config: dict) -> dict:
        """Create and configure a Pulumi stack."""
        supported_clouds = ("aws", "gcp", "azure")
        if cloud not in supported_clouds:
            raise ValueError(f"Unsupported cloud: {cloud}. Supported: {supported_clouds}")
        state_backends = {
            "aws": "s3://platform-pulumi-state/{project}/{stack_name}",
            "gcp": "gs://platform-pulumi-state/{project}/{stack_name}",
            "azure": "azblob://platform-pulumi-state/{project}/{stack_name}",
        }
        stack = {
            "stack_name": stack_name,
            "project": project,
            "cloud": cloud,
            "runtime": "python",
            "state_backend": state_backends[cloud].format(project=project, stack_name=stack_name),
            "config": config,
            "secrets_provider": "awskms" if cloud == "aws" else "gcpkms" if cloud == "gcp" else "azurekeyvault",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "last_deployed": None,
            "resources": [],
        }
        self.stacks[stack_name] = stack
        return stack

    def generate_terraform_hcl(self, module_name: str, cloud: str, resources: list[str]) -> dict:
        """Generate a Terraform HCL module configuration."""
        provider_versions = {
            "aws": "~> 5.0",
            "gcp": "~> 5.0",
            "azure": "~> 3.0",
        }
        hcl = {
            "module_name": module_name,
            "terraform_version": ">= 1.7.0",
            "provider": {
                cloud: {"version": provider_versions.get(cloud, "~> 1.0")}
            },
            "backend": {
                "type": "s3" if cloud == "aws" else "gcs" if cloud == "gcp" else "azurerm",
                "config": {
                    "bucket": f"platform-tf-state-{cloud}",
                    "key": f"{module_name}/terraform.tfstate",
                    "encrypt": True,
                },
            },
            "resources": resources,
            "outputs": [f"{r}_id" for r in resources],
            "variables": {f"{r}_config": {"type": "object", "description": f"Config for {r}"} for r in resources},
        }
        self.terraform_configs[module_name] = hcl
        return hcl

    def detect_drift(self, stack_name: str, desired_state: dict, actual_state: dict) -> dict:
        """Compare desired vs actual state and report drift."""
        drifted_resources = []
        for resource, desired_attrs in desired_state.items():
            actual_attrs = actual_state.get(resource, {})
            if desired_attrs != actual_attrs:
                changes = {}
                all_keys = set(desired_attrs) | set(actual_attrs)
                for k in all_keys:
                    if desired_attrs.get(k) != actual_attrs.get(k):
                        changes[k] = {
                            "desired": desired_attrs.get(k),
                            "actual": actual_attrs.get(k),
                        }
                drifted_resources.append({"resource": resource, "changes": changes})
        report = {
            "stack_name": stack_name,
            "drift_detected": len(drifted_resources) > 0,
            "drifted_count": len(drifted_resources),
            "drifted_resources": drifted_resources,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
        self.drift_reports.append(report)
        return report

    def summarize_plan_diff(self, plan: dict) -> dict:
        """Parse and summarize a Terraform/Pulumi plan diff."""
        add = plan.get("add", [])
        change = plan.get("change", [])
        destroy = plan.get("destroy", [])
        risk_level = "low"
        if destroy:
            risk_level = "high"
        elif len(change) > 5:
            risk_level = "medium"
        return {
            "summary": {
                "add": len(add),
                "change": len(change),
                "destroy": len(destroy),
                "total_changes": len(add) + len(change) + len(destroy),
            },
            "risk_level": risk_level,
            "destructive_resources": destroy,
            "requires_approval": risk_level in ("high", "medium"),
            "estimated_cost_delta": self._estimate_cost(add, destroy),
        }

    def _estimate_cost(self, add: list, destroy: list) -> str:
        cost_map = {"aws_instance": 50, "aws_rds": 120, "gcp_compute": 40, "azure_vm": 60}
        add_cost = sum(cost_map.get(r, 10) for r in add)
        save_cost = sum(cost_map.get(r, 10) for r in destroy)
        delta = add_cost - save_cost
        sign = "+" if delta >= 0 else "-"
        return f"{sign}${abs(delta)}/month"

    def resolve_dependency_graph(self, resources: dict[str, list[str]]) -> list[str]:
        """Topological sort of resource dependencies (Kahn's algorithm).

        resources maps each node to the list of nodes it depends on (must come before it).
        Returns nodes in dependency-first order (dependencies before dependents).
        """
        # in_degree = number of prerequisites each node has
        in_degree: dict[str, int] = {r: 0 for r in resources}
        for node, deps in resources.items():
            in_degree[node] = len([d for d in deps if d in in_degree])

        # Build reverse adjacency: dependency -> list of nodes that depend on it
        dependents: dict[str, list[str]] = {r: [] for r in resources}
        for node, deps in resources.items():
            for dep in deps:
                if dep in dependents:
                    dependents[dep].append(node)

        # Start with nodes that have no dependencies
        queue = [r for r, deg in in_degree.items() if deg == 0]
        order = []
        while queue:
            node = queue.pop(0)
            order.append(node)
            for dependent in dependents.get(node, []):
                in_degree[dependent] -= 1
                if in_degree[dependent] == 0:
                    queue.append(dependent)
        if len(order) != len(resources):
            raise ValueError("Circular dependency detected in resource graph")
        return order

    def export_stack_state(self, stack_name: str) -> dict:
        """Export stack state for backup or migration."""
        if stack_name not in self.stacks:
            raise KeyError(f"Stack '{stack_name}' not found")
        state = self.stacks[stack_name]
        checksum = hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()
        return {
            "stack_name": stack_name,
            "state": state,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "checksum": checksum,
            "format_version": "2.0",
        }


# ---------------------------------------------------------------------------
# OpenTelemetryPlatform — OTel collector config generator
# ---------------------------------------------------------------------------

class OpenTelemetryPlatform:
    """
    OpenTelemetry platform: generates Collector configurations, selects
    auto-instrumentation libraries, validates trace attribute conventions,
    and manages sampling strategies.
    """

    SAMPLING_STRATEGIES = ("always-on", "probabilistic", "tail-based")

    AUTO_INSTRUMENTATION_SUPPORT = {
        "go": True,
        "python": True,
        "node": True,
        "java": True,
        "rust": False,
    }

    REQUIRED_ATTRIBUTES = ("service.name", "team", "environment")

    def __init__(self):
        self.collector_configs: dict[str, dict] = {}
        self.instrumented_services: dict[str, dict] = {}

    def generate_collector_config(
        self,
        name: str,
        traces_backend: str,
        metrics_backend: str,
        logs_backend: str,
        sampling_strategy: str = "tail-based",
    ) -> dict:
        """Generate an OTel Collector configuration for the given backends."""
        if sampling_strategy not in self.SAMPLING_STRATEGIES:
            raise ValueError(f"Invalid sampling strategy: {sampling_strategy}. Use one of: {self.SAMPLING_STRATEGIES}")
        config = {
            "name": name,
            "receivers": {
                "otlp": {
                    "protocols": {
                        "grpc": {"endpoint": "0.0.0.0:4317"},
                        "http": {"endpoint": "0.0.0.0:4318"},
                    }
                },
                "prometheus": {"config": {"scrape_interval": "30s"}},
                "filelog": {"include": ["/var/log/**/*.log"]},
            },
            "processors": {
                "batch": {"timeout": "1s", "send_batch_size": 1024},
                "memory_limiter": {"limit_mib": 512, "spike_limit_mib": 128},
                "resource": {"attributes": [{"key": "collector.name", "value": name, "action": "upsert"}]},
                "sampling": self._sampling_config(sampling_strategy),
            },
            "exporters": {
                "traces": self._traces_exporter(traces_backend),
                "metrics": self._metrics_exporter(metrics_backend),
                "logs": self._logs_exporter(logs_backend),
            },
            "pipelines": {
                "traces": {"receivers": ["otlp"], "processors": ["memory_limiter", "batch", "sampling"], "exporters": [traces_backend]},
                "metrics": {"receivers": ["otlp", "prometheus"], "processors": ["memory_limiter", "batch"], "exporters": [metrics_backend]},
                "logs": {"receivers": ["otlp", "filelog"], "processors": ["memory_limiter", "batch"], "exporters": [logs_backend]},
            },
            "sampling_strategy": sampling_strategy,
        }
        self.collector_configs[name] = config
        return config

    def _sampling_config(self, strategy: str) -> dict:
        if strategy == "always-on":
            return {"type": "always_on"}
        elif strategy == "probabilistic":
            return {"type": "probabilistic", "sampling_percentage": 10.0}
        else:  # tail-based
            return {
                "type": "tail_sampling",
                "decision_wait": "10s",
                "policies": [
                    {"name": "error-policy", "type": "status_code", "status_code": {"status_codes": ["ERROR"]}},
                    {"name": "latency-policy", "type": "latency", "latency": {"threshold_ms": 500}},
                    {"name": "probabilistic-policy", "type": "probabilistic", "probabilistic": {"sampling_percentage": 5}},
                ],
            }

    def _traces_exporter(self, backend: str) -> dict:
        exporters = {
            "honeycomb": {"endpoint": "api.honeycomb.io:443", "headers": {"x-honeycomb-team": "${HONEYCOMB_API_KEY}"}},
            "jaeger": {"endpoint": "jaeger-collector.observability.svc.cluster.local:14250"},
            "otlp": {"endpoint": "https://otlp.example.com:4317"},
        }
        return exporters.get(backend, {"endpoint": f"https://{backend}.example.com"})

    def _metrics_exporter(self, backend: str) -> dict:
        exporters = {
            "prometheus": {"endpoint": "0.0.0.0:8889"},
            "prometheus_remote_write": {"endpoint": "http://prometheus.monitoring.svc.cluster.local:9090/api/v1/write"},
            "googlecloud": {"project": "${GCP_PROJECT_ID}"},
        }
        return exporters.get(backend, {"endpoint": f"https://{backend}.example.com"})

    def _logs_exporter(self, backend: str) -> dict:
        exporters = {
            "loki": {"endpoint": "http://loki.monitoring.svc.cluster.local:3100/loki/api/v1/push"},
            "cloudwatch": {"log_group_name": "/platform/services"},
            "stackdriver": {"project": "${GCP_PROJECT_ID}"},
        }
        return exporters.get(backend, {"endpoint": f"https://{backend}.example.com"})

    def select_instrumentation_library(self, service_name: str, language: str) -> dict:
        """Select and configure the appropriate auto-instrumentation library."""
        lang_key = language.lower().rstrip("-service")
        supported = self.AUTO_INSTRUMENTATION_SUPPORT.get(lang_key, False)
        library_map = {
            "go": {"library": "go.opentelemetry.io/otel", "version": "1.24.0", "auto_instrumentation_operator": True},
            "python": {"library": "opentelemetry-distro", "version": "0.45b0", "auto_instrumentation_operator": True},
            "node": {"library": "@opentelemetry/auto-instrumentations-node", "version": "0.47.0", "auto_instrumentation_operator": True},
            "java": {"library": "opentelemetry-javaagent", "version": "2.2.0", "auto_instrumentation_operator": True},
            "rust": {"library": "opentelemetry", "version": "0.22.0", "auto_instrumentation_operator": False},
        }
        config = library_map.get(lang_key, {"library": "opentelemetry-sdk", "version": "latest", "auto_instrumentation_operator": False})
        result = {
            "service": service_name,
            "language": language,
            "auto_instrumentation_supported": supported,
            "library": config,
            "operator_injection": supported,
            "manual_sdk_required": not supported,
        }
        self.instrumented_services[service_name] = result
        return result

    def validate_trace_attributes(self, trace: dict) -> dict:
        """Validate that a trace contains required semantic convention attributes."""
        attributes = trace.get("attributes", {})
        missing = [attr for attr in self.REQUIRED_ATTRIBUTES if attr not in attributes]
        compliant = len(missing) == 0
        return {
            "trace_id": trace.get("trace_id", "unknown"),
            "compliant": compliant,
            "missing_attributes": missing,
            "present_attributes": [a for a in self.REQUIRED_ATTRIBUTES if a in attributes],
            "validation_result": "PASS" if compliant else "FAIL",
        }

    def get_collector_summary(self) -> dict:
        """Return a summary of all configured collectors."""
        return {
            "total_collectors": len(self.collector_configs),
            "collectors": [
                {
                    "name": name,
                    "sampling_strategy": cfg["sampling_strategy"],
                    "pipelines": list(cfg["pipelines"].keys()),
                }
                for name, cfg in self.collector_configs.items()
            ],
            "total_instrumented_services": len(self.instrumented_services),
        }


# ---------------------------------------------------------------------------
# DeveloperExperienceDashboard — DORA metrics and platform adoption
# ---------------------------------------------------------------------------

class DeveloperExperienceDashboard:
    """
    Developer experience tracking: DORA metrics, platform adoption scoring,
    and developer happiness proxies (onboarding time, support ticket categorization).
    """

    DORA_THRESHOLDS = {
        "deployment_frequency": {"elite": 1.0, "high": 1 / 7, "medium": 1 / 30},
        "lead_time_hours": {"elite": 24, "high": 168, "medium": 720},
        "change_failure_rate": {"elite": 0.05, "high": 0.10, "medium": 0.15},
        "mttr_hours": {"elite": 1, "high": 24, "medium": 168},
    }

    def __init__(self):
        self.deployments: list[dict] = []
        self.incidents: list[dict] = []
        self.adoption_events: list[dict] = []
        self.support_tickets: list[dict] = []

    def record_deployment(self, service: str, success: bool, lead_time_hours: float, team: str) -> dict:
        """Record a deployment event."""
        event = {
            "service": service,
            "team": team,
            "success": success,
            "lead_time_hours": lead_time_hours,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        self.deployments.append(event)
        return event

    def record_incident(self, service: str, duration_hours: float, caused_by_change: bool) -> dict:
        """Record an incident event."""
        event = {
            "service": service,
            "duration_hours": duration_hours,
            "caused_by_change": caused_by_change,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        self.incidents.append(event)
        return event

    def calculate_dora_metrics(self, window_days: int = 30) -> dict:
        """Calculate DORA metrics for the given time window."""
        total = len(self.deployments)
        failed = sum(1 for d in self.deployments if not d["success"])
        cf_rate = failed / total if total > 0 else 0.0
        deployment_freq = total / window_days if window_days > 0 else 0.0
        avg_lead = (sum(d["lead_time_hours"] for d in self.deployments) / total) if total > 0 else 0.0
        change_incidents = [i for i in self.incidents if i["caused_by_change"]]
        avg_mttr = (sum(i["duration_hours"] for i in change_incidents) / len(change_incidents)) if change_incidents else 0.0
        metrics = {
            "deployment_frequency_per_day": round(deployment_freq, 4),
            "lead_time_for_changes_hours": round(avg_lead, 2),
            "change_failure_rate": round(cf_rate, 4),
            "mttr_hours": round(avg_mttr, 2),
            "window_days": window_days,
            "total_deployments": total,
            "total_incidents": len(self.incidents),
        }
        metrics["performance_level"] = self._classify_dora(metrics)
        return metrics

    def _classify_dora(self, metrics: dict) -> str:
        t = self.DORA_THRESHOLDS
        if (metrics["deployment_frequency_per_day"] >= t["deployment_frequency"]["elite"]
                and metrics["lead_time_for_changes_hours"] <= t["lead_time_hours"]["elite"]
                and metrics["change_failure_rate"] <= t["change_failure_rate"]["elite"]
                and metrics["mttr_hours"] <= t["mttr_hours"]["elite"]):
            return "elite"
        elif (metrics["deployment_frequency_per_day"] >= t["deployment_frequency"]["high"]
              and metrics["lead_time_for_changes_hours"] <= t["lead_time_hours"]["high"]
              and metrics["change_failure_rate"] <= t["change_failure_rate"]["high"]
              and metrics["mttr_hours"] <= t["mttr_hours"]["high"]):
            return "high"
        elif (metrics["deployment_frequency_per_day"] >= t["deployment_frequency"]["medium"]
              and metrics["lead_time_for_changes_hours"] <= t["lead_time_hours"]["medium"]):
            return "medium"
        return "low"

    def score_platform_adoption(self) -> dict:
        """Score overall platform adoption across teams."""
        total = len(self.adoption_events)
        golden_path = sum(1 for e in self.adoption_events if e.get("golden_path_compliant"))
        self_service = sum(1 for e in self.adoption_events if e.get("self_service"))
        escalations = sum(1 for e in self.adoption_events if e.get("escalated"))
        if total == 0:
            return {
                "total_events": 0,
                "golden_path_compliance_rate": 0.0,
                "self_service_usage_rate": 0.0,
                "escalation_rate": 0.0,
                "adoption_score": 0.0,
                "grade": "D",
            }
        gp_rate = golden_path / total
        ss_rate = self_service / total
        esc_rate = escalations / total
        score = (gp_rate * 0.4 + ss_rate * 0.4 + (1 - esc_rate) * 0.2) * 100
        return {
            "total_events": total,
            "golden_path_compliance_rate": round(gp_rate, 4),
            "self_service_usage_rate": round(ss_rate, 4),
            "escalation_rate": round(esc_rate, 4),
            "adoption_score": round(score, 2),
            "grade": "A" if score >= 90 else "B" if score >= 75 else "C" if score >= 60 else "D",
        }

    def record_adoption_event(self, team: str, golden_path_compliant: bool, self_service: bool, escalated: bool) -> dict:
        """Record a platform adoption event."""
        event = {
            "team": team,
            "golden_path_compliant": golden_path_compliant,
            "self_service": self_service,
            "escalated": escalated,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        self.adoption_events.append(event)
        return event

    def track_onboarding_time(self, developer: str, team: str, days_to_first_deploy: float) -> dict:
        """Track developer onboarding happiness proxy."""
        target_days = 5.0
        on_target = days_to_first_deploy <= target_days
        ticket = {
            "developer": developer,
            "team": team,
            "days_to_first_deploy": days_to_first_deploy,
            "target_days": target_days,
            "on_target": on_target,
            "happiness_signal": "positive" if on_target else "negative",
        }
        self.support_tickets.append(ticket)
        return ticket

    def categorize_support_ticket(self, title: str, description: str) -> dict:
        """Categorize a support ticket by platform area."""
        keywords = {
            "access": ["rbac", "permission", "access denied", "unauthorized"],
            "deployment": ["deploy", "helm", "argocd", "pipeline", "ci/cd"],
            "observability": ["metric", "trace", "log", "alert", "dashboard"],
            "infrastructure": ["terraform", "pulumi", "cluster", "node", "quota"],
            "onboarding": ["onboard", "first", "new service", "scaffold", "template"],
        }
        text = (title + " " + description).lower()
        for category, kws in keywords.items():
            if any(kw in text for kw in kws):
                return {"category": category, "title": title, "toil_candidate": category in ("access", "onboarding")}
        return {"category": "other", "title": title, "toil_candidate": False}


# ---------------------------------------------------------------------------
# ArgoApplicationManager — App-of-Apps and progressive delivery
# ---------------------------------------------------------------------------

class ArgoApplicationManager:
    """
    ArgoCD application management: App-of-Apps pattern, ApplicationSets,
    progressive delivery with canary analysis, multi-cluster deployments,
    sync wave ordering, and health check templates.
    """

    SYNC_WAVE_ORDER = ["infrastructure", "platform", "services", "ingress", "monitoring"]

    def __init__(self):
        self.applications: dict[str, dict] = {}
        self.application_sets: dict[str, dict] = {}
        self.rollout_analyses: list[dict] = []

    def generate_app_of_apps(self, platform_name: str, services: list[str], clusters: list[str]) -> dict:
        """Generate an App-of-Apps ArgoCD manifest."""
        app = {
            "apiVersion": "argoproj.io/v1alpha1",
            "kind": "Application",
            "metadata": {
                "name": f"{platform_name}-app-of-apps",
                "namespace": "argocd",
                "finalizers": ["resources-finalizer.argocd.argoproj.io"],
            },
            "spec": {
                "project": platform_name,
                "source": {
                    "repoURL": f"https://github.com/platform/{platform_name}-config",
                    "targetRevision": "HEAD",
                    "path": "apps",
                },
                "destination": {"server": "https://kubernetes.default.svc", "namespace": "argocd"},
                "syncPolicy": {
                    "automated": {"prune": True, "selfHeal": True},
                    "syncOptions": ["CreateNamespace=true"],
                },
            },
            "child_applications": services,
            "target_clusters": clusters,
            "total_services": len(services),
        }
        self.applications[f"{platform_name}-app-of-apps"] = app
        return app

    def generate_application_set(self, name: str, services: list[str], environments: list[str]) -> dict:
        """Generate an ArgoCD ApplicationSet for a fleet of microservices."""
        app_set = {
            "apiVersion": "argoproj.io/v1alpha1",
            "kind": "ApplicationSet",
            "metadata": {"name": name, "namespace": "argocd"},
            "spec": {
                "generators": [
                    {
                        "matrix": {
                            "generators": [
                                {"list": {"elements": [{"service": s} for s in services]}},
                                {"list": {"elements": [{"environment": e} for e in environments]}},
                            ]
                        }
                    }
                ],
                "template": {
                    "metadata": {"name": "{{service}}-{{environment}}"},
                    "spec": {
                        "project": name,
                        "source": {
                            "repoURL": "https://github.com/platform/services-config",
                            "targetRevision": "HEAD",
                            "path": "services/{{service}}/{{environment}}",
                        },
                        "destination": {"server": "https://kubernetes.default.svc", "namespace": "{{service}}-{{environment}}"},
                        "syncPolicy": {"automated": {"prune": True, "selfHeal": True}},
                    },
                },
            },
            "total_applications": len(services) * len(environments),
        }
        self.application_sets[name] = app_set
        return app_set

    def configure_canary_rollout(self, service: str, canary_weight: int, analysis_metrics: list[str]) -> dict:
        """Configure an Argo Rollouts progressive delivery canary strategy."""
        if not 0 < canary_weight <= 50:
            raise ValueError(f"Canary weight must be between 1 and 50, got: {canary_weight}")
        rollout = {
            "apiVersion": "argoproj.io/v1alpha1",
            "kind": "Rollout",
            "metadata": {"name": service},
            "spec": {
                "strategy": {
                    "canary": {
                        "steps": [
                            {"setWeight": canary_weight},
                            {"pause": {"duration": "5m"}},
                            {"analysis": {"templates": [{"templateName": f"{service}-analysis"}]}},
                            {"setWeight": 50},
                            {"pause": {"duration": "10m"}},
                            {"setWeight": 100},
                        ],
                        "analysis": {
                            "templates": [{"templateName": f"{service}-analysis"}],
                            "args": [{"name": "service-name", "value": service}],
                        },
                    }
                },
                "analysis_templates": self._build_analysis_templates(service, analysis_metrics),
            },
            "service": service,
            "initial_canary_weight": canary_weight,
        }
        self.rollout_analyses.append({"service": service, "config": rollout})
        return rollout

    def _build_analysis_templates(self, service: str, metrics: list[str]) -> list[dict]:
        metric_queries = {
            "error_rate": f'sum(rate(http_requests_total{{service="{service}",status=~"5.."}}[5m])) / sum(rate(http_requests_total{{service="{service}"}}[5m]))',
            "latency_p99": f'histogram_quantile(0.99, sum(rate(http_request_duration_seconds_bucket{{service="{service}"}}[5m])) by (le))',
            "success_rate": f'sum(rate(http_requests_total{{service="{service}",status=~"2.."}}[5m])) / sum(rate(http_requests_total{{service="{service}"}}[5m]))',
        }
        templates = []
        for metric in metrics:
            if metric in metric_queries:
                templates.append({
                    "name": f"{service}-{metric}",
                    "metric": metric,
                    "query": metric_queries[metric],
                    "successCondition": "result[0] < 0.01" if "error" in metric else "result[0] > 0.99",
                    "failureLimit": 3,
                    "interval": "1m",
                })
        return templates

    def build_multi_cluster_matrix(self, services: list[str], clusters: list[str]) -> dict:
        """Build a deployment matrix across multiple clusters."""
        matrix = {}
        for cluster in clusters:
            matrix[cluster] = {}
            for service in services:
                matrix[cluster][service] = {
                    "status": "pending",
                    "cluster": cluster,
                    "service": service,
                    "sync_wave": self._assign_sync_wave(service),
                }
        return {
            "clusters": clusters,
            "services": services,
            "matrix": matrix,
            "total_deployments": len(clusters) * len(services),
        }

    def _assign_sync_wave(self, service: str) -> int:
        for i, wave_category in enumerate(self.SYNC_WAVE_ORDER):
            if wave_category in service.lower():
                return i
        return len(self.SYNC_WAVE_ORDER) - 2  # default to services wave

    def generate_health_check_template(self, service: str, health_path: str = "/health") -> dict:
        """Generate an ArgoCD health check template for a service."""
        return {
            "service": service,
            "health_check": {
                "lua_script": f"""
local response = http.get("http://{service}.default.svc.cluster.local:8080{health_path}")
if response.status == 200 then
  return {{status="Healthy", message="Service is healthy"}}
else
  return {{status="Degraded", message="Health check failed: " .. response.status}}
end
""",
                "endpoint": health_path,
                "timeout_seconds": 10,
            },
            "automated_pruning": True,
            "prune_propagation_policy": "foreground",
        }

    def get_sync_wave_order(self, resources: list[str]) -> list[tuple[int, str]]:
        """Return resources ordered by sync wave."""
        ordered = [(self._assign_sync_wave(r), r) for r in resources]
        return sorted(ordered, key=lambda x: x[0])
