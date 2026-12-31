import json
from datetime import datetime, timezone

import pytest

import scripts.agentic_parallel_dispatch as module

REAL_PENDING_SOLVER_RUN_EXISTS = module._pending_solver_run_exists


@pytest.fixture(autouse=True)
def restore_dispatch_bindings(monkeypatch):
    # main() configures the standalone controller; keep those bindings local
    # to each test when several controller modules share one Python process.
    for attribute in ("issue_comments", "open_agentic_issues", "next_strategy"):
        monkeypatch.setattr(module.agentic, attribute, getattr(module.agentic, attribute))
    # Tests that exercise main() opt in to the pending-run guard explicitly.
    monkeypatch.setattr(module, "_pending_solver_run_exists", lambda *args: False)


def _issue(number: int, created_at: str, *, labels=(), body=""):
    return {
        "number": number,
        "created_at": created_at,
        "body": body,
        "labels": [{"name": label} for label in labels],
    }


@pytest.mark.parametrize("status", ["queued", "in_progress", "waiting", "pending", "requested"])
@pytest.mark.parametrize("workflow", [
    "genesis-agentic-strategy-worker.yml",
    "genesis-deepseek-agentic-solver.yml",
    "genesis-bounded-repair-worker.yml",
])
def test_live_worker_with_dynamic_run_name_prevents_reservation_reclaim(monkeypatch, status, workflow):
    def request(repository, token, method, path, *args):
        return {"total_count": 1, "workflow_runs": [{
            "name": "Issue #867 — evidence_first",
            "event": "workflow_dispatch",
            "path": f".github/workflows/{workflow}@refs/heads/main",
        }]} if f"status={status}&" in path else {"total_count": 0, "workflow_runs": []}

    monkeypatch.setattr(module.agentic, "request", request)
    monkeypatch.setattr(module.policy, "_all_open_issues_fifo", lambda *args: pytest.fail("live worker must keep its reservation"))
    assert module._live_agentic_worker_exists("owner/repo", "token")
    assert module._reclaim_stale_sequential_reservation("owner/repo", "token") == []


def test_unrelated_live_workflow_does_not_block_recovery(monkeypatch):
    monkeypatch.setattr(module.agentic, "request", lambda *args: {"total_count": 1, "workflow_runs": [{
        "name": "Genesis Agentic Lab Recovery",
        "event": "workflow_dispatch",
        "path": ".github/workflows/genesis-agentic-lab-recovery.yml",
    }]})
    assert not module._live_agentic_worker_exists("owner/repo", "token")


def test_push_baseline_validation_does_not_block_recovery(monkeypatch):
    monkeypatch.setattr(module.agentic, "request", lambda *args: {"total_count": 1, "workflow_runs": [{
        "name": "Issue #validation — push",
        "event": "push",
        "path": ".github/workflows/genesis-agentic-strategy-worker.yml",
    }]})
    assert not module._live_agentic_worker_exists("owner/repo", "token")


def test_legacy_dispatched_worker_name_keeps_reservation(monkeypatch):
    monkeypatch.setattr(module.agentic, "request", lambda *args: {"total_count": 1, "workflow_runs": [{
        "name": "Genesis DeepSeek Agentic Solver",
        "event": "workflow_dispatch",
    }]})
    assert module._live_agentic_worker_exists("owner/repo", "token")


def test_actions_visibility_failure_keeps_worker_reservation(monkeypatch):
    def unavailable(*args):
        raise RuntimeError("Actions unavailable")

    monkeypatch.setattr(module.agentic, "request", unavailable)
    assert module._live_agentic_worker_exists("owner/repo", "token")


def test_dependency_unlock_count_tracks_shared_capability_parent_links():
    issues = [
        _issue(100, "2026-09-20T00:00:00Z"),
        _issue(101, "2026-09-20T01:00:00Z"),
        _issue(200, "2026-09-20T02:00:00Z", labels=("genesis-capability-gap",)),
    ]
    comments = {
        100: [{"body": "<!-- genesis-capability-dependency:200 -->"}],
        101: [{"body": "<!-- genesis-capability-dependency:200 -->"}],
        200: [],
    }

    assert module._dependency_unlock_counts(issues, comments) == {200: 2}


def test_value_score_rewards_shared_capability_unlocks():
    now = datetime(2026, 9, 25, tzinfo=timezone.utc)
    capability = _issue(
        200,
        "2026-09-20T00:00:00Z",
        labels=("genesis-capability-gap",),
        body="<!-- genesis-capability-work:abc -->",
    )
    ordinary = _issue(201, "2026-09-20T00:00:00Z")

    cap = module._score_issue(capability, [], unlock_count=4, now=now)
    normal = module._score_issue(ordinary, [], unlock_count=0, now=now)

    assert cap["score"] > normal["score"]
    assert cap["breakdown"]["blocked_issues"] > 0


def test_age_component_prevents_old_work_from_permanent_starvation():
    now = datetime(2026, 9, 25, tzinfo=timezone.utc)
    old = _issue(1, "2026-08-01T00:00:00Z")
    fresh = _issue(2, "2026-09-24T23:00:00Z")

    old_score = module._score_issue(old, [], unlock_count=0, now=now)
    fresh_score = module._score_issue(fresh, [], unlock_count=0, now=now)

    assert old_score["breakdown"]["age"] > fresh_score["breakdown"]["age"]


def test_main_decomposes_targetless_work_before_parallel_dispatch(monkeypatch):
    issue = _issue(
        857,
        "2026-09-18T00:00:00Z",
        labels=("genesis-autonomous", "genesis-architecture-route"),
        body="Architecture work without an explicit target",
    )
    events: list[str] = []
    reads = {"count": 0}

    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "token")

    def open_issues(repository, token):
        reads["count"] += 1
        return [issue]

    monkeypatch.setattr(module.policy, "_all_open_issues_fifo", open_issues)
    monkeypatch.setattr(module.policy, "_restore_agentic_visibility", lambda *args: [])
    monkeypatch.setattr(module.agentic, "release_ready_capability_dependencies", lambda *args: [])
    def decompose_once(repository, token, issues):
        events.append("decompose")
        if len(events) == 1:
            return {
                "status": "decomposed",
                "issue_number": 857,
                "target": "scripts/capability_issue_priority_dispatch.py",
            }
        return {"status": "idle", "reason": "no_more_targetless_work"}

    monkeypatch.setattr(module.policy, "_decompose_oldest_issue", decompose_once)
    monkeypatch.setattr(module, "_active_issue_numbers", lambda *args: [])
    monkeypatch.setattr(module, "_parallel_routable_issues", lambda *args, **kwargs: [])
    monkeypatch.setattr(
        module.agentic,
        "reserve_and_dispatch",
        lambda *args: {"status": "idle", "reason": "test"},
    )

    assert module.main() == 0
    assert events == ["decompose", "decompose"]
    assert reads["count"] >= 2



def test_exhausted_backlog_is_ranked_before_fresh_higher_value_work(monkeypatch):
    exhausted = _issue(
        10,
        "2026-09-20T00:00:00Z",
        labels=("genesis-autonomous", "agentic-lab", "genesis-solver-exhausted"),
        body="- **Target:** `genesis/example.py`",
    )
    fresh = _issue(
        11,
        "2026-09-25T00:00:00Z",
        labels=("genesis-autonomous", "agentic-lab", "owner-priority"),
        body="- **Target:** `genesis/example.py`",
    )

    monkeypatch.setattr(module.policy, "_all_open_issues_fifo", lambda *args: [fresh, exhausted])
    monkeypatch.setattr(module.policy, "_all_issue_comments", lambda *args: [])
    monkeypatch.setattr(module.policy, "_actionable", lambda issue: True)
    monkeypatch.setattr(module.policy, "_infra_quarantined", lambda *args: False)
    monkeypatch.setattr(module.agentic, "safe_lane", lambda target: "generic")

    ordered = module._parallel_routable_issues("owner/repo", "token")
    assert [row["number"] for row in ordered[:2]] == [10, 11]



def test_capability_dependency_is_ranked_before_exhausted_parent(monkeypatch):
    capability = _issue(
        951,
        "2026-09-26T16:09:40Z",
        labels=("genesis-autonomous", "agentic-lab", "genesis-capability-gap"),
        body="<!-- genesis-capability-work:abc -->\n- **Target:** `genesis/github_issue_capability_builder.py`",
    )
    exhausted = _issue(
        857,
        "2026-09-18T00:00:00Z",
        labels=("genesis-autonomous", "agentic-lab", "genesis-solver-exhausted"),
        body="- **Target:** `scripts/capability_issue_priority_dispatch.py`",
    )
    parent = _issue(
        863,
        "2026-09-18T01:00:00Z",
        labels=("genesis-autonomous", "agentic-lab"),
        body="blocked parent",
    )
    comments = {
        951: [],
        857: [],
        863: [{"body": "<!-- genesis-capability-dependency:951 -->"}],
    }

    monkeypatch.setattr(module.policy, "_all_open_issues_fifo", lambda *args: [exhausted, parent, capability])
    monkeypatch.setattr(module.policy, "_all_issue_comments", lambda repository, token, number: comments[number])
    monkeypatch.setattr(module.policy, "_actionable", lambda issue: issue["number"] != 863)
    monkeypatch.setattr(module.policy, "_infra_quarantined", lambda *args: False)
    monkeypatch.setattr(module.agentic, "safe_lane", lambda target: "generic")

    ordered = module._parallel_routable_issues("owner/repo", "token")
    assert [row["number"] for row in ordered[:2]] == [951, 857]


def test_recovery_lane_is_reserved_and_selected_first(monkeypatch):
    active_dev = _issue(
        10,
        "2026-09-20T00:00:00Z",
        labels=("genesis-autonomous", "genesis-repair-in-progress"),
        body="- **Target:** `genesis/active.py`",
    )
    recovery = _issue(
        11,
        "2026-09-20T01:00:00Z",
        labels=("genesis-autonomous", "genesis-solver-exhausted"),
        body="- **Target:** `genesis/recovery.py`",
    )
    development = _issue(
        12,
        "2026-09-20T02:00:00Z",
        labels=("genesis-autonomous",),
        body="- **Target:** `genesis/development.py`",
    )
    monkeypatch.setattr(module.policy, "_all_open_issues_fifo", lambda *args: [active_dev, recovery, development])
    monkeypatch.setattr(module, "_parallel_routable_issues", lambda *args, **kwargs: [development, recovery])
    selected = module._lane_routable_issues("owner/repo", "token")
    assert [row["number"] for row in selected] == [11, 12]


def test_parallel_lane_skips_active_target_collision(monkeypatch):
    active_recovery = _issue(
        20,
        "2026-09-20T00:00:00Z",
        labels=("genesis-autonomous", "genesis-repair-in-progress", "genesis-solver-exhausted"),
        body="- **Target:** `genesis/recovery.py`",
    )
    active_dev = _issue(
        21,
        "2026-09-20T01:00:00Z",
        labels=("genesis-autonomous", "genesis-repair-in-progress"),
        body="- **Target:** `genesis/shared.py`",
    )
    collision = _issue(
        22,
        "2026-09-20T02:00:00Z",
        labels=("genesis-autonomous",),
        body="- **Target:** `genesis/shared.py`",
    )
    independent = _issue(
        23,
        "2026-09-20T03:00:00Z",
        labels=("genesis-autonomous",),
        body="- **Target:** `genesis/independent.py`",
    )
    monkeypatch.setattr(
        module.policy,
        "_all_open_issues_fifo",
        lambda *args: [active_recovery, active_dev, collision, independent],
    )
    monkeypatch.setattr(module, "_parallel_routable_issues", lambda *args, **kwargs: [collision, independent])
    selected = module._lane_routable_issues("owner/repo", "token")
    assert [row["number"] for row in selected] == [23]


def test_main_refills_six_bounded_lanes(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(module.policy, "_all_open_issues_fifo", lambda *args: [])
    monkeypatch.setattr(module.policy, "_restore_agentic_visibility", lambda *args: [])
    monkeypatch.setattr(module.policy, "_terminalize_non_actionable_issues", lambda *args: [])
    monkeypatch.setattr(module.agentic, "release_ready_capability_dependencies", lambda *args: [])
    monkeypatch.setattr(module.policy, "_decompose_oldest_issue", lambda *args: {"status": "idle"})
    monkeypatch.setattr(module, "_active_issue_numbers", lambda *args: [])

    dispatched = []
    def dispatch(*args):
        number = 100 + len(dispatched)
        dispatched.append(number)
        return {"status": "dispatched", "issue_number": number}

    monkeypatch.setattr(module.agentic, "reserve_and_dispatch", dispatch)
    assert module.main() == 0
    assert dispatched == [100, 101, 102, 103, 104, 105]
    assert module.MAX_PARALLEL == 6
    assert module.DEVELOPMENT_SLOTS == 4
    assert module.RECOVERY_SLOTS == 2


def test_legacy_sequential_entrypoint_uses_parallel_lane_selector(monkeypatch):
    expected = [_issue(31, "2026-09-20T00:00:00Z")]
    monkeypatch.setattr(module, "_lane_routable_issues", lambda *args: expected)
    assert module._sequential_routable_issues("owner/repo", "token") == expected


def test_main_skips_noop_candidate_and_continues_filling_lanes(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    candidates = [
        _issue(867, "2026-09-18T00:00:00Z", body="- **Target:** `genesis/health.py`"),
        _issue(992, "2026-09-29T00:00:00Z", body="- **Target:** `genesis/learned_capabilities.py`"),
        _issue(874, "2026-09-18T01:00:00Z", body="- **Target:** `genesis/capability_routing.py`"),
    ]

    monkeypatch.setattr(module.policy, "_all_open_issues_fifo", lambda *args: candidates)
    monkeypatch.setattr(module.policy, "_restore_agentic_visibility", lambda *args: [])
    monkeypatch.setattr(module.policy, "_terminalize_non_actionable_issues", lambda *args: [])
    monkeypatch.setattr(module.agentic, "release_ready_capability_dependencies", lambda *args: [])
    monkeypatch.setattr(module.policy, "_decompose_oldest_issue", lambda *args: {"status": "idle"})
    monkeypatch.setattr(module, "_active_issue_numbers", lambda *args: [])
    monkeypatch.setattr(module, "_parallel_routable_issues", lambda *args, **kwargs: candidates)

    seen = []
    def dispatch(repo, token):
        available = module.agentic.open_agentic_issues(repo, token)
        number = available[0]["number"] if available else 0
        seen.append(number)
        if number == 867:
            return {
                "status": "capability_escalation_already_ready",
                "issue_number": 867,
                "reason": "retry_pending_capability",
            }
        if number:
            return {"status": "dispatched", "issue_number": number}
        return {"status": "idle", "reason": "no_safely_routable_agentic_issue"}

    monkeypatch.setattr(module.agentic, "reserve_and_dispatch", dispatch)
    assert module.main() == 0
    assert seen[:3] == [867, 992, 874]


def test_visibility_restore_does_not_scan_comments_for_already_visible_issue(monkeypatch):
    issue = _issue(
        867,
        "2026-09-20T00:00:00Z",
        labels=("agentic-lab", "genesis-autonomous"),
    )

    monkeypatch.setattr(
        module.policy,
        "_infra_quarantined",
        lambda *args: pytest.fail("already-visible issue must not fetch quarantine comments"),
    )
    monkeypatch.setattr(
        module.agentic,
        "request",
        lambda *args, **kwargs: pytest.fail("already-visible issue must not write GitHub state"),
    )

    assert module.policy._restore_agentic_visibility("owner/repo", "token", [issue]) == []


def test_visibility_restore_checks_quarantine_only_when_repair_is_needed(monkeypatch):
    issue = _issue(
        868,
        "2026-09-20T00:00:00Z",
        labels=("genesis-autonomous",),
    )
    checked = []

    def quarantined(repository, token, number):
        checked.append(number)
        return True

    monkeypatch.setattr(module.policy, "_infra_quarantined", quarantined)
    monkeypatch.setattr(
        module.agentic,
        "request",
        lambda *args, **kwargs: pytest.fail("quarantined issue must not be relabeled"),
    )

    assert module.policy._restore_agentic_visibility("owner/repo", "token", [issue]) == []
    assert checked == [868]


def test_kernel_ready_issue_is_dispatchable(monkeypatch):
    ready = _issue(
        1108,
        "2026-10-24T20:30:17Z",
        labels=("genesis-autonomous", "agentic-lab"),
        body="- **Target:** `genesis/example.py`",
    )
    ready["updated_at"] = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(module.policy, "_all_open_issues_fifo", lambda *args: [ready])
    monkeypatch.setattr(module.policy, "_all_issue_comments", lambda *args: [])
    monkeypatch.setattr(module.policy, "_actionable", lambda issue: True)
    monkeypatch.setattr(module.agentic, "safe_lane", lambda target: "generic")

    selected = module._parallel_routable_issues("owner/repo", "token")
    assert [row["number"] for row in selected] == [1108]


@pytest.mark.parametrize("task_type", [
    "frontier_benchmark_measurement", "benchmark_measurement", "metric_measurement", "performance_indicator", "model_evaluation",
])
def test_measurement_cannot_take_a_parallel_repair_slot(monkeypatch, task_type):
    labels = ("genesis-autonomous", "agentic-lab")
    target = "- **Target:** `genesis/benchmark_execution.py`"
    now = datetime.now(timezone.utc).isoformat()
    measurement = _issue(376, now, labels=labels, body=f"- **Task type:** `{task_type}`\n{target}")
    repair = _issue(900, now, labels=labels, body=f"- **Task type:** `benchmark_runner_integration`\n{target}")
    for issue in (measurement, repair):
        issue["updated_at"] = now
    monkeypatch.setattr(module.policy, "_all_issue_comments", lambda *args: [])
    monkeypatch.setattr(module.agentic, "safe_lane", lambda target: "generic")
    monkeypatch.setattr(module.agentic_repair_probe, "should_skip_retry", lambda *args: False)
    monkeypatch.setattr(module, "DEVELOPMENT_SLOTS", 1)

    assert not module._lane_routable_issues("owner/repo", "token", all_open=[measurement])
    selected = module._lane_routable_issues("owner/repo", "token", all_open=[measurement, repair])
    assert selected == [repair]


def test_kernel_excludes_validating_and_verified_from_fresh_dispatch(monkeypatch):
    validating = _issue(
        1110,
        "2026-10-24T20:30:17Z",
        labels=("genesis-autonomous", "agentic-lab", "genesis-validating"),
        body="- **Target:** `genesis/validation.py`",
    )
    verified = _issue(
        1111,
        "2026-10-24T20:30:17Z",
        labels=("genesis-autonomous", "agentic-lab", "genesis-verified"),
        body="- **Target:** `genesis/closure.py`",
    )
    for issue in (validating, verified):
        issue["updated_at"] = datetime.now(timezone.utc).isoformat()

    monkeypatch.setattr(module.policy, "_all_open_issues_fifo", lambda *args: [validating, verified])
    monkeypatch.setattr(module.policy, "_all_issue_comments", lambda *args: [])
    monkeypatch.setattr(module.policy, "_actionable", lambda issue: True)
    monkeypatch.setattr(module.agentic, "safe_lane", lambda target: "generic")

    assert module._parallel_routable_issues("owner/repo", "token") == []


def test_kernel_stalled_ready_issue_enters_recovery_lane(monkeypatch):
    stalled = _issue(
        1112,
        "2026-10-20T00:00:00Z",
        labels=("genesis-autonomous", "agentic-lab"),
        body="- **Target:** `genesis/failure_memory.py`",
    )
    stalled["updated_at"] = "2026-10-20T00:00:00Z"

    monkeypatch.setattr(module.policy, "_all_open_issues_fifo", lambda *args: [stalled])
    monkeypatch.setattr(module, "_parallel_routable_issues", lambda *args, **kwargs: [stalled])

    selected = module._lane_routable_issues("owner/repo", "token")
    assert [row["number"] for row in selected] == [1112]
    assert module._is_recovery_issue(stalled) is True


def test_kernel_blocked_issue_enters_recovery_even_when_recent():
    blocked = _issue(
        1113,
        "2026-10-24T20:30:17Z",
        labels=("genesis-autonomous", "agentic-lab", "genesis-blocked"),
        body="- **Target:** `genesis/metrics.py`",
    )
    blocked["updated_at"] = datetime.now(timezone.utc).isoformat()
    assert module._is_recovery_issue(blocked) is True


def test_kernel_targetless_recovery_is_prioritized_for_decomposition(monkeypatch):
    ordinary = _issue(
        1100,
        "2026-10-24T18:00:00Z",
        labels=("genesis-autonomous",),
        body="Monitoring task without a target",
    )
    recovery = _issue(
        1109,
        "2026-10-24T20:30:19Z",
        labels=("genesis-autonomous", "agentic-lab"),
        body="Recovery task without a target",
    )
    ordinary["updated_at"] = "2026-10-20T00:00:00Z"
    recovery["updated_at"] = "2026-10-20T00:00:00Z"

    monkeypatch.setattr(module.policy, "_actionable", lambda issue: True)
    monkeypatch.setattr(module.agentic, "safe_lane", lambda target: bool(target))

    ordered = module._kernel_decomposition_order([ordinary, recovery])
    assert [row["number"] for row in ordered[:2]] == [1109, 1100]


def test_kernel_targetless_validating_issue_is_not_prioritized(monkeypatch):
    validating = _issue(
        1110,
        "2026-10-24T20:30:21Z",
        labels=("genesis-autonomous", "agentic-lab", "genesis-validating"),
        body="Validation work without target",
    )
    ready = _issue(
        1111,
        "2026-10-24T20:30:22Z",
        labels=("genesis-autonomous", "agentic-lab"),
        body="Ready work without target",
    )
    validating["updated_at"] = datetime.now(timezone.utc).isoformat()
    ready["updated_at"] = datetime.now(timezone.utc).isoformat()

    monkeypatch.setattr(module.policy, "_actionable", lambda issue: True)
    monkeypatch.setattr(module.agentic, "safe_lane", lambda target: bool(target))

    ordered = module._kernel_decomposition_order([validating, ready])
    assert ordered[0]["number"] == 1111


def test_lane_selector_excludes_noop_before_single_slot_limit(monkeypatch):
    first = _issue(
        867,
        "2026-09-18T00:00:00Z",
        labels=("genesis-autonomous",),
        body="- **Target:** `genesis/health.py`",
    )
    second = _issue(
        868,
        "2026-09-18T00:00:01Z",
        labels=("genesis-autonomous",),
        body="- **Target:** `genesis/next.py`",
    )
    monkeypatch.setattr(module, "RECOVERY_SLOTS", 1)
    monkeypatch.setattr(module, "DEVELOPMENT_SLOTS", 1)
    monkeypatch.setattr(module, "_parallel_routable_issues", lambda *args, **kwargs: [first, second])

    selected = module._lane_routable_issues(
        "owner/repo",
        "token",
        all_open=[first, second],
        excluded_issue_numbers={867},
    )

    assert [row["number"] for row in selected] == [868]


def test_recovery_lane_remains_available_while_development_worker_is_active(monkeypatch):
    active_dev = _issue(
        1000,
        "2026-09-29T13:02:35Z",
        labels=("genesis-autonomous", "genesis-repair-in-progress"),
        body="- **Target:** `genesis/development.py`",
    )
    recovery = _issue(
        1109,
        "2026-10-24T20:30:19Z",
        labels=("genesis-autonomous", "agentic-lab", "genesis-blocked"),
        body="- **Target:** `genesis/recovery.py`",
    )
    active_dev["updated_at"] = datetime.now(timezone.utc).isoformat()
    recovery["updated_at"] = datetime.now(timezone.utc).isoformat()

    monkeypatch.setattr(module, "DEVELOPMENT_SLOTS", 1)
    monkeypatch.setattr(module, "RECOVERY_SLOTS", 1)
    monkeypatch.setattr(module, "_parallel_routable_issues", lambda *args, **kwargs: [recovery])

    selected = module._lane_routable_issues(
        "owner/repo",
        "token",
        all_open=[active_dev, recovery],
    )

    assert [row["number"] for row in selected] == [1109]


def test_kernel_priority_targetless_issue_is_decomposed_as_singleton(monkeypatch):
    ordinary = _issue(1100, "2026-10-24T18:00:00Z", labels=("genesis-autonomous",), body="ordinary")
    recovery = _issue(1109, "2026-10-24T20:30:19Z", labels=("genesis-autonomous", "agentic-lab"), body="recovery")
    ordinary["updated_at"] = "2026-10-20T00:00:00Z"
    recovery["updated_at"] = "2026-10-20T00:00:00Z"
    monkeypatch.setattr(module.policy, "_actionable", lambda issue: True)
    monkeypatch.setattr(module.agentic, "safe_lane", lambda target: bool(target))
    seen = []
    def decompose(repository, token, issues):
        seen.append([row["number"] for row in issues])
        return {"status": "decomposed", "issue_number": issues[0]["number"], "target": "genesis/recovery.py"}
    monkeypatch.setattr(module.policy, "_decompose_oldest_issue", decompose)

    result = module._decompose_kernel_priority_issue("owner/repo", "token", [ordinary, recovery])

    assert seen == [[1109]]
    assert result["issue_number"] == 1109


def test_kernel_priority_routing_failure_is_recorded(monkeypatch):
    recovery = _issue(1109, "2026-10-24T20:30:19Z", labels=("genesis-autonomous", "agentic-lab"), body="recovery")
    recovery["updated_at"] = "2026-10-20T00:00:00Z"
    monkeypatch.setattr(module.policy, "_actionable", lambda issue: True)
    monkeypatch.setattr(module.agentic, "safe_lane", lambda target: bool(target))
    monkeypatch.setattr(module.policy, "_decompose_oldest_issue", lambda *args: {"status": "idle", "reason": "test_skip"})
    monkeypatch.setattr(module.agentic, "issue_comments", lambda *args: [])
    writes = []
    monkeypatch.setattr(module.agentic, "request", lambda *args: writes.append(args) or {})

    result = module._decompose_kernel_priority_issue("owner/repo", "token", [recovery])

    assert result == {"status": "routing_failed", "issue_number": 1109, "reason": "test_skip"}
    assert any("Genesis Kernel routing failure" in str(args[-1]) for args in writes)

def test_kernel_targetless_tie_uses_least_recently_touched_issue(monkeypatch):
    older_reprocessed = _issue(1100, "2026-10-24T18:00:00Z", labels=("genesis-autonomous", "agentic-lab"), body="monitoring")
    later_untouched = _issue(1109, "2026-10-24T20:30:19Z", labels=("genesis-autonomous", "agentic-lab"), body="recovery")
    older_reprocessed["updated_at"] = "2026-10-27T15:00:00Z"
    later_untouched["updated_at"] = "2026-10-24T20:30:19Z"
    monkeypatch.setattr(module.policy, "_actionable", lambda issue: True)
    monkeypatch.setattr(module.agentic, "safe_lane", lambda target: bool(target))

    ordered = module._kernel_decomposition_order([older_reprocessed, later_untouched])

    assert [row["number"] for row in ordered[:2]] == [1109, 1100]


def test_recent_noop_cooldown_temporarily_removes_candidate(monkeypatch):
    cooled = _issue(867, "2026-09-18T00:00:00Z", labels=("genesis-autonomous",), body="- **Target:** `genesis/health.py`")
    next_issue = _issue(1109, "2026-10-24T20:30:19Z", labels=("genesis-autonomous", "agentic-lab"), body="- **Target:** `genesis/recovery.py`")
    for issue in (cooled, next_issue):
        issue["updated_at"] = "2026-10-20T00:00:00Z"
    comments = {
        867: [{"body": module.NOOP_COOLDOWN_MARKER, "created_at": datetime.now(timezone.utc).isoformat()}],
        1109: [],
    }
    monkeypatch.setattr(module.policy, "_all_open_issues_fifo", lambda *args: [cooled, next_issue])
    monkeypatch.setattr(module.policy, "_all_issue_comments", lambda repository, token, number: comments[number])
    monkeypatch.setattr(module.policy, "_actionable", lambda issue: True)
    monkeypatch.setattr(module.agentic, "safe_lane", lambda target: "generic")

    ordered = module._parallel_routable_issues("owner/repo", "token")

    assert [row["number"] for row in ordered] == [1109]


def test_noop_cooldown_marker_is_recorded_once_per_window(monkeypatch):
    comments = {867: []}
    writes = []
    monkeypatch.setattr(module.policy, "_all_issue_comments", lambda *args: comments[867])
    monkeypatch.setattr(module.agentic, "request", lambda *args: writes.append(args) or {})

    module._record_noop_cooldown(
        "owner/repo", "token", 867,
        status="capability_already_ready",
        reason="strategy_set_exhausted",
        comments_cache=comments,
    )
    module._record_noop_cooldown(
        "owner/repo", "token", 867,
        status="capability_already_ready",
        reason="strategy_set_exhausted",
        comments_cache=comments,
    )

    assert len(writes) == 1
    assert module.NOOP_COOLDOWN_MARKER in str(writes[0][-1])

@pytest.mark.parametrize("status,expected", [("queued", True), ("waiting", True), ("in_progress", False)])
def test_pending_solver_run_detection_ignores_running_workers(monkeypatch, status, expected):
    def request(_repo, _token, _method, path):
        if f"status={status}" in path:
            return {"total_count": 1, "workflow_runs": [{
                "event": "workflow_dispatch",
                "path": ".github/workflows/genesis-agentic-strategy-worker.yml@refs/heads/main",
            }]}
        return {"total_count": 0, "workflow_runs": []}

    monkeypatch.setattr(module.agentic, "request", request)
    assert module._live_agentic_worker_exists("o/r", "t", statuses=module.WAITING_RUN_STATUSES) is expected


def test_main_does_not_dispatch_over_a_waiting_solver_run(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(module.policy, "_all_open_issues_fifo", lambda *args: [])
    monkeypatch.setattr(module.policy, "_restore_agentic_visibility", lambda *args: [])
    monkeypatch.setattr(module.policy, "_terminalize_non_actionable_issues", lambda *args: [])
    monkeypatch.setattr(module.agentic, "release_ready_capability_dependencies", lambda *args: [])
    monkeypatch.setattr(module.policy, "_decompose_oldest_issue", lambda *args: {"status": "idle"})
    monkeypatch.setattr(module, "_active_issue_numbers", lambda *args: [])
    monkeypatch.setattr(module, "_pending_solver_run_exists", lambda *args: True)

    dispatched = []
    monkeypatch.setattr(
        module.agentic,
        "reserve_and_dispatch",
        lambda *args: dispatched.append(1) or {"status": "dispatched", "issue_number": 1},
    )
    assert module.main() == 0
    assert dispatched == []



@pytest.mark.parametrize(
    ("scenario", "expected"),
    [
        ("queued", {"reason": "solver_waiting", "query_status": "queued", "run_id": 123}),
        ("unavailable", {"reason": "github_lookup_failed", "query_status": "waiting"}),
        ("malformed", {"reason": "github_response_invalid", "query_status": "waiting"}),
        ("missing_runs", {"reason": "github_response_invalid", "query_status": "waiting"}),
        ("empty_response", {"reason": "github_response_invalid", "query_status": "waiting"}),
        ("missing_count", {"reason": "github_response_invalid", "query_status": "waiting"}),
        ("null_count", {"reason": "github_response_invalid", "query_status": "waiting"}),
        ("bool_count", {"reason": "github_response_invalid", "query_status": "waiting"}),
        ("negative_count", {"reason": "github_response_invalid", "query_status": "waiting"}),
        ("fractional_count", {"reason": "github_response_invalid", "query_status": "waiting"}),
        ("count_mismatch", {"reason": "github_response_invalid", "query_status": "waiting"}),
        ("missing_event", {"reason": "github_response_invalid", "query_status": "waiting"}),
        ("missing_workflow", {"reason": "github_response_invalid", "query_status": "waiting"}),
        ("ambiguous_workflow_name", {"reason": "github_response_invalid", "query_status": "waiting"}),
        ("empty_queue", {"reason": "no_waiting_solver"}),
        ("truncated", {"reason": "github_results_truncated", "query_status": "waiting"}),
        ("clear", {"reason": "no_waiting_solver"}),
    ],
)
def test_main_reports_pending_solver_check_without_changing_safety(
    monkeypatch, capsys, scenario, expected
):
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/repo")
    monkeypatch.setenv("GITHUB_TOKEN", "token")
    monkeypatch.setattr(module.policy, "_all_open_issues_fifo", lambda *args: [])
    monkeypatch.setattr(module.policy, "_restore_agentic_visibility", lambda *args: [])
    monkeypatch.setattr(module.policy, "_terminalize_non_actionable_issues", lambda *args: [])
    monkeypatch.setattr(module.agentic, "release_ready_capability_dependencies", lambda *args: [])
    monkeypatch.setattr(module.policy, "_decompose_oldest_issue", lambda *args: {"status": "idle"})
    monkeypatch.setattr(
        module, "_pending_solver_run_exists", REAL_PENDING_SOLVER_RUN_EXISTS
    )

    def request(_repo, _token, method, path):
        assert method == "GET"
        if scenario == "queued" and "status=queued" in path:
            return {"total_count": 1, "workflow_runs": [{
                "id": 123,
                "event": "workflow_dispatch",
                "path": ".github/workflows/genesis-deepseek-agentic-solver.yml",
            }]}
        if "status=waiting" in path:
            if scenario == "unavailable":
                raise RuntimeError("sensitive upstream detail must not be logged")
            if scenario == "malformed":
                return {"workflow_runs": None}
            if scenario == "missing_runs":
                return {"total_count": 0}
            if scenario == "empty_response":
                return {}
            invalid = {
                "missing_count": {"workflow_runs": []},
                "null_count": {"total_count": None, "workflow_runs": []},
                "bool_count": {"total_count": False, "workflow_runs": []},
                "negative_count": {"total_count": -1, "workflow_runs": []},
                "fractional_count": {"total_count": 0.5, "workflow_runs": []},
                "count_mismatch": {"total_count": 0, "workflow_runs": [{"event": "push"}]},
                "missing_event": {"total_count": 1, "workflow_runs": [{}]},
                "missing_workflow": {"total_count": 1, "workflow_runs": [{"event": "workflow_dispatch"}]},
                "ambiguous_workflow_name": {"total_count": 1, "workflow_runs": [{
                    "event": "workflow_dispatch", "name": "Issue #867 — evidence_first",
                }]},
            }
            if scenario in invalid:
                return invalid[scenario]
            if scenario == "truncated":
                return {"total_count": 101, "workflow_runs": []}
        if scenario == "empty_queue":
            return {"total_count": 0, "workflow_runs": []}
        # A waiting, unrelated workflow must not block this solver queue.
        return {"total_count": 1, "workflow_runs": [{
            "id": 456,
            "event": "workflow_dispatch",
            "path": ".github/workflows/gene-pulse.yml",
        }]}

    attempted = []
    monkeypatch.setattr(module.agentic, "request", request)
    monkeypatch.setattr(
        module.agentic, "reserve_and_dispatch",
        lambda *args: attempted.append(True) or {"status": "idle"},
    )
    assert module.main() == 0
    output = capsys.readouterr().out
    result = json.loads(output.splitlines()[-1])
    assert result["pending_solver_check"] == expected
    queue_clear = scenario in {"clear", "empty_queue"}
    assert result["pending_solver_run_blocked_dispatch"] is (not queue_clear)
    assert attempted == ([True] if queue_clear else [])
    assert "sensitive upstream detail" not in output


@pytest.mark.parametrize("bad_payload", [
    {"workflow_runs": []},
    {"total_count": 1, "workflow_runs": [{}]},
    {"total_count": 1, "workflow_runs": [{"event": "workflow_dispatch", "name": {}}]},
])
def test_unknown_queue_preserves_stale_reservation(monkeypatch, bad_payload):
    stale = _issue(384, "2026-09-20T00:00:00Z", labels=("genesis-repair-in-progress",))
    stale["updated_at"] = "2026-09-20T00:00:00Z"
    monkeypatch.setattr(module.agentic, "request", lambda *args: bad_payload)
    monkeypatch.setattr(module.agentic, "remove_label", lambda *args: pytest.fail("unknown is not empty"))
    assert module._reclaim_orphaned_reservations("owner/repo", "token", [stale]) == []


def test_reclaim_old_384_reservation_while_other_issue_worker_is_running(monkeypatch):
    """One unrelated worker must not monopolize an abandoned Issue #384 label."""
    current = datetime.now(timezone.utc)
    stale = _issue(
        384, "2026-09-20T00:00:00Z",
        labels=("genesis-autonomous", "genesis-repair-in-progress", "agentic-lab"),
    )
    stale["updated_at"] = "2026-09-20T00:00:00Z"
    removed = []

    def request(repo, token, method, path, *args):
        if path.startswith("/actions/runs?"):
            if "status=in_progress" in path:
                return {"total_count": 1, "workflow_runs": [{
                    "name": "Genesis Agentic Strategy Worker",
                    "display_title": "Issue #386 — evidence_first",
                    "event": "workflow_dispatch",
                    "path": ".github/workflows/genesis-agentic-strategy-worker.yml@refs/heads/main",
                }]}
            return {"total_count": 0, "workflow_runs": []}
        raise AssertionError(path)

    monkeypatch.setattr(module.agentic, "request", request)
    monkeypatch.setattr(module.agentic, "remove_label", lambda repo, token, number, label: removed.append((number, label)))
    assert module._reclaim_orphaned_reservations("owner/repo", "token", [stale]) == [384]
    assert (384, "genesis-repair-in-progress") in removed


def test_matching_issue_worker_retains_stale_reservation(monkeypatch):
    stale = _issue(384, "2026-09-20T00:00:00Z", labels=("genesis-repair-in-progress",))
    stale["updated_at"] = "2026-09-20T00:00:00Z"

    def request(repo, token, method, path, *args):
        return {"total_count": 1, "workflow_runs": [{
            "name": "Genesis Agentic Strategy Worker",
            "display_title": "Issue #384 — alternative_implementation",
            "event": "workflow_dispatch",
            "path": ".github/workflows/genesis-agentic-strategy-worker.yml",
        }]} if "status=in_progress" in path else {"total_count": 0, "workflow_runs": []}

    monkeypatch.setattr(module.agentic, "request", request)
    monkeypatch.setattr(module.agentic, "remove_label", lambda *args: pytest.fail("must not release owned reservation"))
    assert module._reclaim_orphaned_reservations("owner/repo", "token", [stale]) == []


@pytest.mark.parametrize("run", [
    {"name": "Genesis DeepSeek Agentic Solver", "event": "workflow_dispatch"},
    {"name": "Genesis Agentic Strategy Worker", "event": "workflow_dispatch",
     "display_title": "unknown custom run"},
])
def test_unknown_live_worker_identity_blocks_unsafe_reclaim(monkeypatch, run):
    stale = _issue(384, "2026-09-20T00:00:00Z", labels=("genesis-repair-in-progress",))
    stale["updated_at"] = "2026-09-20T00:00:00Z"
    monkeypatch.setattr(module.agentic, "request", lambda *args: {"total_count": 1, "workflow_runs": [run]})
    monkeypatch.setattr(module.agentic, "remove_label", lambda *args: pytest.fail("must preserve on ambiguity"))
    assert module._reclaim_orphaned_reservations("owner/repo", "token", [stale]) == []


def test_truncated_actions_run_list_preserves_reservation(monkeypatch):
    stale = _issue(384, "2026-09-20T00:00:00Z", labels=("genesis-repair-in-progress",))
    stale["updated_at"] = "2026-09-20T00:00:00Z"
    monkeypatch.setattr(module.agentic, "request", lambda *args: {
        "total_count": 101,
        "workflow_runs": [{"name": "Unrelated", "event": "workflow_dispatch"}],
    })
    monkeypatch.setattr(module.agentic, "remove_label", lambda *args: pytest.fail("must preserve incomplete visibility"))
    assert module._reclaim_orphaned_reservations("owner/repo", "token", [stale]) == []


def test_issue_number_match_is_exact_not_prefix(monkeypatch):
    monkeypatch.setattr(module.agentic, "request", lambda *args: {
        "total_count": 1,
        "workflow_runs": [{
            "name": "Genesis Agentic Strategy Worker",
            "display_title": "Issue #3840 — evidence_first",
            "event": "workflow_dispatch",
            "path": ".github/workflows/genesis-agentic-strategy-worker.yml",
        }],
    })
    assert not module._live_agentic_worker_exists("owner/repo", "token", issue_number=384)
    assert module._live_agentic_worker_exists("owner/repo", "token", issue_number=3840)


def test_incomplete_architecture_route_cannot_starve_one_slot_lane(monkeypatch, tmp_path, capsys):
    target = "genesis/architecture_extensions/new_module.py"
    architecture = _issue(1127, "2026-01-01T00:00:00Z", labels=("genesis-autonomous",), body=(
        f"- **Target:** `{target}`\n"
        "- **Task type:** `architecture_expansion`\n"
        f"- **Architecture new target:** `{target}`\n"
    ))
    ordinary = _issue(43, "2026-01-02T00:00:00Z", body="- **Target:** `genesis/example.py`\n")
    issues = [architecture, ordinary]
    monkeypatch.setattr(module.agentic, "ROOT", tmp_path)
    monkeypatch.setattr(module, "DEVELOPMENT_SLOTS", 1)
    monkeypatch.setattr(module, "_parallel_routable_issues", lambda *args, **kwargs: issues)

    assert module._lane_routable_issues("owner/repo", "token", all_open=issues) == [ordinary]
    assert "architecture_creation_route_missing" in capsys.readouterr().out

    architecture["body"] += "<!-- genesis-architecture-plan:existing-plan -->\n"
    architecture["labels"].append({"name": "genesis-architecture-route"})
    assert module._lane_routable_issues("owner/repo", "token", all_open=issues) == [architecture]


def test_transient_truncated_live_listing_is_rechecked(monkeypatch):
    responses = iter([
        {"total_count": 1, "workflow_runs": []},
        {"total_count": 0, "workflow_runs": []},
    ])
    monkeypatch.setattr(module.agentic, "request", lambda *args: next(responses))
    assert not module._live_agentic_worker_exists("o/r", "t", statuses=("queued",))


@pytest.mark.parametrize("case,expected", [("unrelated", False), ("worker", True), ("duplicate", True), ("changed_count", True), ("short_page", True)])
def test_paginated_live_listing_is_complete_before_clear(monkeypatch, case, expected):
    def row(number, path="gene-pulse.yml"):
        return {"id": number, "event": "workflow_dispatch", "path": f".github/workflows/{path}"}

    def request(_repo, _token, _method, path):
        if "page=2" not in path:
            return {"total_count": 101, "workflow_runs": [row(n) for n in range(1, 101)]}
        final = row(1 if case == "duplicate" else 101,
                    "genesis-agentic-strategy-worker.yml" if case == "worker" else "gene-pulse.yml")
        return {"total_count": 102 if case == "changed_count" else 101,
                "workflow_runs": [] if case == "short_page" else [final]}

    monkeypatch.setattr(module.agentic, "request", request)
    assert module._live_agentic_worker_exists("o/r", "t", statuses=("queued",)) is expected


@pytest.mark.parametrize("scenario,expected", [
    ("clear", False), ("scoped_worker", True), ("partial_worker", True),
    ("scoped_truncated", True), ("scoped_error", True), ("wrong_scope", True),
])
def test_truncated_repository_queue_falls_back_to_all_solver_workflows(monkeypatch, scenario, expected):
    files = ["genesis-agentic-strategy-worker.yml", "genesis-deepseek-agentic-solver.yml",
             "genesis-bounded-repair-worker.yml"]
    queried = set()

    def row(filename):
        return {"id": 42, "event": "workflow_dispatch", "path": f".github/workflows/{filename}"}

    def request(_repo, _token, _method, path):
        if path.startswith("/actions/runs?"):
            return {"total_count": 250, "workflow_runs": [row(
                files[0] if scenario == "partial_worker" else "gene-pulse.yml")]}
        filename = path.split("/")[3]
        queried.add(filename)
        if filename == files[-1]:
            if scenario == "scoped_worker":
                return {"total_count": 1, "workflow_runs": [row(filename)]}
            if scenario == "wrong_scope":
                return {"total_count": 1, "workflow_runs": [row("gene-pulse.yml")]}
            if scenario == "scoped_truncated":
                return {"total_count": 2, "workflow_runs": []}
            if scenario == "scoped_error":
                raise RuntimeError("lookup unavailable")
        return {"total_count": 0, "workflow_runs": []}

    monkeypatch.setattr(module.agentic, "request", request)
    assert module._live_agentic_worker_exists("o/r", "t", statuses=("queued",)) is expected
    assert queried == set(files)


def _retry_result(run, detail, minutes=1):
    from datetime import timedelta

    failure = {"provider_failure": {"validation": detail}}
    return {"user": {"login": "github-actions[bot]", "type": "Bot"},
            "created_at": (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(),
            "body": ("<!-- genesis-agentic-strategy-result:retry -->\n"
                     f"Agentic Lab strategy did not produce a verified promotion. Worker run: {run}.\n"
                     "<!-- genesis-agentic-failure-evidence -->\n```json\n" + json.dumps(failure) + "\n```")}


def test_identical_trusted_failures_yield_slot_to_another_issue(monkeypatch):
    now = datetime.now(timezone.utc).isoformat()
    labels = ("genesis-autonomous", "agentic-lab")
    rows = [_issue(n, now, labels=labels, body=f"- **Target:** `genesis/x{n}.py`") for n in (362, 910)]
    for row in rows:
        row["updated_at"] = now
    monkeypatch.setattr(module.agentic, "safe_lane", lambda target: "generic")
    monkeypatch.setattr(module.agentic_repair_probe, "should_skip_retry", lambda *a: False)
    monkeypatch.setattr(module, "DEVELOPMENT_SLOTS", 1)
    error = "uses undefined name `planner`"
    token = module.agentic.recovery_material_state_token(rows[0], "genesis/x362.py", [])
    state = {"user": {"login": "github-actions[bot]", "type": "Bot"},
             "body": f"{module.agentic.STABLE_STATE_PREFIX}{token} -->"}
    history = [state, _retry_result(77, error, 50), _retry_result(78, error)]
    selected = module._lane_routable_issues("owner/repo", "token", all_open=rows,
                                            comments_cache={362: history, 910: []})
    assert selected == [rows[1]]
    assert not module._lane_routable_issues("owner/repo", "token", all_open=rows[:1],
                                            comments_cache={362: history})
    rows[0]["body"] += "\nUpdated requirements"
    assert module._lane_routable_issues("owner/repo", "token", all_open=rows[:1],
                                        comments_cache={362: history}) == rows[:1]


def test_failure_pause_is_temporary_and_requires_distinct_matching_runs():
    a, b = _retry_result(7, "error A"), _retry_result(8, "error A")
    assert module._repeat_failure_pause([a, b])
    for other in (a, _retry_result(8, "error B"), _retry_result(8, "error A", 65),
                  dict(b, user={"login": "outsider", "type": "User"}),
                  dict(b, body="<!-- genesis-agentic-strategy-result:ok -->\nverified"),
                  dict(b, body="<!-- genesis-anti-stuck-state:new -->"),
                  dict(b, body="<!-- genesis-agentic-capability-release:1 -->")):
        assert not module._repeat_failure_pause([a, other])
    reset = dict(b, body="<!-- genesis-anti-stuck-state:new -->")
    assert not module._repeat_failure_pause([a, reset, b])


def test_same_failed_test_with_different_errors_resets_pause():
    name = "FAILED tests/test_alpha.py::test_update - "
    first = _retry_result(31, name + "NameError: counter\n1 failed in 0.31s")
    changed = _retry_result(32, name + "AssertionError: 4 != 7\n1 failed in 0.31s")
    repeated = _retry_result(33, name + "NameError: counter\n1 failed in 0.46s")
    assert not module._repeat_failure_pause([first, changed])
    assert module._repeat_failure_pause([first, repeated])


@pytest.mark.parametrize("status,paused", [
    ("repair_failed_validation", True),
    ("repair_rejected_scope", False),
    ("repair_rejected_test_only", False),
    ("candidate_push_failed", False),
])
def test_inherited_memory_does_not_count_as_a_new_failure(status, paused):
    def event(run, result):
        row = _retry_result(run, "irrelevant")
        prefix = row["body"].split("```json\n", 1)[0]
        evidence = {"repair_status": result,
                    "repair_memory": [{"outcome": "tests_failed", "validation": "FAILED tests/test_example.py::test_alpha"}]}
        row["body"] = prefix + "```json\n" + json.dumps(evidence) + "\n```"
        return row

    assert module._repeat_failure_pause([event(45, "repair_failed_validation"), event(46, status)]) is paused
