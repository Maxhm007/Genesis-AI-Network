"""Offline workflow seams: GitHub inventories include both PRs and issues."""
from io import BytesIO
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from genesis import issue_opening_manager as opening
from scripts import agentic_issue_opening_authority as authority
from scripts import issue_closure_manager as closure
from scripts import issue_lifecycle_health_watchdog as health
from scripts import issue_lifecycle_reconcile as inventory


def _page(path):
    return int(parse_qs(urlsplit(path).query)["page"][0])


def _prs(n):
    return [{"number": i, "state": "closed", "pull_request": {}} for i in range(1, n + 1)]


def _fake_opener(monkeypatch, rows):
    def read(req, **kwargs):
        page = _page(req.full_url)
        batch = rows[(page - 1) * 100:page * 100]
        return BytesIO(json.dumps(batch).encode())

    monkeypatch.setattr(opening.urllib.request, "urlopen", read)
    monkeypatch.setattr(authority, "_request", lambda *a, **kw: pytest.fail("unexpected write"))


@pytest.mark.parametrize("state,expected", [("open", "duplicate"), ("closed", "closed_equivalent")])
def test_authority_does_not_recreate_old_issue(monkeypatch, state, expected):
    body = "Genesis-Problem-Fingerprint: same-defect\nRepeated failure"
    old = {"number": 501, "state": state, "title": "Source failure",
           "body": body, "labels": [{"name": "genesis-verified"}] if state == "closed" else []}
    _fake_opener(monkeypatch, _prs(500) + [old])
    candidate = opening.build_agentic_candidate(lane="audit", title="Source failure", body=body)
    result = authority.run("owner/repo", "unused", candidate)
    assert (result["status"], result["issue_number"]) == (expected, 501)


def test_malformed_inventory_never_publishes(monkeypatch):
    _fake_opener(monkeypatch, [None])
    candidate = opening.build_agentic_candidate(lane="audit", title="Failure", body="Evidence")
    with pytest.raises(RuntimeError):
        authority.run("owner/repo", "unused", candidate)


def test_full_scan_reaches_issue_beyond_twenty_pages(monkeypatch):
    old = {"number": 2001, "state": "open", "labels": ["genesis-verified"]}
    rows = _prs(2000) + [old]

    def read(repo, token, method, path):
        assert method == "GET"
        page = _page(path)
        return rows[(page - 1) * 100:page * 100]

    monkeypatch.setattr(inventory, "request", read)
    assert inventory.all_issues("owner/repo", "unused") == [old]


def test_closed_history_does_not_prevent_new_verified_closure(monkeypatch):
    rows = [
        {"number": 1, "state": "closed", "labels": ["genesis-verified"]},
        {"number": 2, "state": "open", "labels": ["genesis-verified"]},
        {"number": 3, "state": "open", "labels": ["genesis-verified", "genesis-working"]},
        {"number": 4, "state": "open", "labels": ["genesis-task"]},
    ]
    def read(repo, token, number):
        assert number != 1, "must not fetch comments for completed history"
        return [{"body": "Genesis verified and promoted. Full repository validation passed. " + "a" * 40}]

    writes = []
    monkeypatch.setattr(closure, "all_issues", lambda *a: rows)
    monkeypatch.setattr(closure, "issue_comments", read)
    for name in ("ensure_label", "_post_certificate", "_clear_active", "_seal"):
        monkeypatch.setattr(closure, name, lambda *a: None)
    monkeypatch.setattr(closure, "request", lambda *a: writes.append(a[2:]))
    closure.reconcile("owner/repo", "unused")
    assert writes == [("PATCH", "/issues/2", {"state": "closed", "state_reason": "completed"})]


def test_skipped_comment_does_not_mask_failed_manager(monkeypatch):
    skipped = {"id": 3, "status": "completed", "conclusion": "skipped"}
    failed = {"id": 2, "status": "completed", "conclusion": "failure"}
    def read(repo, path):
        return {"workflow_runs": [skipped] if path.endswith("per_page=1") else [skipped, failed]}
    monkeypatch.setattr(health, "_api", read)
    assert health._latest_workflow_run("owner/repo", health.CLOSURE_WORKFLOW) == failed



def test_skips_alone_do_not_count_as_reconciliation(monkeypatch):
    skipped = {"id": 8, "status": "completed", "conclusion": "skipped"}
    monkeypatch.setattr(health, "_api", lambda *a: {"workflow_runs": [skipped]})
    assert health._latest_workflow_run("owner/repo", health.CLOSURE_WORKFLOW) is None


def test_capped_inventories_abort_without_mutation(monkeypatch):
    _fake_opener(monkeypatch, _prs(5000))
    candidate = opening.build_agentic_candidate(lane="audit", title="Failure", body="Evidence")
    with pytest.raises(RuntimeError, match="page cap"):
        authority.run("owner/repo", "unused", candidate)
    monkeypatch.setattr(inventory, "request", lambda *args: _prs(100))
    with pytest.raises(RuntimeError, match="page cap"):
        inventory.all_issues("owner/repo", "unused")


def test_open_once_hold_failed_retry_then_close_once(monkeypatch):
    rows, comments, closes = [], [], []
    _fake_opener(monkeypatch, rows)
    candidate = opening.build_agentic_candidate(
        lane="audit", title="One reproducible defect", body="Genesis-Problem-Fingerprint: cycle-1",
    )

    def publish(repo, token, method, path, payload):
        assert (method, path) == ("POST", "/issues")
        rows.append(dict(payload, number=1, state="open"))
        return rows[-1]

    monkeypatch.setattr(authority, "_ensure_label", lambda *a: None)
    monkeypatch.setattr(authority, "_request", publish)
    monkeypatch.setattr(authority, "wake_lab_recovery", lambda *a: None)
    assert authority.run("owner/repo", "unused", candidate)["status"] == "opened"
    assert authority.run("owner/repo", "unused", candidate)["status"] == "duplicate"
    assert len(rows) == 1
    rows[0]["labels"].append("genesis-verified")
    bot = {"login": "github-actions[bot]", "type": "Bot"}
    success = {"user": bot, "body": "Genesis verified and promoted. Full repository validation passed. " + "a" * 40}
    comments.extend([success, {"user": bot, "body": "worker failed: provider_error"},
                     {"user": {"login": "outsider"}, "body": success["body"]}])

    def close(repo, token, method, path, payload):
        assert (method, path, payload) == ("PATCH", "/issues/1", {"state": "closed", "state_reason": "completed"})
        rows[0].update(payload)
        closes.append(path)

    monkeypatch.setattr(closure, "all_issues", lambda *a: rows)
    monkeypatch.setattr(closure, "_all_comments", lambda *a: comments)
    monkeypatch.setattr(closure, "request", close)
    for name in ("ensure_label", "_post_certificate", "_clear_active", "_seal"):
        monkeypatch.setattr(closure, name, lambda *a: None)
    assert closure.reconcile("owner/repo", "unused")["change_count"] == 0
    comments.append(success)
    assert closure.reconcile("owner/repo", "unused")["change_count"] == 1
    assert closure.reconcile("owner/repo", "unused")["change_count"] == 0
    assert closes == ["/issues/1"]
    assert authority.run("owner/repo", "unused", candidate)["status"] == "closed_equivalent"
