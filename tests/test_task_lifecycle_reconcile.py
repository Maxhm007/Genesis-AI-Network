import json

from scripts import task_lifecycle_reconcile


def test_candidate_evidence_skips_incomplete_attempts(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(task_lifecycle_reconcile, "RUNTIME", tmp_path)
    report = {
        "attempted_tasks": [
            None,
            {"task": {"task_id": "incomplete"}},
            {"candidate": {"commit_sha": "ignored"}},
            {"task": {"task_id": "valid"}, "candidate": {"commit_sha": "abc123"}},
        ]
    }
    (tmp_path / "autonomous_engineering.json").write_text(
        json.dumps(report), encoding="utf-8"
    )

    assert task_lifecycle_reconcile._candidate_evidence() == {"valid": "abc123"}
    assert capsys.readouterr().out == ""
