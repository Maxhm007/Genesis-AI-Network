from scripts.genesis_teammate import classify


def test_autonomous_issue_objective_routes_to_recovery_for_stuck_work():
    assert classify("Autonomous Genesis development task: workflow is stuck and retry failed") == "recovery"


def test_autonomous_issue_objective_routes_to_sentinel_for_validation():
    assert classify("Autonomous Genesis development task: validate test regression") == "sentinel"


def test_autonomous_issue_objective_routes_to_atlas_for_architecture():
    assert classify("Autonomous Genesis development task: redesign architecture") == "atlas"


def test_autonomous_issue_objective_defaults_to_forge():
    assert classify("Autonomous Genesis development task: implement bounded fix") == "forge"


def test_teammate_skips_owner_paused_issue(monkeypatch):
    import scripts.genesis_teammate as module
    paused = {'number': 867, 'title': 'Health controller', 'body': 'Fix health', 'labels': [{'name': 'genesis-owner-paused'}]}
    monkeypatch.setattr(module, 'open_development_issues', lambda: [paused])
    monkeypatch.setattr(module, 'autonomous_claim_exists', lambda number: False)
    assert module.select_autonomous_issue() is None


def test_autonomous_development_defers_saturated_unrelated_source_but_keeps_claim_record(monkeypatch, capsys):
    from scripts import genesis_teammate as module

    saturated = {"number": 1000, "comments": 2500, "labels": ["critical"]}
    eligible = {"number": 42, "comments": 2498, "title": "Fix ordinary regression"}
    events = []
    lookups = []
    monkeypatch.setattr(module, "CONFIG", {
        "rules": {"team_can_work_independently_for_genesis_development": True},
        "workspaces": {"nexus": 1, "forge": 2},
        "autonomous_assignment_log_issue": 1284,
        "workflows": {"forge": "forge.yml"},
    })
    monkeypatch.setattr(module, "request", lambda method, path: [])
    monkeypatch.setattr(module, "open_development_issues", lambda: [saturated, eligible])
    monkeypatch.setattr(module, "reconcile_legacy_team_tasks", lambda: [])
    monkeypatch.setattr(module, "autonomous_claim_exists", lambda number: lookups.append(number) or False)
    monkeypatch.setattr(module, "current_problem_context", lambda issue: "Incorrect output")

    def record_comment(number, body):
        if number == 1000:
            raise RuntimeError("GitHub API 403: Commenting is disabled on issues with more than 2500 comments")
        events.append(("comment", number, body))

    monkeypatch.setattr(module, "comment", record_comment)
    monkeypatch.setattr(module, "dispatch", lambda workflow, inputs: events.append(("dispatch", workflow, inputs)))
    module.autonomous_development("test-run")

    assert lookups == [42]
    assert [(kind, dest) for kind, dest, _ in events] == [
        ("comment", 42), ("comment", 1284), ("comment", 2), ("comment", 1284),
        ("dispatch", "forge.yml"), ("comment", 42), ("comment", 1284),
    ]
    assert events[4][2]["nexus_issue"] == "1"
    assert "pending:42:test-run" in events[3][2]
    assert "confirmed:42:test-run" in events[-1][2]
    assert module.CURRENT_PROBLEM_MARKER in events[0][2]
    assert "genesis-team-autonomous-claim:42" in events[-2][2]
    assert "#1000" in capsys.readouterr().out


def test_autonomous_selection_requires_space_for_both_source_comments(monkeypatch):
    from scripts import genesis_teammate as module

    monkeypatch.setattr(module, "open_development_issues", lambda: [
        {"number": 1, "comments": 2499, "labels": ["owner-priority"]},
        {"number": 2, "comments": 2498},
    ])
    monkeypatch.setattr(module, "autonomous_claim_exists", lambda number: False)
    assert module.select_autonomous_issue()["number"] == 2


def test_assignment_journal_cannot_be_selected_as_work(monkeypatch):
    from scripts import genesis_teammate as module

    monkeypatch.setattr(module, "CONFIG", {
        "workspaces": {"nexus": 1000},
        "autonomous_assignment_log_issue": 1284,
    })
    monkeypatch.setattr(module, "paged_get", lambda path: [
        {"number": 1000, "title": "Nexus"},
        {"number": 1284, "title": "Even if the journal is renamed"},
        {"number": 9, "title": "Normal ticket"},
    ])
    assert [issue["number"] for issue in module.open_development_issues()] == [9]


def test_autonomous_result_journal_does_not_change_owner_reply_destination(monkeypatch):
    from scripts import genesis_teammate as module

    monkeypatch.setattr(module, "CONFIG", {
        "workspaces": {"nexus": 1000, "scout": 1004},
        "autonomous_assignment_log_issue": 1284,
    })
    monkeypatch.setattr(module, "provider_reason", lambda *args: ("test", "Result"))
    monkeypatch.setattr(module, "next_handoff", lambda *args: None)
    messages = []
    monkeypatch.setattr(module, "comment", lambda number, body: messages.append((number, body)))
    module.agent_run("scout", "Inspect a report", "autonomous-9-123", 1000)
    module.agent_run("scout", "Inspect another report", "98765", 1000)
    assert [number for number, body in messages if "genesis-nexus-result:" in body] == [1284, 1000]
