from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import os

import pytest

from tools import dec23_unknown_fence as fence
from tools import apply_dec23_owner_reconciliation as apply

HEAD = fence.OBSERVED_HEAD
DEPLOYED = "a" * 40
NOW = datetime(2026, 12, 24, 19, 0, tzinfo=timezone.utc)


@pytest.fixture
def reviewed(private_snapshot):
    plan = fence.activation_preview(
        private_snapshot,
        apply_checks={"present_inflight_and_replay_clear": True,
                      "control_plane_barrier_verified": True},
        consumers_compatible=True,
        compatible_deployed_sha=DEPLOYED,
    )
    return plan, plan["plan_sha256"]


@pytest.fixture
def private_snapshot():
    path = os.getenv("CRONISPHERE_DEC23_DRY_RUN_JSON")
    if not path:
        pytest.skip("Set CRONISPHERE_DEC23_DRY_RUN_JSON to the private byte-faithful fixture")
    return fence.load_private_dry_run(path)


def barrier():
    return {"schema": "dec23-apply-barrier-v1", "repository": apply.REPOSITORY,
            "history_ref": apply.HISTORY_BRANCH, "expected_history_head": HEAD,
            "compatible_deployed_sha": DEPLOYED, "barrier_id": "fixture-barrier-0001",
            "scope": sorted(apply.REQUIRED_BARRIER_SCOPE),
            "issued_at": (NOW - timedelta(minutes=5)).isoformat(),
            "expires_at": (NOW + timedelta(minutes=30)).isoformat()}


class FakeServices:
    def __init__(self, snapshot, plan, *, barrier_ok=True):
        self.head = HEAD
        self.snapshot = deepcopy(snapshot)
        self.plan = plan
        self.barrier_ok = barrier_ok
        self.mutations = 0
        self.barrier_checks = 0
        self.lose_response = False
        self.bad_readback = False

    def current_head(self):
        return self.head

    def verify_deployment(self, expected):
        assert expected == DEPLOYED

    def verify_barrier(self, document, parsed, head, deployed, *, now=None):
        self.barrier_checks += 1
        if not self.barrier_ok:
            raise apply.ApplyBlocked("fixture_barrier_missing")
        return {"present_inflight_and_replay_clear": True,
                "control_plane_barrier_verified": True}

    def read_snapshot(self, head):
        assert head == self.head
        return deepcopy(self.snapshot)

    def create_commit(self, expected_head, by_path, transaction_id):
        assert expected_head == self.head
        self.mutations += 1
        records = {}
        for name, binding in fence.BINDING.items():
            path = binding["path"].removeprefix("/contents/")
            item = by_path[path]
            raw = __import__("base64").b64decode(item["content_base64"])
            records[name] = {"git_blob_sha1": item["after_git_blob_sha1"],
                             "raw_blob_sha256": item["after_raw_blob_sha256"],
                             "record": json.loads(raw)}
        self.snapshot = {"head": "b" * 40, "bundle": records,
                         "absent_paths": set(fence.ABSENT_PATHS)}
        self.parent = expected_head
        self.transaction_id = transaction_id
        self.commit_oid = "b" * 40
        self.head = self.commit_oid
        if self.lose_response:
            raise TimeoutError("simulated lost response")
        return {"commit_oid": self.commit_oid}

    def readback(self):
        changed = {item["path"]: item["after_git_blob_sha1"]
                   for item in self.plan["changes"]}
        return {"head_oid": self.head, "commit_oid": self.head,
                "parent_oids": [self.parent],
                "transaction_id": "0" * 64 if self.bad_readback else self.transaction_id,
                "changed_paths": list(changed), "changed_blob_shas": changed,
                "snapshot": deepcopy(self.snapshot)}


def invoke(plan, digest, services, doc=None):
    return apply.apply_reviewed_plan(
        plan, doc or barrier(), expected_head_oid=HEAD,
        reviewed_plan_sha256=digest, expected_deployed_sha=DEPLOYED,
        services=services, now=NOW)


def test_one_cas_and_exact_readback_then_barrier_recheck(reviewed, private_snapshot):
    plan, digest = reviewed
    services = FakeServices(private_snapshot, plan)
    result = invoke(plan, digest, services)
    assert result["state"] == "applied"
    assert services.mutations == 1
    assert services.barrier_checks == 3


def test_repeat_is_read_only_and_requires_exact_transaction_match(reviewed, private_snapshot):
    plan, digest = reviewed
    services = FakeServices(private_snapshot, plan)
    invoke(plan, digest, services)
    result = invoke(plan, digest, services)
    assert result["state"] == "already_applied"
    assert services.mutations == 1


def test_lost_commit_response_reads_back_once_without_retry(reviewed, private_snapshot):
    plan, digest = reviewed
    services = FakeServices(private_snapshot, plan)
    services.lose_response = True
    result = invoke(plan, digest, services)
    assert result["state"] == "already_applied"
    assert services.mutations == 1


def test_unverifiable_commit_readback_stops_without_retry(reviewed, private_snapshot):
    plan, digest = reviewed
    services = FakeServices(private_snapshot, plan)
    services.bad_readback = True
    with pytest.raises(apply.ApplyBlocked, match="commit_readback_mismatch"):
        invoke(plan, digest, services)
    assert services.mutations == 1


def test_barrier_failure_blocks_before_mutation(reviewed, private_snapshot):
    plan, digest = reviewed
    services = FakeServices(private_snapshot, plan, barrier_ok=False)
    with pytest.raises(apply.ApplyBlocked, match="fixture_barrier_missing"):
        invoke(plan, digest, services)
    assert services.mutations == 0


def test_deployment_mismatch_blocks_before_mutation(reviewed, private_snapshot):
    plan, digest = reviewed
    services = FakeServices(private_snapshot, plan)
    services.verify_deployment = lambda _: (_ for _ in ()).throw(
        apply.ApplyBlocked("live_render_commit_mismatch"))
    with pytest.raises(apply.ApplyBlocked, match="live_render_commit_mismatch"):
        invoke(plan, digest, services)
    assert services.mutations == 0


def test_history_binding_drift_blocks_before_mutation(reviewed, private_snapshot):
    plan, digest = reviewed
    services = FakeServices(private_snapshot, plan)
    services.snapshot["bundle"]["cover"]["record"]["pending"]["color"] = "pink"
    with pytest.raises(apply.ApplyBlocked, match="live_history_binding_or_absence_drift"):
        invoke(plan, digest, services)
    assert services.mutations == 0


def test_ref_change_before_invocation_blocks_or_reports_only_exact_prior_commit(reviewed, private_snapshot):
    plan, digest = reviewed
    services = FakeServices(private_snapshot, plan)
    services.head = "c" * 40
    with pytest.raises(apply.ApplyBlocked, match="history_head_conflict_or_prior_commit_unverified"):
        invoke(plan, digest, services)
    assert services.mutations == 0


@pytest.mark.parametrize("mutate", [
    lambda p: p.update(expected_head_oid="c" * 40),
    lambda p: p["changes"].pop(),
    lambda p: p["changes"][0].update(after_raw_blob_sha256="0" * 64),
    lambda p: p.update(compatible_deployed_sha="d" * 40),
])
def test_reviewed_plan_tampering_blocks_before_mutation(reviewed, private_snapshot, mutate):
    plan, digest = reviewed
    plan = deepcopy(plan)
    mutate(plan)
    services = FakeServices(private_snapshot, plan)
    with pytest.raises(apply.ApplyBlocked):
        invoke(plan, digest, services)
    assert services.mutations == 0


def test_expired_barrier_document_blocks_before_mutation(reviewed, private_snapshot):
    plan, digest = reviewed
    services = FakeServices(private_snapshot, plan)
    expired = barrier()
    expired["expires_at"] = (NOW - timedelta(seconds=1)).isoformat()
    with pytest.raises(apply.ApplyBlocked, match="barrier_evidence_stale_or_expired"):
        invoke(plan, digest, services, expired)
    assert services.mutations == 0


def test_barrier_lost_after_commit_does_not_report_success(reviewed, private_snapshot):
    plan, digest = reviewed
    services = FakeServices(private_snapshot, plan)
    original = services.verify_barrier
    def lose_after_first(document, parsed, head, deployed, *, now=None):
        if services.barrier_checks >= 2:
            raise apply.ApplyBlocked("fixture_barrier_lost_after_commit")
        return original(document, parsed, head, deployed, now=now)
    services.verify_barrier = lose_after_first
    with pytest.raises(apply.ApplyBlocked, match="fixture_barrier_lost_after_commit"):
        invoke(plan, digest, services)
    assert services.mutations == 1


def test_non_apply_cli_validation_has_no_service_calls(tmp_path, reviewed, monkeypatch):
    plan, digest = reviewed
    plan_path = tmp_path / "plan.json"
    barrier_path = tmp_path / "barrier.json"
    plan_path.write_text(json.dumps(plan), encoding="utf-8")
    barrier_path.write_text(json.dumps(barrier()), encoding="utf-8")
    monkeypatch.setattr(apply, "GitHubRenderServices",
                        lambda: (_ for _ in ()).throw(AssertionError("network service constructed")))
    result = apply.run_files(str(plan_path), str(barrier_path), expected_head_oid=HEAD,
                             reviewed_plan_sha256=digest, expected_deployed_sha=DEPLOYED,
                             apply=False)
    assert result["state"] == "not_applied"
    assert json.loads(plan_path.read_text()) == plan

