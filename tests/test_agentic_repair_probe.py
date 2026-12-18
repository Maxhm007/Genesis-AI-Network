from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

import pytest

from scripts import agentic_parallel_dispatch as dispatch
from scripts import agentic_repair_probe as evidence
from scripts import task_lifecycle_reconcile as reconcile


def test_426_known_repository_probe_matches_current_guard():
    assert evidence.probe(426) == "passes"


@pytest.mark.parametrize(("result", "skip"), [
    ("passes", True), ("reproduces", False), ("inconclusive", False),
])
def test_skip_retry_requires_exact_issue_and_a_pass(monkeypatch, result, skip):
    body = "Maintainer-reviewed fixture"
    monkeypatch.setattr(evidence, "ISSUE_426_BODY", sha256(body.encode()).hexdigest())
    monkeypatch.setattr(evidence, "probe", lambda number: result)
    repo = "Maxhm007/Genesis-AI-Network"
    target = "genesis/provider_lifecycle.py"
    assert evidence.should_skip_retry(repo, 426, target, body) is skip
    assert not evidence.should_skip_retry(repo, 426, target, body + " changed")
    assert not evidence.should_skip_retry("another/repo", 426, target, body)
    assert not evidence.should_skip_retry(repo, 425, target, body)
    assert not evidence.should_skip_retry(repo, 426, "other.py", body)


def test_469_probe_distinguishes_the_behavior_from_setup_error(monkeypatch):
    def missing_candidate():
        raise AttributeError("'NoneType' object has no attribute 'get'")

    def handles_mixed_rows():
        path = reconcile.RUNTIME / "autonomous_engineering.json"
        attempts = json.loads(path.read_text())["attempted_tasks"]
        return {
            row["task"]["task_id"]: row["candidate"]["commit_sha"]
            for row in attempts if "candidate" in row
        }

    def setup_error():
        raise RuntimeError("setup error")

    for implementation, expected in [
        (missing_candidate, "reproduces"), (handles_mixed_rows, "passes"),
        (setup_error, "inconclusive"),
    ]:
        monkeypatch.setattr(reconcile, "_candidate_evidence", implementation)
        assert evidence.probe(469) == expected
    assert evidence.probe(999999) == "unmapped"


def test_passing_probe_does_not_spend_the_only_slot(monkeypatch, capsys):
    issues = [
        {"number": 426, "body": "- **Target:** `genesis/provider_lifecycle.py`", "labels": []},
        {"number": 1303, "body": "- **Target:** `genesis/capabilities.py`", "labels": []},
    ]
    monkeypatch.setattr(dispatch, "DEVELOPMENT_SLOTS", 1)
    monkeypatch.setattr(dispatch, "RECOVERY_SLOTS", 0)
    monkeypatch.setattr(dispatch, "_parallel_routable_issues", lambda *a, **kw: issues)
    monkeypatch.setattr(evidence, "should_skip_retry", lambda repo, number, target, body: number == 426)
    chosen = dispatch._lane_routable_issues("Maxhm007/Genesis-AI-Network", "", all_open=issues)
    assert [row["number"] for row in chosen] == [1303]
    assert json.loads(capsys.readouterr().out)["reason"] == "repository_probe_passes_on_base"


def test_1303_probe_accepts_unmeasured_only_with_measured_controls(monkeypatch):
    from genesis import capabilities

    class Fixture:
        def __init__(self, _root, _registry, *, test_probe):
            self.test_probe = test_probe

        def report(self):
            status, score, evidence = (
                ("unmeasured", 0, "no test probe ran") if self.test_probe is None
                else ("ready", 15, "test probe passed") if self.test_probe()
                else ("failing", 0, "test probe failed")
            )
            return {"results": [{"capability": "software_health", "status": status,
                                 "score": score, "evidence": evidence}]}

    monkeypatch.setattr(capabilities, "CapabilityEvaluator", Fixture)
    assert evidence.probe(1303) == "passes"


def test_511_replays_large_deterministic_insertion_without_raising_model_limit():
    assert evidence.probe(511) == "passes"


def test_511_probe_runs_from_script_entrypoint_without_pythonpath(monkeypatch):
    monkeypatch.delenv("PYTHONPATH", raising=False)
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, "scripts/agentic_repair_probe.py", "511"],
        cwd=root, capture_output=True, text=True, timeout=30,
    )
    assert (result.returncode, result.stdout.strip()) == (0, "passes"), result.stderr


def test_511_uses_existing_skip_gate_only_for_verified_original_issue(monkeypatch):
    repo = "Maxhm007/Genesis-AI-Network"
    target = "genesis/learned_capabilities.py"
    body = "Reviewed #511 fixture"
    monkeypatch.setattr(evidence, "ISSUE_511_BODY", sha256(body.encode()).hexdigest(), raising=False)
    monkeypatch.setattr(evidence, "probe", lambda number: "passes" if number == 511 else "unmapped")
    assert evidence.should_skip_retry(repo, 511, target, body)
    assert not evidence.should_skip_retry(repo, 511, target, body + " updated")
    assert not evidence.should_skip_retry(repo, 511, "genesis/coding.py", body)
    monkeypatch.setattr(evidence, "probe", lambda _number: "inconclusive")
    assert not evidence.should_skip_retry(repo, 511, target, body)
