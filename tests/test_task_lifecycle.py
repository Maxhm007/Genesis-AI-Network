from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

from genesis.task_lifecycle import TaskLifecycleReconciler


def _make_review_task(root: Path, *, task_type: str = "operational_issue"):
    reconciler = TaskLifecycleReconciler(root)
    task = reconciler.queue.create(
        "repair measured operational issue",
        module_id="genesis.ai_score",
        payload={"task_type": task_type},
    )
    reconciler.queue.transition(task.task_id, "assigned")
    reconciler.queue.transition(task.task_id, "running")
    return reconciler.queue.transition(task.task_id, "review")


def test_promoted_review_becomes_complete(tmp_path: Path, monkeypatch):
    task = _make_review_task(tmp_path)
    runtime = tmp_path / "runtime"
    (runtime / "autonomous_engineering.json").write_text(
        json.dumps({
            "attempted_tasks": [{
                "task": {"task_id": task.task_id},
                "candidate": {"commit_sha": "abc123"},
            }]
        }),
        encoding="utf-8",
    )
    reconciler = TaskLifecycleReconciler(tmp_path)
    monkeypatch.setattr(reconciler, "_is_ancestor", lambda sha: sha == "abc123")
    result = reconciler.reconcile()
    assert task.task_id in result["completed"]
    assert reconciler.queue.get(task.task_id).state == "complete"


def test_existing_research_review_artifact_becomes_complete(tmp_path: Path):
    task = _make_review_task(tmp_path, task_type="immortality_research")
    review_dir = tmp_path / "runtime" / "task_reviews"
    review_dir.mkdir(parents=True, exist_ok=True)
    (review_dir / f"{task.task_id}.json").write_text(
        json.dumps({"status": "candidate_review", "task_id": task.task_id}),
        encoding="utf-8",
    )
    reconciler = TaskLifecycleReconciler(tmp_path)
    result = reconciler.reconcile()
    assert task.task_id in result["completed"]
    assert reconciler.queue.get(task.task_id).state == "complete"


def test_stale_unpromoted_review_becomes_retryable_failure(tmp_path: Path):
    task = _make_review_task(tmp_path)
    reconciler = TaskLifecycleReconciler(tmp_path)
    old = (datetime.now(timezone.utc) - timedelta(hours=4)).isoformat()
    with reconciler.queue._connect() as db:
        db.execute("UPDATE genesis_tasks SET updated_at = ? WHERE task_id = ?", (old, task.task_id))
    result = reconciler.reconcile()
    updated = reconciler.queue.get(task.task_id)
    assert task.task_id in result["retried"]
    assert updated.state == "failed"
    assert reconciler.queue.retryable(updated)


def test_stale_nested_review_retries(tmp_path):
    task = _make_review_task(tmp_path, task_type="immortality_research")
    reconciler = TaskLifecycleReconciler(tmp_path)
    old = (datetime.now(timezone.utc) - timedelta(hours=4)).isoformat()
    with reconciler.queue._connect() as db:
        db.execute("UPDATE genesis_tasks SET updated_at = ? WHERE task_id = ?", (old, task.task_id))
    path = tmp_path / "runtime" / "task_reviews" / f"{task.task_id}.json"
    path.parent.mkdir(exist_ok=True)
    for invalid in ([], {"status": "candidate_review", "task_id": "other"}):
        path.write_text(json.dumps(invalid))
        assert not reconciler._has_completed_review_artifact(task)
    path.write_text(json.dumps({"task": {"task_id": task.task_id}, "created_at": old,
                                "status": "candidate_review"}))
    assert task.task_id in reconciler.reconcile()["retried"]
