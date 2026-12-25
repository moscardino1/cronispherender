from copy import deepcopy
from datetime import datetime, timedelta, timezone
import base64
from hashlib import sha256
import json
import os

import pytest

from tools import dec23_unknown_fence as fence
from tools import apply_dec23_owner_reconciliation as apply

HEAD = fence.OBSERVED_HEAD
DEPLOYED = "a" * 40
NOW = datetime.now(timezone.utc).replace(microsecond=0)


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
    workflow_ids = {path: index + 100 for index, path in enumerate(sorted(apply.REVIEWED_WORKFLOWS))}
    workflow_ids.update(apply.RETIRED_WORKFLOW_IDS)
    workflow_states = {path: "disabled_manually" for path in apply.RELEVANT_WORKFLOWS}
    return {"schema": "dec23-apply-barrier-v2", "repository": apply.REPOSITORY,
            "history_ref": apply.HISTORY_BRANCH, "expected_history_head": HEAD,
            "compatible_deployed_sha": DEPLOYED, "reviewed_plan_sha256": "0" * 64,
            "service": {"id": "srv-fixture01", "public_origin": "https://fixture.render.example"},
            "deployment": {"service_id": "srv-fixture01", "sha": DEPLOYED,
                           "verified_at": (NOW - timedelta(minutes=1)).isoformat(),
                           "latest_restart_at": (NOW - timedelta(minutes=2)).isoformat()},
            "github_reads": {"inventory_at": NOW.isoformat(),
                             "workflow_states_at": NOW.isoformat(), "runs_at": NOW.isoformat(),
                             "workflow_ids": workflow_ids, "workflow_states": workflow_states,
                             "run_statuses": sorted(apply.ACTIVE_RUN_STATUSES),
                             "active_run_count": 0,
                             "run_one_reel_prior_state": "active"},
            "dispatch_freeze": {"operator_no_dispatch_asserted": True,
                                "started_at": (NOW - timedelta(minutes=10)).isoformat(),
                                "expires_at": (NOW + timedelta(minutes=40)).isoformat()},
            "receiver_status": {"state": "held", "ingress_hold_enforced": True,
                                "routes": sorted(apply.RECEIVER_ROUTES),
                                "observed_at": NOW.isoformat(),
                                "held_until": (NOW + timedelta(minutes=30)).isoformat(),
                                "active_requests": 0, "queued_jobs": 0, "active_workers": 0,
                                "armed_retries": 0, "queued_replays": 0,
                                "active_replays": 0, "reconcile_jobs": 0},
            "barrier_id": "fixture-barrier-0001",
            "scope": sorted(apply.REQUIRED_BARRIER_SCOPE),
            "issued_at": (NOW - timedelta(minutes=5)).isoformat(),
            "expires_at": (NOW + timedelta(minutes=30)).isoformat()}


class FakeServices:
    def __init__(self, snapshot, plan, *, barrier_ok=True):
        self.head = HEAD
        self.snapshot = deepcopy(snapshot)
        self.plan = plan
        self.service_id = "srv-fixture01"
        self.public_url = "https://fixture.render.example"
        self.barrier_ok = barrier_ok
        self.mutations = 0
        self.barrier_checks = 0
        self.lose_response = False
        self.bad_readback = False
        self.cas_conflict = False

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
        if self.cas_conflict:
            raise apply.ApplyBlocked("simulated_expected_head_cas_conflict")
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


class HttpResponse:
    def __init__(self, body, status=200):
        self.body = body
        self.status_code = status

    def json(self):
        return self.body


def http_adapter():
    service = apply.GitHubRenderServices.__new__(apply.GitHubRenderServices)
    service.service_id = "srv-fixture01"
    service.public_url = "https://fixture.render.example"
    service.ledger = type("Ledger", (), {"headers": {"Authorization": "Bearer fixture"}})()
    return service


def reviewed_graphql_additions():
    result = {}
    for index, path in enumerate(apply.EXPECTED_PATHS):
        raw = json.dumps({"path": path, "label": f"café 🌍 {index}"},
                         ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        result[path] = {"content_base64": base64.b64encode(raw).decode("ascii"),
                        "after_git_blob_sha1": fence.git_blob_sha1(raw),
                        "after_raw_blob_sha256": sha256(raw).hexdigest()}
    return result


def test_actual_graphql_adapter_sends_four_exact_base64_additions(monkeypatch):
    calls = []
    def post(url, **kwargs):
        calls.append((url, kwargs))
        return HttpResponse({"data": {"createCommitOnBranch": {"commit": {"oid": "c" * 40}}}})
    monkeypatch.setattr(apply.requests, "post", post)
    service = http_adapter()
    by_path = reviewed_graphql_additions()
    response = service.create_commit(HEAD, by_path, "d" * 64)
    assert response == {"commit_oid": "c" * 40}
    assert len(calls) == 1
    url, request = calls[0]
    variables = request["json"]["variables"]["input"]
    assert url == "https://api.github.com/graphql"
    assert "CreateCommitOnBranchInput" in request["json"]["query"]
    assert variables["branch"] == {"repositoryNameWithOwner": apply.REPOSITORY,
                                   "branchName": apply.HISTORY_BRANCH}
    assert variables["expectedHeadOid"] == HEAD
    assert variables["message"]["body"] == f"{apply.TX_PREFIX}:" + "d" * 64
    additions = variables["fileChanges"]["additions"]
    assert len(additions) == 4
    assert [entry["path"] for entry in additions] == list(apply.EXPECTED_PATHS)
    assert len({entry["path"] for entry in additions}) == 4
    for entry in additions:
        exact = by_path[entry["path"]]["content_base64"]
        raw = base64.b64decode(entry["contents"], validate=True)
        assert entry["contents"] == exact
        assert fence.git_blob_sha1(raw) == by_path[entry["path"]]["after_git_blob_sha1"]
        assert sha256(raw).hexdigest() == by_path[entry["path"]]["after_raw_blob_sha256"]
    assert "café 🌍" in base64.b64decode(additions[0]["contents"]).decode("utf-8")


@pytest.mark.parametrize("body", [
    {"errors": [{"message": "CAS conflict; Authorization: Bearer test-secret-value"}], "data": None},
    {"data": {"createCommitOnBranch": {"commit": None}}},
])
def test_graphql_errors_or_missing_id_make_one_request_only(monkeypatch, body):
    calls = []
    monkeypatch.setattr(apply.requests, "post", lambda *_a, **_k: calls.append(True) or HttpResponse(body))
    with pytest.raises(apply.ApplyBlocked, match="commit_response_unknown") as exc:
        http_adapter().create_commit(HEAD, reviewed_graphql_additions(), "e" * 64)
    assert calls == [True]
    assert "Bearer" not in str(exc.value)


def receiver_status(document, *, enforced=True, active_run=None):
    return {"barrier_id": document["barrier_id"], "state": "held",
            "service_id": "srv-fixture01", "history_ref": apply.HISTORY_BRANCH,
            "history_head": HEAD, "deployment_sha": DEPLOYED, "deployment_verified": True,
            "deployment_verified_at": document["deployment"]["verified_at"],
            "latest_restart_at": document["deployment"]["latest_restart_at"],
            "reviewed_plan_sha256": document["reviewed_plan_sha256"],
            "scope": sorted(apply.REQUIRED_BARRIER_SCOPE),
            "ingress_hold": enforced, "ingress_hold_enforced": enforced,
            "ingress_routes": sorted(apply.RECEIVER_ROUTES),
            "outside_schedules_paused": True,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "held_until": "2099-01-01T00:00:00+00:00",
            "active_requests": 0, "queued_jobs": 0, "active_workers": 0,
            "armed_retries": 0, "accepted_jobs": 0, "publishing_jobs": 0,
            "queued_replays": 0, "active_replays": 0, "reconcile_jobs": 0,
            "active_run": active_run}


def http_barrier_document():
    doc = barrier()
    doc["reviewed_plan_sha256"] = "f" * 64
    return doc


def configure_mocked_barrier_reads(service, monkeypatch, document, *, active_run=None,
                                   render_status=None, unknown_path=None, unclassified_path=None,
                                   inventory_total_delta=0):
    workflow_ids = document["github_reads"]["workflow_ids"]
    path_by_id = {identifier: path for path, identifier in workflow_ids.items()}
    details_read = []
    def gh(method, path, **kwargs):
        if path == "/git/ref/heads/main":
            return HttpResponse({"object": {"sha": DEPLOYED}})
        if path == "/actions/workflows":
            rows = [
                {"id": identifier, "path": wf_path}
                for wf_path, identifier in sorted(workflow_ids.items())
            ]
            if unclassified_path:
                rows.append({"id": 9999, "path": unclassified_path})
            return HttpResponse({"workflows": rows,
                                 "total_count": len(rows) + inventory_total_delta})
        if path.startswith("/actions/workflows/") and not path.endswith("/runs"):
            identifier = int(path.rsplit("/", 1)[1])
            details_read.append(identifier)
            return HttpResponse({"id": identifier, "path": path_by_id[identifier],
                                 "state": "disabled_manually" if path_by_id[identifier]
                                 in apply.RELEVANT_WORKFLOWS else "active"})
        if path.startswith("/actions/workflows/") and path.endswith("/runs"):
            identifier = int(path.split("/")[-2])
            params = kwargs["params"]
            run = None
            if (active_run and path_by_id[identifier] == unknown_path
                    and params["status"] == active_run["status"]):
                run = active_run
            return HttpResponse({"workflow_runs": [run] if run else [],
                                 "total_count": 1 if run else 0})
        raise AssertionError(path)
    service._gh = gh
    status = render_status if render_status is not None else receiver_status(document)
    get_calls = []
    def get(url, **kwargs):
        get_calls.append(url)
        if status == "missing":
            return HttpResponse({}, status=404)
        return HttpResponse(status)
    monkeypatch.setattr(apply.requests, "get", get)
    return details_read, get_calls


def test_actual_http_barrier_verifies_relevant_paused_writers_only(monkeypatch):
    service = http_adapter()
    document = http_barrier_document()
    details, get_calls = configure_mocked_barrier_reads(service, monkeypatch, document)
    parsed = apply.validate_barrier_document(
        document, expected_head_oid=HEAD, expected_deployed_sha=DEPLOYED,
        reviewed_plan_sha256=document["reviewed_plan_sha256"], service_id=service.service_id,
        public_origin=service.public_url, now=NOW)
    checks = service.verify_barrier(document, parsed, HEAD, DEPLOYED, now=NOW)
    assert checks["control_plane_barrier_verified"] is True
    assert len(details) == len(apply.RELEVANT_WORKFLOWS)
    irrelevant = set(apply.REVIEWED_WORKFLOWS) - set(apply.RELEVANT_WORKFLOWS)
    assert not (set(details) & {document["github_reads"]["workflow_ids"][p] for p in irrelevant})
    assert get_calls == [service.public_url + "/api/one-button-hot/barrier-status"]


@pytest.mark.parametrize("main_sha,blocked", [(DEPLOYED, False), ("b" * 40, True)])
def test_actual_deployment_reader_checks_main_sha(monkeypatch, main_sha, blocked):
    service = http_adapter()
    seen = []
    def gh(method, path, **kwargs):
        seen.append(path)
        return HttpResponse({"object": {"sha": main_sha}})
    service._gh = gh
    if blocked:
        with pytest.raises(apply.ApplyBlocked, match="live_main_commit_mismatch"):
            service.verify_deployment(DEPLOYED)
    else:
        service.verify_deployment(DEPLOYED)
    assert seen == ["/git/ref/heads/main"]


@pytest.mark.parametrize("workflow,status", [
    (apply.RUN_ONE_WORKFLOW, status) for status in sorted(apply.ACTIVE_RUN_STATUSES)
] + [(".github/workflows/retry-runner-failures.yml", "waiting"),
     (".github/workflows/tech-drawn-runner-test.yml", "requested")])
def test_active_sender_or_hidden_replay_run_blocks(monkeypatch, workflow, status):
    service = http_adapter()
    document = http_barrier_document()
    run = {"id": 919, "workflow_id": document["github_reads"]["workflow_ids"][workflow],
           "status": status}
    configure_mocked_barrier_reads(service, monkeypatch, document, active_run=run,
                                   unknown_path=workflow)
    parsed = apply.validate_barrier_document(
        document, expected_head_oid=HEAD, expected_deployed_sha=DEPLOYED,
        reviewed_plan_sha256=document["reviewed_plan_sha256"], service_id=service.service_id,
        public_origin=service.public_url, now=NOW)
    with pytest.raises(apply.ApplyBlocked, match="relevant_workflow_activity_present"):
        service.verify_barrier(document, parsed, HEAD, DEPLOYED, now=NOW)


def test_missing_receiver_endpoint_is_specific_ingress_block(monkeypatch):
    service = http_adapter()
    document = http_barrier_document()
    configure_mocked_barrier_reads(service, monkeypatch, document, render_status="missing")
    parsed = apply.validate_barrier_document(
        document, expected_head_oid=HEAD, expected_deployed_sha=DEPLOYED,
        reviewed_plan_sha256=document["reviewed_plan_sha256"], service_id=service.service_id,
        public_origin=service.public_url, now=NOW)
    with pytest.raises(apply.ApplyBlocked, match="receiver_ingress_hold_unverified"):
        service.verify_barrier(document, parsed, HEAD, DEPLOYED, now=NOW)


@pytest.mark.parametrize("kwargs", [
    {"unclassified_path": ".github/workflows/new-hidden-replay.yml"},
    {"inventory_total_delta": 1},
])
def test_unclassified_or_incomplete_workflow_inventory_blocks(monkeypatch, kwargs):
    service = http_adapter()
    document = http_barrier_document()
    configure_mocked_barrier_reads(service, monkeypatch, document, **kwargs)
    with pytest.raises(apply.ApplyBlocked, match="relevant_workflow_inventory_unavailable|unclassified_or_incomplete_workflow_inventory"):
        service._verify_actions_quiet()


def test_idle_receiver_without_enforced_ingress_hold_blocks(monkeypatch):
    service = http_adapter()
    document = http_barrier_document()
    configure_mocked_barrier_reads(service, monkeypatch, document,
                                   render_status=receiver_status(document, enforced=False))
    parsed = apply.validate_barrier_document(
        document, expected_head_oid=HEAD, expected_deployed_sha=DEPLOYED,
        reviewed_plan_sha256=document["reviewed_plan_sha256"], service_id=service.service_id,
        public_origin=service.public_url, now=NOW)
    with pytest.raises(apply.ApplyBlocked, match="receiver_ingress_hold_unverified"):
        service.verify_barrier(document, parsed, HEAD, DEPLOYED, now=NOW)


@pytest.mark.parametrize("mutate", [
    lambda doc: doc["github_reads"].update(runs_at=(NOW - timedelta(minutes=2)).isoformat()),
    lambda doc: doc["github_reads"]["workflow_ids"].pop(apply.RUN_ONE_WORKFLOW),
    lambda doc: doc["scope"].append("manual"),
])
def test_stale_or_incomplete_barrier_evidence_blocks(mutate):
    doc = http_barrier_document()
    mutate(doc)
    with pytest.raises(apply.ApplyBlocked):
        apply.validate_barrier_document(
            doc, expected_head_oid=HEAD, expected_deployed_sha=DEPLOYED,
            reviewed_plan_sha256=doc["reviewed_plan_sha256"], service_id="srv-fixture01",
            public_origin="https://fixture.render.example", now=NOW)


def test_restart_or_deployment_observation_drift_blocks(monkeypatch):
    service = http_adapter()
    document = http_barrier_document()
    status = receiver_status(document)
    status["latest_restart_at"] = (NOW - timedelta(minutes=4)).isoformat()
    configure_mocked_barrier_reads(service, monkeypatch, document, render_status=status)
    parsed = apply.validate_barrier_document(
        document, expected_head_oid=HEAD, expected_deployed_sha=DEPLOYED,
        reviewed_plan_sha256=document["reviewed_plan_sha256"], service_id=service.service_id,
        public_origin=service.public_url, now=NOW)
    with pytest.raises(apply.ApplyBlocked, match="receiver_ingress_hold_unverified"):
        service.verify_barrier(document, parsed, HEAD, DEPLOYED, now=NOW)


def invoke(plan, digest, services, doc=None):
    doc = deepcopy(doc or barrier())
    doc["reviewed_plan_sha256"] = digest
    return apply.apply_reviewed_plan(
        plan, doc, expected_head_oid=HEAD,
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


def test_expected_head_cas_conflict_stops_without_mutation_or_retry(reviewed, private_snapshot):
    plan, digest = reviewed
    services = FakeServices(private_snapshot, plan)
    services.cas_conflict = True
    with pytest.raises(apply.ApplyBlocked, match="commit_outcome_unknown_stop_without_retry"):
        invoke(plan, digest, services)
    assert services.mutations == 0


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
    expired["reviewed_plan_sha256"] = digest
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

