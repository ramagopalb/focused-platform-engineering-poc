"""Tests for iac_automation.py — Terraform plan parser, drift, compliance, costs."""
import pytest
from iac_automation import (
    ResourceChange, TerraformPlan, ChangeType, CloudProvider,
    ManagedResource, ResourceState, DriftDetector, DriftReport,
    ComplianceRule, ComplianceReport, PolicyEngine, PolicyEffect,
    ComplianceFramework, CostEstimate, CostEstimator, IaCPlatform,
)


# ── ResourceChange ────────────────────────────────────────────────────────────

class TestResourceChange:
    def _change(self, change_type=ChangeType.CREATE):
        return ResourceChange(
            resource_type="aws_instance",
            resource_name="web",
            change_type=change_type,
            provider=CloudProvider.AWS,
            attributes_before={},
            attributes_after={"instance_type": "t3.micro", "encrypted": True},
        )

    def test_address_format(self):
        c = self._change()
        assert c.address == "aws_instance.web"

    def test_is_destructive_for_delete(self):
        c = self._change(ChangeType.DELETE)
        assert c.is_destructive()

    def test_is_destructive_for_replace(self):
        c = self._change(ChangeType.REPLACE)
        assert c.is_destructive()

    def test_not_destructive_for_create(self):
        c = self._change(ChangeType.CREATE)
        assert not c.is_destructive()

    def test_changed_attributes(self):
        c = ResourceChange(
            resource_type="aws_instance", resource_name="web",
            change_type=ChangeType.UPDATE, provider=CloudProvider.AWS,
            attributes_before={"instance_type": "t3.micro"},
            attributes_after={"instance_type": "m5.large"},
        )
        assert "instance_type" in c.changed_attributes()

    def test_no_changed_attributes_no_op(self):
        c = ResourceChange(
            resource_type="aws_instance", resource_name="web",
            change_type=ChangeType.NO_OP, provider=CloudProvider.AWS,
            attributes_before={"k": "v"}, attributes_after={"k": "v"},
        )
        assert len(c.changed_attributes()) == 0

    def test_has_sensitive_changes(self):
        c = ResourceChange(
            resource_type="aws_db_instance", resource_name="db",
            change_type=ChangeType.UPDATE, provider=CloudProvider.AWS,
            attributes_before={"password": "old"},
            attributes_after={"password": "new"},
            sensitive_attributes=["password"],
        )
        assert c.has_sensitive_changes()


# ── TerraformPlan ─────────────────────────────────────────────────────────────

class TestTerraformPlan:
    def _plan(self):
        plan = TerraformPlan("plan-1", "production", CloudProvider.AWS)
        plan.add_change(ResourceChange("aws_instance", "web", ChangeType.CREATE,
                                        CloudProvider.AWS))
        plan.add_change(ResourceChange("aws_instance", "worker", ChangeType.UPDATE,
                                        CloudProvider.AWS))
        plan.add_change(ResourceChange("aws_s3_bucket", "logs", ChangeType.DELETE,
                                        CloudProvider.AWS))
        return plan

    def test_summary_counts_by_type(self):
        plan = self._plan()
        s = plan.summary()
        assert s["create"] == 1
        assert s["update"] == 1
        assert s["delete"] == 1

    def test_destructive_changes_list(self):
        plan = self._plan()
        d = plan.destructive_changes()
        assert len(d) == 1
        assert d[0].resource_name == "logs"

    def test_has_destructive_changes(self):
        assert self._plan().has_destructive_changes()

    def test_no_destructive_no_deletes(self):
        plan = TerraformPlan("p2", "staging", CloudProvider.GCP)
        plan.add_change(ResourceChange("google_compute_instance", "vm",
                                        ChangeType.CREATE, CloudProvider.GCP))
        assert not plan.has_destructive_changes()

    def test_changes_by_type_filter(self):
        plan = self._plan()
        creates = plan.changes_by_type(ChangeType.CREATE)
        assert len(creates) == 1

    def test_total_changes_excludes_no_op(self):
        plan = TerraformPlan("p1", "ws", CloudProvider.AWS)
        plan.add_change(ResourceChange("r", "n", ChangeType.CREATE, CloudProvider.AWS))
        plan.add_change(ResourceChange("r", "n2", ChangeType.NO_OP, CloudProvider.AWS))
        assert plan.total_changes() == 1


# ── DriftDetector ────────────────────────────────────────────────────────────

class TestDriftDetector:
    def _resource(self, address="aws_instance.web", attrs=None):
        r = ManagedResource(address, "aws_instance", CloudProvider.AWS)
        r.sync(attrs or {"instance_type": "t3.micro", "encrypted": True})
        return r

    def test_no_drift_when_live_matches(self):
        dd = DriftDetector()
        r = self._resource()
        dd.register(r)
        report = dd.detect({"aws_instance.web": {"instance_type": "t3.micro",
                                                   "encrypted": True}})
        assert report.is_clean()

    def test_drift_detected_on_mismatch(self):
        dd = DriftDetector()
        r = self._resource()
        dd.register(r)
        report = dd.detect({"aws_instance.web": {"instance_type": "m5.large",
                                                   "encrypted": True}})
        assert report.drift_count() == 1

    def test_orphan_when_live_missing(self):
        dd = DriftDetector()
        r = self._resource()
        dd.register(r)
        report = dd.detect({})
        assert "aws_instance.web" in report.orphaned

    def test_resource_state_updated_on_drift(self):
        dd = DriftDetector()
        r = self._resource()
        dd.register(r)
        dd.detect({"aws_instance.web": {"instance_type": "m5.large"}})
        assert r.state == ResourceState.DRIFTED

    def test_resource_state_managed_when_clean(self):
        dd = DriftDetector()
        r = self._resource()
        dd.register(r)
        dd.detect({"aws_instance.web": {"instance_type": "t3.micro",
                                         "encrypted": True}})
        assert r.state == ResourceState.MANAGED

    def test_managed_count(self):
        dd = DriftDetector()
        dd.register(self._resource("a.b"))
        dd.register(self._resource("c.d"))
        assert dd.managed_count() == 2

    def test_drift_report_summary(self):
        dd = DriftDetector()
        r = self._resource()
        dd.register(r)
        report = dd.detect({})
        s = report.summary()
        assert s["orphaned"] == 1
        assert s["drifted"] == 0

    def test_drifted_resources_list(self):
        dd = DriftDetector()
        r = self._resource()
        dd.register(r)
        dd.detect({"aws_instance.web": {"instance_type": "m5.xlarge"}})
        drifted = dd.drifted_resources()
        assert len(drifted) == 1


# ── ManagedResource ───────────────────────────────────────────────────────────

class TestManagedResource:
    def test_fingerprint_consistent(self):
        r = ManagedResource("a.b", "type", CloudProvider.AWS)
        r.sync({"k": "v"})
        assert r.compute_fingerprint() == r.compute_fingerprint()

    def test_fingerprint_differs_for_different_attrs(self):
        r1 = ManagedResource("a.b", "type", CloudProvider.AWS)
        r2 = ManagedResource("a.b", "type", CloudProvider.AWS)
        r1.sync({"k": "v1"})
        r2.sync({"k": "v2"})
        assert r1.compute_fingerprint() != r2.compute_fingerprint()

    def test_check_drift_returns_drifted_keys(self):
        r = ManagedResource("a.b", "type", CloudProvider.AWS)
        r.sync({"k": "desired"})
        drifted = r.check_drift({"k": "actual"})
        assert "k" in drifted

    def test_check_drift_empty_when_matching(self):
        r = ManagedResource("a.b", "type", CloudProvider.AWS)
        r.sync({"k": "v"})
        assert r.check_drift({"k": "v"}) == []

    def test_seconds_since_sync(self):
        r = ManagedResource("a.b", "type", CloudProvider.AWS)
        r.sync({})
        assert r.seconds_since_sync() < 1.0


# ── ComplianceRule & PolicyEngine ─────────────────────────────────────────────

class TestComplianceRule:
    def _rule(self):
        return ComplianceRule(
            rule_id="CIS-EC2-001",
            name="Encryption Required",
            description="EBS volumes must be encrypted",
            framework=ComplianceFramework.CIS,
            resource_type="aws_instance",
            required_attribute="encrypted",
            required_value=True,
            effect=PolicyEffect.DENY,
        )

    def test_violation_when_attribute_missing(self):
        rule = self._rule()
        change = ResourceChange("aws_instance", "web", ChangeType.CREATE,
                                 CloudProvider.AWS, attributes_after={})
        result = rule.evaluate(change)
        assert result is not None
        assert result["effect"] == "deny"

    def test_violation_when_wrong_value(self):
        rule = self._rule()
        change = ResourceChange("aws_instance", "web", ChangeType.CREATE,
                                 CloudProvider.AWS, attributes_after={"encrypted": False})
        result = rule.evaluate(change)
        assert result is not None

    def test_no_violation_when_correct(self):
        rule = self._rule()
        change = ResourceChange("aws_instance", "web", ChangeType.CREATE,
                                 CloudProvider.AWS, attributes_after={"encrypted": True})
        result = rule.evaluate(change)
        assert result is None

    def test_no_violation_wrong_resource_type(self):
        rule = self._rule()
        change = ResourceChange("aws_s3_bucket", "logs", ChangeType.CREATE,
                                 CloudProvider.AWS, attributes_after={})
        result = rule.evaluate(change)
        assert result is None


class TestPolicyEngine:
    def _engine_with_rule(self):
        engine = PolicyEngine()
        engine.add_rule(ComplianceRule(
            rule_id="CIS-001", name="Encryption", description="",
            framework=ComplianceFramework.CIS,
            resource_type="aws_instance",
            required_attribute="encrypted", required_value=True,
            effect=PolicyEffect.DENY,
        ))
        return engine

    def test_evaluate_plan_finds_violation(self):
        engine = self._engine_with_rule()
        plan = TerraformPlan("p1", "ws", CloudProvider.AWS)
        plan.add_change(ResourceChange("aws_instance", "web", ChangeType.CREATE,
                                        CloudProvider.AWS,
                                        attributes_after={"encrypted": False}))
        report = engine.evaluate_plan(plan, ComplianceFramework.CIS)
        assert not report.is_compliant()
        assert report.violation_count() == 1

    def test_evaluate_plan_no_violation_when_compliant(self):
        engine = self._engine_with_rule()
        plan = TerraformPlan("p1", "ws", CloudProvider.AWS)
        plan.add_change(ResourceChange("aws_instance", "web", ChangeType.CREATE,
                                        CloudProvider.AWS,
                                        attributes_after={"encrypted": True}))
        report = engine.evaluate_plan(plan, ComplianceFramework.CIS)
        assert report.is_compliant()

    def test_no_op_resources_not_evaluated(self):
        engine = self._engine_with_rule()
        plan = TerraformPlan("p1", "ws", CloudProvider.AWS)
        plan.add_change(ResourceChange("aws_instance", "web", ChangeType.NO_OP,
                                        CloudProvider.AWS, attributes_after={}))
        report = engine.evaluate_plan(plan, ComplianceFramework.CIS)
        assert report.is_compliant()

    def test_rule_count(self):
        engine = self._engine_with_rule()
        assert engine.rule_count() == 1

    def test_report_summary_format(self):
        engine = self._engine_with_rule()
        plan = TerraformPlan("p1", "ws", CloudProvider.AWS)
        report = engine.evaluate_plan(plan, ComplianceFramework.CIS)
        s = report.summary()
        assert "compliant" in s
        assert "violations" in s


# ── CostEstimator ────────────────────────────────────────────────────────────

class TestCostEstimator:
    def _plan_with_instance(self, change_type=ChangeType.CREATE,
                             instance_type="t3.micro"):
        plan = TerraformPlan("p1", "ws", CloudProvider.AWS)
        plan.add_change(ResourceChange(
            "aws_instance", "web", change_type, CloudProvider.AWS,
            attributes_after={"instance_type": instance_type}
        ))
        return plan

    def test_estimate_create_returns_cost(self):
        est = CostEstimator()
        estimates = est.estimate_plan(self._plan_with_instance())
        assert len(estimates) == 1
        assert estimates[0].monthly_cost_usd() > 0

    def test_delete_produces_cost_reduction(self):
        est = CostEstimator()
        estimates = est.estimate_plan(
            self._plan_with_instance(ChangeType.DELETE))
        assert estimates[0].is_cost_reduction()

    def test_create_is_cost_increase(self):
        est = CostEstimator()
        estimates = est.estimate_plan(self._plan_with_instance())
        assert estimates[0].is_cost_increase()

    def test_total_delta_positive_for_creates(self):
        est = CostEstimator()
        plan = self._plan_with_instance()
        estimates = est.estimate_plan(plan)
        delta = est.total_monthly_delta_usd(estimates)
        assert delta > 0

    def test_total_delta_negative_for_deletes(self):
        est = CostEstimator()
        plan = self._plan_with_instance(ChangeType.DELETE)
        estimates = est.estimate_plan(plan)
        delta = est.total_monthly_delta_usd(estimates)
        assert delta < 0

    def test_no_estimate_for_no_op(self):
        est = CostEstimator()
        plan = TerraformPlan("p1", "ws", CloudProvider.AWS)
        plan.add_change(ResourceChange("aws_instance", "web", ChangeType.NO_OP,
                                        CloudProvider.AWS, attributes_after={}))
        estimates = est.estimate_plan(plan)
        assert len(estimates) == 0


# ── IaCPlatform ───────────────────────────────────────────────────────────────

class TestIaCPlatform:
    def _platform(self):
        return IaCPlatform()

    def _plan(self):
        plan = TerraformPlan("p1", "prod", CloudProvider.AWS)
        plan.add_change(ResourceChange("aws_instance", "web", ChangeType.CREATE,
                                        CloudProvider.AWS,
                                        attributes_after={"instance_type": "t3.micro",
                                                           "encrypted": True}))
        return plan

    def test_submit_and_evaluate_plan(self):
        plat = self._platform()
        plan = self._plan()
        plat.submit_plan(plan)
        plat.policy_engine.add_rule(ComplianceRule(
            "r1", "enc", "", ComplianceFramework.CIS,
            "aws_instance", "encrypted", True, PolicyEffect.DENY
        ))
        report = plat.evaluate_plan("p1", ComplianceFramework.CIS)
        assert report.is_compliant()

    def test_evaluate_unknown_plan_raises(self):
        plat = self._platform()
        with pytest.raises(KeyError):
            plat.evaluate_plan("unknown", ComplianceFramework.CIS)

    def test_drift_detection(self):
        plat = self._platform()
        r = ManagedResource("aws_instance.web", "aws_instance", CloudProvider.AWS)
        r.sync({"k": "v"})
        plat.drift_detector.register(r)
        report = plat.detect_drift({"aws_instance.web": {"k": "different"}})
        assert report.drift_count() == 1

    def test_estimate_cost(self):
        plat = self._platform()
        plan = self._plan()
        plat.submit_plan(plan)
        estimates, delta = plat.estimate_cost("p1")
        assert len(estimates) >= 1
        assert delta > 0

    def test_plan_summary(self):
        plat = self._platform()
        plan = self._plan()
        plat.submit_plan(plan)
        summary = plat.plan_summary("p1")
        assert summary["plan_id"] == "p1"
        assert "changes" in summary
        assert "monthly_cost_delta_usd" in summary
