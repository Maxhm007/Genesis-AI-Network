from datetime import datetime, timedelta, timezone

import scripts.nexus_autonomy_watchdog as module

NOW = datetime(2026, 10, 1, 14, 0, tzinfo=timezone.utc)


def _run(name: str, minutes_ago: int = 5, conclusion: str = "success") -> dict:
    return {
        "id": 1,
        "name": name,
        "status": "completed",
        "conclusion": conclusion,
        "updated_at": (NOW - timedelta(minutes=minutes_ago)).isoformat(),
    }


def _issue(number: int, labels=(), minutes_ago: int = 5) -> dict:
    return {
        "number": number,
        "state": "open",
        "labels": [{"name": label} for label in labels],
        "updated_at": (NOW - timedelta(minutes=minutes_ago)).isoformat(),
    }


def test_healthy_when_heartbeats_are_current_and_work_is_active():
    result = module.evaluate(
        team_run=_run(module.TEAM_WORKFLOW),
        agentic_run=_run(module.AGENTIC_WORKFLOW),
        issues=[
            _issue(10, labels=("genesis-autonomous", "genesis-working")),
        ],
        now=NOW,
    )
    assert result["healthy"] is True
    assert result["faults"] == []


def test_detects_stale_team_or_agentic_heartbeat():
    result = module.evaluate(
        team_run=_run(module.TEAM_WORKFLOW, minutes_ago=50),
        agentic_run=_run(module.AGENTIC_WORKFLOW, minutes_ago=90),
        issues=[],
        now=NOW,
    )
    assert result["healthy"] is False
    assert any(x.startswith("team_heartbeat_stale:") for x in result["faults"])
    assert any(x.startswith("agentic_lab_heartbeat_stale:") for x in result["faults"])


def test_detects_backlog_without_active_worker():
    result = module.evaluate(
        team_run=_run(module.TEAM_WORKFLOW),
        agentic_run=_run(module.AGENTIC_WORKFLOW),
        issues=[_issue(20, labels=("genesis-autonomous",), minutes_ago=30)],
        now=NOW,
    )
    assert result["healthy"] is False
    assert "actionable_backlog_has_no_active_autonomous_worker" in result["faults"]


def test_detects_stalled_autonomous_issue():
    result = module.evaluate(
        team_run=_run(module.TEAM_WORKFLOW),
        agentic_run=_run(module.AGENTIC_WORKFLOW),
        issues=[_issue(30, labels=("genesis-autonomous",), minutes_ago=120)],
        now=NOW,
    )
    assert result["healthy"] is False
    assert "stalled_autonomous_issues:30" in result["faults"]


def test_ignores_verified_or_non_actionable_issues():
    result = module.evaluate(
        team_run=_run(module.TEAM_WORKFLOW),
        agentic_run=_run(module.AGENTIC_WORKFLOW),
        issues=[
            _issue(40, labels=("genesis-autonomous", "genesis-verified"), minutes_ago=200),
            _issue(41, labels=("genesis-autonomous", "genesis-persistent"), minutes_ago=200),
        ],
        now=NOW,
    )
    assert result["healthy"] is True


def test_recent_issue_progress_prevents_false_no_worker_fault():
    result = module.evaluate(
        team_run=_run(module.TEAM_WORKFLOW),
        agentic_run=_run(module.AGENTIC_WORKFLOW),
        issues=[_issue(50, labels=("genesis-autonomous",), minutes_ago=8)],
        now=NOW,
        recent_progress_minutes=20,
    )
    assert result["healthy"] is True
    assert result["evidence"]["recent_progress_issues"] == [50]


def test_watchdog_repair_issue_does_not_count_against_itself():
    issue = _issue(60, labels=("genesis-autonomous", "agentic-lab"), minutes_ago=200)
    issue["title"] = module.TITLE
    issue["body"] = module.MARKER
    result = module.evaluate(
        team_run=_run(module.TEAM_WORKFLOW),
        agentic_run=_run(module.AGENTIC_WORKFLOW),
        issues=[issue],
        now=NOW,
    )
    assert result["healthy"] is True
    assert result["evidence"]["actionable_issue_count"] == 0


def test_watchdog_exposes_autonomy_kernel_outcome_metrics():
    result = module.evaluate(
        team_run=_run(module.TEAM_WORKFLOW),
        agentic_run=_run(module.AGENTIC_WORKFLOW),
        issues=[
            _issue(70, labels=("genesis-autonomous",), minutes_ago=10),
            _issue(71, labels=("genesis-autonomous", "genesis-validating"), minutes_ago=10),
        ],
        now=NOW,
    )
    kernel = result["evidence"]["autonomy_kernel"]
    assert kernel["ready_issue_numbers"] == [70]
    assert kernel["validating_issue_numbers"] == [71]
    assert kernel["autonomous_open_count"] == 2


def test_hourly_agentic_schedule_does_not_trigger_false_heartbeat_alarm():
    """An hourly planned wake should have a 20-minute grace period."""
    result = module.evaluate(
        team_run=_run(module.TEAM_WORKFLOW),
        agentic_run=_run(module.AGENTIC_WORKFLOW, minutes_ago=65),
        issues=[],
        now=NOW,
    )
    assert result["healthy"] is True
    assert not any(x.startswith("agentic_lab_heartbeat_stale:") for x in result["faults"])


def test_real_agentic_heartbeat_outage_still_detected():
    result = module.evaluate(
        team_run=_run(module.TEAM_WORKFLOW),
        agentic_run=_run(module.AGENTIC_WORKFLOW, minutes_ago=95),
        issues=[],
        now=NOW,
    )
    assert any(x.startswith("agentic_lab_heartbeat_stale:") for x in result["faults"])


def test_permanent_records_do_not_mask_a_stalled_repair():
    issues = [
        dict(_issue(1000), title="[Genesis Teammate] Nexus — Team Leader"),
        dict(_issue(1100), title="[Monitoring] Live Genesis Actions status report"),
        dict(_issue(1212), body="<!-- genesis-eve-continuous-ledger -->"),
        _issue(473, labels=("genesis-autonomous",), minutes_ago=200),
    ]
    for record in issues[:3]:
        record["labels"] = ["genesis-autonomous"]
    result = module.evaluate(
        team_run=_run(module.TEAM_WORKFLOW),
        agentic_run=_run(module.AGENTIC_WORKFLOW),
        issues=issues,
        now=NOW,
    )
    assert result["evidence"]["actionable_issues"] == [473]
    assert result["evidence"]["autonomy_kernel"]["autonomous_open_count"] == 1
    assert "actionable_backlog_has_no_active_autonomous_worker" in result["faults"]
    assert "stalled_autonomous_issues:473" in result["faults"]


def test_watchdog_issue_describes_heartbeat_recovery_in_plain_language(monkeypatch):
    from types import SimpleNamespace

    submitted = {}
    monkeypatch.setattr(module, "_issues", lambda *_: [])
    monkeypatch.setattr(
        module, "_latest_run", lambda _, workflow: _run(workflow, minutes_ago=100)
    )
    monkeypatch.setattr(module, "_dispatch", lambda *_: True)
    monkeypatch.setattr(module, "_comment_nexus", lambda *_: None)
    monkeypatch.setattr(module, "annotate_body", lambda body, _: body)

    def capture_submission(*args, **kwargs):
        submitted.update(kwargs)
        return SimpleNamespace(action="accepted")

    monkeypatch.setattr(module, "submit_agentic_candidate", capture_submission)
    module.check("test/genesis", now=NOW)

    headings = submitted["body"].splitlines()
    assert "- Restore the Genesis teammate heartbeat." in headings
    assert "- Restore the Agentic Lab recovery heartbeat." in headings
    assert not any(line.lstrip().startswith("queue.restore_") for line in headings)
    assert headings.count("### Objective") == 1


def test_team_wake_skips_existing_active_run(monkeypatch):
    calls = []
    monkeypatch.setattr(module, "_api", lambda *args: {
        "workflow_runs": [{"id": 42, "status": "queued", "event": "workflow_dispatch"}]
    })
    monkeypatch.setattr(module, "_run", lambda args: calls.append(args))
    assert module._dispatch("owner/repo", module.WORKFLOW_FILES[module.TEAM_WORKFLOW]) is True
    assert calls == []


def test_team_wake_fails_closed_when_queue_unknown(monkeypatch):
    calls = []

    def unavailable(*args):
        raise RuntimeError("queue unavailable")

    monkeypatch.setattr(module, "_api", unavailable)
    monkeypatch.setattr(module, "_run", lambda args: calls.append(args))
    assert module._dispatch("owner/repo", module.WORKFLOW_FILES[module.TEAM_WORKFLOW]) is False
    assert calls == []
