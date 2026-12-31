from __future__ import annotations

import json

import pytest

from scripts import issue_closure_manager as closure
from scripts.verify_merged_issue_repair import validate_merged_repair

SHA = "587074e8a740e3c158066edb778852e268cd2025"
ISSUE = {
    "number": 381,
    "state": "open",
    "labels": [{"name": "genesis-task"}, {"name": "agentic-lab"}, {"name": "genesis-solver-exhausted"}],
    "body": "- **Target:** `genesis/immortality_scan.py`",
}
PR = {
    "number": 1159,
    "merged_at": "2026-11-07T20:33:47Z",
    "merge_commit_sha": SHA,
    "base": {"ref": "main"},
    "title": "Fix #381 scanner error isolation",
    "body": "Fixes #381",
}
FILES = [
    {"filename": "genesis/immortality_scan.py"},
    {"filename": "tests/test_immortality_scan.py"},
    {"filename": ".github/workflows/genesis-repair-checkpoint-gate.yml"},
]


def test_exact_scoped_merged_repair_is_eligible_for_independent_verification():
    assert validate_merged_repair(ISSUE, PR, FILES, number=381, pr_number=1159, sha=SHA) == "genesis/immortality_scan.py"


@pytest.mark.parametrize("field,patch", [
    ("sha", {"sha": "f" * 40}),
    ("pr", {"pr": {**PR, "merged_at": None}}),
    ("pr", {"pr": {**PR, "base": {"ref": "feature"}}}),
    ("pr", {"pr": {**PR, "title": "Fix #38", "body": ""}}),
    ("files", {"files": FILES + [{"filename": ".github/workflows/secret-guard.yml"}]}),
    ("files", {"files": FILES[:1]}),
    ("issue", {"issue": {**ISSUE, "labels": [{"name": "genesis-owner-paused"}]}}),
])
def test_rejects_unverified_or_out_of_scope_merges(field, patch):
    params = {"issue": ISSUE, "pr": PR, "changed_files": FILES, "number": 381, "pr_number": 1159, "sha": SHA}
    params.update(patch)
    if "files" in params:
        params["changed_files"] = params.pop("files")
    with pytest.raises(ValueError):
        validate_merged_repair(**params)


def test_reopen_notice_does_not_suppress_real_certificate(monkeypatch):
    history = [{"body": "<!-- genesis-closure-certificate -->\nClosure Manager reopened this authoritative unverified root."}]
    posted = []
    monkeypatch.setattr(closure, "issue_comments", lambda *args: history)
    monkeypatch.setattr(closure, "post_comment", lambda *args: posted.append(args[3]))
    cert = {
        "schema": "genesis.issue-closure-certificate.v1",
        "issue": 381,
        "closure_reason": "verified_completion",
        "verified": True,
        "promoted_sha": SHA,
    }
    closure._post_certificate("owner/repo", "token", 381, cert)
    assert len(posted) == 1
    assert json.loads(posted[0].split("\n", 1)[1])["promoted_sha"] == SHA


def test_matching_certificate_is_idempotent(monkeypatch):
    cert = {
        "schema": "genesis.issue-closure-certificate.v1",
        "issue": 381,
        "closure_reason": "verified_completion",
        "verified": True,
        "promoted_sha": SHA,
    }
    history = [{"body": "<!-- genesis-closure-certificate -->\n" + json.dumps(cert)}]
    monkeypatch.setattr(closure, "issue_comments", lambda *args: history)
    monkeypatch.setattr(closure, "post_comment", lambda *args: (_ for _ in ()).throw(AssertionError("duplicate seal")))
    closure._post_certificate("owner/repo", "token", 381, cert)


DASHBOARD_SHA = "f985c87e8725a1e5d099909f72bca32704a12bd5"
DASHBOARD_TARGET = "scripts/dashboard_hourly_review.py"
DASHBOARD_CASE = {
    "issue": {"number": 776, "state": "open", "body": f"- **Target:** `{DASHBOARD_TARGET}`"},
    "pr": {
        "number": 1248,
        "merged_at": "2026-12-10T18:00:21Z",
        "merge_commit_sha": DASHBOARD_SHA,
        "base": {"ref": "main"},
        "title": "Prevent duplicate dashboard issues",
        "body": "Closes #776.",
    },
    "changed_files": [
        {"filename": DASHBOARD_TARGET},
        {"filename": "tests/test_dashboard_hourly_review.py"},
    ],
    "number": 776,
    "pr_number": 1248,
    "sha": DASHBOARD_SHA,
}


def test_exact_dashboard_merge_can_be_verified():
    assert validate_merged_repair(**DASHBOARD_CASE) == DASHBOARD_TARGET


@pytest.mark.parametrize("overrides", [
    {"number": 726},
    {"pr_number": 1250},
    {"sha": "e" * 40, "pr": {**DASHBOARD_CASE["pr"], "merge_commit_sha": "e" * 40}},
    {"issue": {**DASHBOARD_CASE["issue"], "body": "- **Target:** `scripts/issue_closure_manager.py`"}},
    {"issue": {**DASHBOARD_CASE["issue"], "labels": [{"name": "genesis-owner-paused"}]}},
    {"pr": {**DASHBOARD_CASE["pr"], "base": {"ref": "feature"}}},
    {"pr": {**DASHBOARD_CASE["pr"], "body": ""}},
    {"changed_files": DASHBOARD_CASE["changed_files"][:1]},
    {"changed_files": DASHBOARD_CASE["changed_files"] + [
        {"filename": ".github/workflows/genesis-repair-checkpoint-gate.yml"},
    ]},
])
def test_dashboard_merge_does_not_otherwise_expand_verification(overrides):
    with pytest.raises(ValueError):
        validate_merged_repair(**{**DASHBOARD_CASE, **overrides})



def _legacy_history():
    import hashlib
    from scripts.verify_merged_issue_repair import MARKER

    bot = {"login": "github-actions[bot]", "type": "Bot"}
    evidence = (f"{MARKER}{SHA} -->\nGenesis verification evidence: independently validated merged PR #1159 "
                f"for issue #381. Promoted main SHA: `{SHA}`. Verified target: `genesis/immortality_scan.py`. "
                "Target-specific regression tests and full repository validation passed after promotion.")
    certificate = {
        "schema": "genesis.issue-closure-certificate.v1", "issue": 381,
        "closure_reason": "verified_completion", "verified": True, "promoted_sha": SHA,
        "evidence_digest": hashlib.sha256(evidence.encode()).hexdigest()[:20],
    }
    return [{"user": bot, "body": evidence},
            {"user": bot, "body": closure.CERT_MARKER + "\n" + json.dumps(certificate)}]


def _replay(monkeypatch, history, **updates):
    from scripts import verify_merged_issue_repair as verifier

    issue = {**ISSUE, "state": "closed", "state_reason": "completed",
             "labels": [{"name": "genesis-verified"}], **updates}
    replies = {"/issues/381": issue, "/pulls/1159": PR, "/pulls/1159/files?per_page=100": FILES,
               "/issues/381/comments?per_page=100": history}

    def read_only(repository, token, method, path, *args):
        assert method == "GET"
        return replies[path]

    monkeypatch.setattr(verifier, "_api", read_only)
    return verifier.verify_one("owner/repo", "test", {"issue": 381, "pr": 1159, "sha": SHA})


def test_verified_history_without_seal_label_is_read_only(monkeypatch):
    assert _replay(monkeypatch, _legacy_history())["status"] == "already_certified"


@pytest.mark.parametrize("problem", ["missing", "forged", "different_digest", "later_failure",
                                     "wrong_sha", "paused", "unverified", "not_planned", "pull_request"])
def test_closed_issue_cannot_supply_unverified_history(monkeypatch, problem):
    history = _legacy_history()
    updates = {}
    if problem == "missing":
        history.pop()
    elif problem == "forged":
        history[1]["user"] = {"login": "unknown", "type": "User"}
    elif problem == "different_digest":
        history[0]["body"] += " edited"
    elif problem == "later_failure":
        history.append({"user": history[0]["user"], "body": "worker failed: provider_error"})
    elif problem == "wrong_sha":
        history[1]["body"] = history[1]["body"].replace(SHA, "e" * 40)
    elif problem == "paused":
        updates["labels"] = [{"name": "genesis-verified"}, {"name": "genesis-owner-paused"}]
    elif problem == "unverified":
        updates["labels"] = []
    elif problem == "not_planned":
        updates["state_reason"] = "not_planned"
    elif problem == "pull_request":
        updates["pull_request"] = {}
    with pytest.raises(ValueError):
        _replay(monkeypatch, history, **updates)
