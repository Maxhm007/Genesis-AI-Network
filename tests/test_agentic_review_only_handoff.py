import os
import shutil
import subprocess
from pathlib import Path

import pytest

WORKFLOW = Path(".github/workflows/genesis-agentic-strategy-worker.yml").read_text()
PUBLISH = WORKFLOW.split("  publish-review-draft:\n", 1)[1]
PUBLISH_SCRIPT = "\n".join(
    line[10:] for line in PUBLISH.split("        run: |\n", 1)[1].splitlines()
)
HEAD = "a" * 40
BASE = "b" * 40


def test_pilot_is_opt_in_and_leaves_default_worker_unchanged():
    assert "      review_only:\n" in WORKFLOW
    assert "        default: false\n        type: boolean" in WORKFLOW
    start = WORKFLOW.index('if [[ "$REVIEW_ONLY" == true ]]')
    end = WORKFLOW.index("git push origin HEAD:main", start)
    arm = WORKFLOW[start:end]
    assert "exit 0" in arm
    assert "HEAD:refs/heads/$review_branch" in arm
    assert 'echo "review_sha=$review_sha"' in arm
    assert 'if [[ -n "$REVIEW_BRANCH" ]]; then exit 0; fi' in WORKFLOW
    assert "if: github.event_name == 'workflow_dispatch' && inputs.review_only == true" in PUBLISH


def test_publisher_cannot_update_contents_or_run_candidate_code():
    assert "contents: read" in PUBLISH
    assert "issues: read" in PUBLISH
    assert "pull-requests: write" in PUBLISH
    assert "actions/checkout" not in PUBLISH
    assert "pr merge" not in PUBLISH_SCRIPT
    assert "issue close" not in PUBLISH_SCRIPT
    assert "git push" not in PUBLISH_SCRIPT


@pytest.mark.skipif(not (shutil.which("bash") and shutil.which("jq")), reason="needs bash and jq")
@pytest.mark.parametrize(
    ("scenario", "success", "opens_draft"),
    [
        ("new", True, True),
        ("existing", True, False),
        ("stale_head", False, False),
        ("stale_main", False, False),
        ("paused", False, False),
        ("closed", False, False),
        ("wrong_branch", False, False),
        ("unavailable", False, False),
    ],
)
def test_publisher_checks_live_state_without_creating_duplicates(tmp_path, scenario, success, opens_draft):
    gh = tmp_path / "gh"
    gh.write_text(
        """#!/usr/bin/env bash
set -eu
case "$1 $2" in
  'issue view')
    case "$SCENARIO" in
      paused) echo '{"state":"OPEN","labels":[{"name":"genesis-owner-paused"}]}' ;;
      closed) echo '{"state":"CLOSED","labels":[]}' ;;
      *) echo '{"state":"OPEN","labels":[]}' ;;
    esac ;;
  api*)
    if [[ "$SCENARIO" == unavailable ]]; then exit 1; fi
    case "$2" in
      */main)
        if [[ "$SCENARIO" == stale_main ]]; then echo stale; else echo "$REVIEW_BASE"; fi ;;
      */genesis/review-issue-42)
        if [[ "$SCENARIO" == stale_head ]]; then echo stale; else echo "$REVIEW_SHA"; fi ;;
      *) exit 1 ;;
    esac ;;
  'pr list')
    if [[ "$SCENARIO" == existing ]]; then echo https://github.com/example/project/pull/42; fi ;;
  'pr create')
    printf '%s\\n' "$@" > "$RUNNER_TEMP/pr-arguments" ;;
  *) exit 1 ;;
esac
"""
    )
    gh.chmod(0o700)
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "SCENARIO": scenario,
        "ISSUE_NUMBER": "42",
        "GITHUB_REPOSITORY": "example/project",
        "RUNNER_TEMP": str(tmp_path),
        "REVIEW_BRANCH": "main" if scenario == "wrong_branch" else "genesis/review-issue-42",
        "REVIEW_SHA": HEAD,
        "REVIEW_BASE": BASE,
    }
    result = subprocess.run(["bash", "-c", PUBLISH_SCRIPT], env=env, capture_output=True, text=True)
    assert (result.returncode == 0) is success, result.stderr
    created = tmp_path / "pr-arguments"
    assert created.exists() is opens_draft
    if opens_draft:
        args = created.read_text().splitlines()
        assert "--draft" in args
        assert args[args.index("--base") + 1] == "main"
        body = (tmp_path / "genesis-review-body.md").read_text()
        assert HEAD in body and BASE in body
        assert "Independent PR checks are still required" in body
        assert "fixes #42" not in body.lower()
