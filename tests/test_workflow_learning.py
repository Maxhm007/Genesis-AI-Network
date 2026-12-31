"""Test the loop without opening, editing or publishing any issues."""
import json
from types import SimpleNamespace

import pytest

from scripts import github_issue_autorepair as worker
from scripts import agentic_strategy_repair as strategy


def test_bounded_feedback_is_whole_recent_json_with_no_repeated_failures():
    history = [
        dict(attempt=i, validation=("long diagnostic " * 120) + str(i // 2),
             rejected_change="old code " * 160, outcome="tests_failed")
        for i in range(6)
    ]
    text = worker._repair_memory_feedback(history)
    assert len(text) <= worker.MAX_REPAIR_MEMORY_CONTEXT_CHARS
    rows = json.loads(text)
    assert [r["attempt"] for r in rows] == [1, 3, 5]
    assert rows[-1]["validation"].endswith("2")


def test_memory_redacts_provider_output_and_retains_error_class(monkeypatch):
    monkeypatch.setenv("DEMO_API_KEY", "synthetic-redaction-token")
    row = dict(attempt=1, validation="malformed JSON synthetic-redaction-token",
               rejected_change="synthetic-redaction-token", outcome="provider_error")
    saved = worker._decode_repair_memory(worker._encode_repair_memory([row]))
    text = worker._repair_memory_feedback(saved)
    assert "synthetic-redaction-token" not in str(saved) + text
    assert "malformed JSON" in text
    assert "strict JSON" in text


def test_retry_uses_previous_test_failure_without_reexecuting_same_code(tmp_path, monkeypatch):
    (tmp_path / "genesis").mkdir()
    src = "genesis/alpha.py"
    (tmp_path / src).write_text("VALUE = 1\n")
    proposals = iter([2, 2, 3])
    executions = []
    prompts = []

    def propose(*args, **kw):
        prompts.append(worker._repair_memory_feedback(kw["repair_memory"]))
        return SimpleNamespace(files={src: f"VALUE = {next(proposals)}\n"}, provider="test")

    def execute(p):
        executions.append(p["files"][src])
        ok = p["files"][src] == "VALUE = 3\n"
        return SimpleNamespace(tests_passed=ok, committed=ok, message="FAILED tests/test_alpha.py::test_value",
                               branch="fake", commit_sha=None)

    monkeypatch.setattr(worker, "propose_issue_repair", propose)
    monkeypatch.setattr(worker, "_restore_main_after_failed_candidate", lambda *a: None)
    history = []
    result = worker.solve_reported_issue({"number": 10, "body": f"Repair `{src}`"}, tmp_path,
                                        executor=SimpleNamespace(execute=execute), repair_memory=history)
    assert executions == ["VALUE = 2\n", "VALUE = 3\n"]
    assert result.status == "candidate_repaired"
    assert "test_value" in prompts[1] and "repeat" in prompts[2].lower()
    assert result.validation_attempts == 2


@pytest.mark.parametrize("value", ["return 1", "VALUE = unknown_planner()", "VALUE = ("])
def test_invalid_source_never_reaches_executor(tmp_path, monkeypatch, value):
    (tmp_path / "genesis").mkdir()
    src = "genesis/alpha.py"
    (tmp_path / src).write_text("VALUE = 1\n")
    monkeypatch.setattr(worker, "propose_issue_repair",
                        lambda *a, **kw: SimpleNamespace(files={src: value}, provider="test"))
    history = []
    result = worker.solve_reported_issue({"number": 10, "body": f"Repair `{src}`"}, tmp_path,
                                        executor=SimpleNamespace(execute=lambda p: pytest.fail("invalid proposal")),
                                        repair_memory=history)
    assert result.validation_attempts == 0 and result.status != "candidate_repaired"
    assert history[0]["outcome"] == "preflight_failed"


@pytest.mark.parametrize("row, label", [
    ({"status": "candidate_created"}, "Awaiting independent validation"),
    ({"status": "retry_pending", "repair_status": "repair_failed_validation"}, "Tests failed"),
    ({"status": "retry_pending", "provider_failure": {"outcome": "provider_error"}}, "No patch"),
    ({"status": "completed", "reason": "current_main_already_satisfies_issue"}, "Already satisfied"),
    ({"status": "blocked"}, "Blocked"),
])
def test_workflow_never_claims_verified_during_generation(tmp_path, monkeypatch, row, label):
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    strategy._report_outcome(12, row)
    assert label in summary.read_text()
    assert "Verified fix" not in summary.read_text()


@pytest.mark.parametrize("status,expected", [("recorded", True), ("already_recorded", True), ("failed", False)])
def test_verified_summary_requires_recorder_success(monkeypatch, tmp_path, status, expected):
    import sys
    from scripts import record_verified_repair_memory as recorder

    summary = tmp_path / "summary"
    summary.write_text("")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GITHUB_TOKEN", "test-local-only")
    monkeypatch.setattr(sys, "argv", ["record_verified_repair_memory.py", "--repository", "owner/repo",
                                    "--issue-number", "11", "--target", "genesis/alpha.py",
                                    "--candidate-sha", "a" * 40, "--promoted-sha", "b" * 40,
                                    "--worker-run", "123"])
    monkeypatch.setattr(recorder, "record", lambda *args, **kwargs: {"status": status})
    recorder.main()
    assert ("Verified fix" in summary.read_text()) == expected
