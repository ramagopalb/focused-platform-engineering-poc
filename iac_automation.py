"""
IaC automation: Terraform plan parser, drift detector, compliance policy
evaluator, and cost estimator for multi-cloud infrastructure.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Any
import hashlib
import time


# ── Enums ────────────────────────────────────────────────────────────────────

class ChangeType(Enum):
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    NO_OP = "no-op"
    REPLACE = "replace"


class ResourceState(Enum):
    MANAGED = "managed"
    DRIFTED = "drifted"
    ORPHANED = "orphaned"
    PENDING = "pending"


class PolicyEffect(Enum):
    ALLOW = "allow"
    DENY = "deny"
    WARN = "warn"


class CloudProvider(Enum):
    AWS = "aws"
    GCP = "gcp"
    AZURE = "azure"


class ComplianceFramework(Enum):
    SOC2 = "soc2"
    PCI_DSS = "pci_dss"
    HIPAA = "hipaa"
    CIS = "cis"
    NIST = "nist"


# ── Resource models ───────────────────────────────────────────────────────────

@dataclass
class ResourceChange:
    """A single resource change from a Terraform plan."""
    resource_type: str
    resource_name: str
    change_type: ChangeType
    provider: CloudProvider
    attributes_before: dict[str, Any] = field(default_factory=dict)
    attributes_after: dict[str, Any] = field(default_factory=dict)
    sensitive_attributes: list[str] = field(default_factory=list)

    @property
    def address(self) -> str:
        return f"{self.resource_type}.{self.resource_name}"

    def changed_attributes(self) -> set[str]:
        """Returns keys that differ between before and after."""
        all_keys = set(self.attributes_before) | set(self.attributes_after)
        return {k for k in all_keys
                if self.attributes_before.get(k) != self.attributes_after.get(k)}

    def is_destructive(self) -> bool:
        return self.change_type in (ChangeType.DELETE, ChangeType.REPLACE)

    def has_sensitive_changes(self) -> bool:
        return bool(self.changed_attributes() & set(self.sensitive_attributes))


@dataclass
class TerraformPlan:
    """Parsed Terraform plan with resource changes and summary."""
    plan_id: str
    workspace: str
    provider: CloudProvider
    changes: list[ResourceChange] = field(default_factory=list)
    variables: dict[str, str] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    def add_change(self, change: ResourceChange) -> None:
        self.changes.append(change)

    def summary(self) -> dict:
        counts: dict[ChangeType, int] = {}
        for c in self.changes:
            counts[c.change_type] = counts.get(c.change_type, 0) + 1
        return {t.value: counts.get(t, 0) for t in ChangeType}

    def destructive_changes(self) -> list[ResourceChange]:
        return [c for c in self.changes if c.is_destructive()]

    def has_destructive_changes(self) -> bool:
        return bool(self.destructive_changes())

    def changes_by_type(self, change_type: ChangeType) -> list[ResourceChange]:
        return [c for c in self.changes if c.change_type == change_type]

    def total_changes(self) -> int:
        return len([c for c in self.changes if c.change_type != ChangeType.NO_OP])


# ── Drift detection ───────────────────────────────────────────────────────────

@dataclass
class ManagedResource:
    """An IaC-managed resource with its last-known desired state."""
    address: str
    resource_type: str
    provider: CloudProvider
    desired_attributes: dict[str, Any] = field(default_factory=dict)
    state: ResourceState = ResourceState.MANAGED
    last_sync_ts: float = field(default_factory=time.time)
    _fingerprint: str = ""

    def compute_fingerprint(self) -> str:
        content = str(sorted(self.desired_attributes.items()))
        return hashlib.sha256(content.encode()).hexdigest()[:16]

    def sync(self, attributes: dict[str, Any]) -> None:
        self.desired_attributes = attributes
        self._fingerprint = self.compute_fingerprint()
        self.last_sync_ts = time.time()
        self.state = ResourceState.MANAGED

    def check_drift(self, live_attributes: dict[str, Any]) -> list[str]:
        """Returns list of drifted attribute keys."""
        drifted = []
        for k, desired in self.desired_attributes.items():
            if live_attributes.get(k) != desired:
                drifted.append(k)
        for k in live_attributes:
            if k not in self.desired_attributes:
                drifted.append(k)
        return drifted

    def seconds_since_sync(self) -> float:
        return time.time() - self.last_sync_ts


@dataclass
class DriftReport:
    """Results of a drift detection run."""
    run_id: str
    timestamp: float = field(default_factory=time.time)
    drifted: list[dict] = field(default_factory=list)
    orphaned: list[str] = field(default_factory=list)
    clean: list[str] = field(default_factory=list)

    def add_drift(self, address: str, drifted_keys: list[str]) -> None:
        self.drifted.append({"address": address, "keys": drifted_keys})

    def add_orphan(self, address: str) -> None:
        self.orphaned.append(address)

    def add_clean(self, address: str) -> None:
        self.clean.append(address)

    def drift_count(self) -> int:
        return len(self.drifted)

    def is_clean(self) -> bool:
        return len(self.drifted) == 0 and len(self.orphaned) == 0

    def summary(self) -> dict:
        return {
            "drifted": len(self.drifted),
            "orphaned": len(self.orphaned),
            "clean": len(self.clean),
            "total": len(self.drifted) + len(self.orphaned) + len(self.clean),
        }


class DriftDetector:
    """Compares desired IaC state against live infrastructure state."""

    def __init__(self) -> None:
        self._managed: dict[str, ManagedResource] = {}

    def register(self, resource: ManagedResource) -> None:
        self._managed[resource.address] = resource

    def detect(self, live_state: dict[str, dict[str, Any]]) -> DriftReport:
        report = DriftReport(run_id=f"drift-{int(time.time())}")
        for address, resource in self._managed.items():
            if address not in live_state:
                report.add_orphan(address)
                resource.state = ResourceState.ORPHANED
            else:
                drifted_keys = resource.check_drift(live_state[address])
                if drifted_keys:
                    report.add_drift(address, drifted_keys)
                    resource.state = ResourceState.DRIFTED
                else:
                    report.add_clean(address)
                    resource.state = ResourceState.MANAGED
        return report

    def managed_count(self) -> int:
        return len(self._managed)

    def drifted_resources(self) -> list[ManagedResource]:
        return [r for r in self._managed.values() if r.state == ResourceState.DRIFTED]


# ── Compliance policies ───────────────────────────────────────────────────────

@dataclass
class ComplianceRule:
    """A single compliance check for IaC resource configurations."""
    rule_id: str
    name: str
    description: str
    framework: ComplianceFramework
    resource_type: str
    required_attribute: str
    required_value: Any | None = None    # None means attribute must be present
    effect: PolicyEffect = PolicyEffect.DENY
    severity: str = "high"   # high | medium | low

    def evaluate(self, resource: ResourceChange) -> dict | None:
        """Returns violation dict if rule is triggered, else None."""
        if resource.resource_type != self.resource_type:
            return None
        attrs = resource.attributes_after or resource.attributes_before
        if self.required_attribute not in attrs:
            return {
                "rule_id": self.rule_id,
                "resource": resource.address,
                "effect": self.effect.value,
                "reason": f"Missing required attribute '{self.required_attribute}'",
                "severity": self.severity,
            }
        if self.required_value is not None:
            actual = attrs[self.required_attribute]
            if actual != self.required_value:
                return {
                    "rule_id": self.rule_id,
                    "resource": resource.address,
                    "effect": self.effect.value,
                    "reason": (f"Attribute '{self.required_attribute}' is "
                               f"'{actual}', expected '{self.required_value}'"),
                    "severity": self.severity,
                }
        return None


@dataclass
class ComplianceReport:
    """Results of evaluating a Terraform plan against compliance rules."""
    plan_id: str
    framework: ComplianceFramework
    violations: list[dict] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)
    passed: list[str] = field(default_factory=list)

    def add_violation(self, v: dict) -> None:
        if v.get("effect") == "deny":
            self.violations.append(v)
        else:
            self.warnings.append(v)

    def is_compliant(self) -> bool:
        return len(self.violations) == 0

    def violation_count(self) -> int:
        return len(self.violations)

    def warning_count(self) -> int:
        return len(self.warnings)

    def summary(self) -> dict:
        return {
            "compliant": self.is_compliant(),
            "violations": self.violation_count(),
            "warnings": self.warning_count(),
            "passed": len(self.passed),
        }


class PolicyEngine:
    """Evaluates Terraform plans against a registered set of compliance rules."""

    def __init__(self) -> None:
        self._rules: list[ComplianceRule] = []

    def add_rule(self, rule: ComplianceRule) -> None:
        self._rules.append(rule)

    def evaluate_plan(self, plan: TerraformPlan,
                      framework: ComplianceFramework) -> ComplianceReport:
        report = ComplianceReport(plan_id=plan.plan_id, framework=framework)
        framework_rules = [r for r in self._rules if r.framework == framework]
        for change in plan.changes:
            if change.change_type == ChangeType.NO_OP:
                continue
            for rule in framework_rules:
                result = rule.evaluate(change)
                if result:
                    report.add_violation(result)
                else:
                    if rule.resource_type == change.resource_type:
                        report.passed.append(f"{rule.rule_id}:{change.address}")
        return report

    def rule_count(self) -> int:
        return len(self._rules)


# ── Cost estimation ───────────────────────────────────────────────────────────

# Simplified hourly unit costs (USD)
COST_TABLE: dict[str, dict[str, float]] = {
    "aws_instance": {"t3.micro": 0.0104, "t3.small": 0.0208,
                     "m5.large": 0.096, "m5.xlarge": 0.192},
    "aws_db_instance": {"db.t3.micro": 0.017, "db.t3.small": 0.034,
                        "db.m5.large": 0.171},
    "google_compute_instance": {"e2-micro": 0.0076, "n1-standard-1": 0.0475,
                                 "n1-standard-4": 0.190},
    "azurerm_virtual_machine": {"Standard_B1s": 0.0104, "Standard_D2s_v3": 0.096},
}

HOURS_PER_MONTH = 730.0


@dataclass
class CostEstimate:
    """Per-resource monthly cost estimate."""
    resource_address: str
    resource_type: str
    instance_type: str
    hourly_cost_usd: float
    change_type: ChangeType

    def monthly_cost_usd(self) -> float:
        return self.hourly_cost_usd * HOURS_PER_MONTH

    def is_cost_increase(self) -> bool:
        return self.change_type in (ChangeType.CREATE, ChangeType.REPLACE)

    def is_cost_reduction(self) -> bool:
        return self.change_type == ChangeType.DELETE


class CostEstimator:
    """Estimates monthly cost delta from a Terraform plan."""

    def estimate_plan(self, plan: TerraformPlan) -> list[CostEstimate]:
        estimates = []
        for change in plan.changes:
            if change.change_type == ChangeType.NO_OP:
                continue
            attrs = change.attributes_after or change.attributes_before
            instance_type = attrs.get("instance_type", attrs.get("machine_type",
                             attrs.get("size", "")))
            resource_costs = COST_TABLE.get(change.resource_type, {})
            hourly = resource_costs.get(instance_type, 0.0)
            if hourly > 0 or change.resource_type in COST_TABLE:
                estimates.append(CostEstimate(
                    resource_address=change.address,
                    resource_type=change.resource_type,
                    instance_type=instance_type,
                    hourly_cost_usd=hourly,
                    change_type=change.change_type,
                ))
        return estimates

    def total_monthly_delta_usd(self, estimates: list[CostEstimate]) -> float:
        total = 0.0
        for e in estimates:
            if e.is_cost_increase():
                total += e.monthly_cost_usd()
            elif e.is_cost_reduction():
                total -= e.monthly_cost_usd()
        return round(total, 2)


# ── IaC Automation Platform ───────────────────────────────────────────────────

class IaCPlatform:
    """
    Orchestrates plan parsing, drift detection, compliance evaluation,
    and cost estimation for multi-cloud Terraform workflows.
    """

    def __init__(self) -> None:
        self.plans: dict[str, TerraformPlan] = {}
        self.drift_detector = DriftDetector()
        self.policy_engine = PolicyEngine()
        self.cost_estimator = CostEstimator()

    def submit_plan(self, plan: TerraformPlan) -> None:
        self.plans[plan.plan_id] = plan

    def evaluate_plan(self, plan_id: str,
                      framework: ComplianceFramework) -> ComplianceReport:
        plan = self.plans.get(plan_id)
        if plan is None:
            raise KeyError(f"Plan '{plan_id}' not found")
        return self.policy_engine.evaluate_plan(plan, framework)

    def detect_drift(self, live_state: dict[str, dict]) -> DriftReport:
        return self.drift_detector.detect(live_state)

    def estimate_cost(self, plan_id: str) -> tuple[list[CostEstimate], float]:
        plan = self.plans.get(plan_id)
        if plan is None:
            raise KeyError(f"Plan '{plan_id}' not found")
        estimates = self.cost_estimator.estimate_plan(plan)
        delta = self.cost_estimator.total_monthly_delta_usd(estimates)
        return estimates, delta

    def plan_summary(self, plan_id: str) -> dict:
        plan = self.plans.get(plan_id)
        if plan is None:
            raise KeyError(f"Plan '{plan_id}' not found")
        _, delta = self.estimate_cost(plan_id)
        return {
            "plan_id": plan.plan_id,
            "workspace": plan.workspace,
            "provider": plan.provider.value,
            "changes": plan.summary(),
            "destructive": plan.has_destructive_changes(),
            "monthly_cost_delta_usd": delta,
        }
