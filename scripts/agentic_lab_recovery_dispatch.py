from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import time
import http.client
import urllib.error
import urllib.parse
import urllib.request

from genesis.anti_stuck import (
    Attempt,
    anti_stuck_decision,
    attempt_history,
    target_attempt_history,
    attempt_marker,
    current_epoch_comments,
    has_state_marker,
    material_state_token,
    materially_equivalent_attempt,
    next_lane_strategy,
    state_marker,
)
from genesis.issue_lifecycle import local_claim_block_reason
from genesis.lab_recovery_wake import wake_lab_recovery


ROOT = Path(__file__).resolve().parents[1]
AGENTIC_LABEL = "agentic-lab"
WAITING_CAPABILITY_LABEL = "genesis-waiting-capability"
CAPABILITY_GAP_LABEL = "genesis-capability-gap"
NEEDS_HUMAN_LABEL = "genesis-needs-human"
DEEPSEEK_HANDOFF_LABEL = "genesis-deepseek-handoff-pending"
EXHAUSTED_LABEL = "genesis-solver-exhausted"
ACTIVE_LABELS = {
    "genesis-repair-in-progress",
    "genesis-validating",
    "genesis-working",
    "genesis-verifying",
    DEEPSEEK_HANDOFF_LABEL,
}
PROTECTED_TARGETS = {
    "genesis/autonomy_guard.py",
    "genesis/autonomy_proof.py",
    "genesis/blockchain.py",
    "genesis/ephemeral_validator.py",
    "genesis/security.py",
    "genesis/selfdev.py",
    "genesis/issue_solver.py",
    "genesis/file_self_review.py",
    "genesis/file_self_review_policy.py",
    "scripts/secret_guard.py",
    "scripts/privileged_change_gate.py",
    "scripts/verify_validator_votes.py",
    "scripts/action_repair_guard.py",
    "scripts/issue_acceptance_guard.py",
}
STRATEGIES = (
    "evidence_first",
    "alternative_implementation",
    "diagnostic_reframe",
    "dependency_diagnosis",
)
STRATEGY_MARKER_PREFIX = "<!-- genesis-agentic-strategy:"
RESULT_MARKER_PREFIX = "<!-- genesis-agentic-strategy-result:"
CAPABILITY_DEPENDENCY_PREFIX = "<!-- genesis-capability-dependency:"
CAPABILITY_RELEASE_PREFIX = "<!-- genesis-agentic-capability-release:"
CAPABILITY_WORK_PREFIX = "<!-- genesis-capability-work:"
CAPABILITY_ESCALATION_PREFIX = "<!-- genesis-capability-escalation:"
STABLE_STATE_PREFIX = "<!-- genesis-anti-stuck-stable-base:"
MIGRATION_PRESERVE_PREFIX = "<!-- genesis-anti-stuck-migration-preserve:"
HUMAN_MARKER = "<!-- genesis-agentic-needs-human -->"
NON_ACTIONABLE_TASK_TYPES = {
    "frontier_benchmark_measurement",
    "performance_indicator",
    "benchmark_measurement",
    "metric_measurement",
}
NON_ACTIONABLE_MARKER = "<!-- genesis-performance-indicator -->"
INTEGRATION_ROUTE_LABEL = "genesis-integration-route"
INTEGRATION_ROUTE_MARKER = "<!-- genesis-integration-route -->"
INTEGRATION_TASK_TYPES = {
    "benchmark_runner_integration",
    "frontier_benchmark_measurement",
    "competitive_ai_improvement",
    "integration_repair",
}
INTEGRATION_TARGETS = {
    "genesis/benchmark_execution.py",
    "genesis/benchmark_evidence.py",
    "genesis/competitive_benchmarks.py",
    "genesis/evaluation.py",
}

RECOVERY_ENGINE_PATHS = (
    "scripts/agentic_lab_recovery_dispatch.py",
    "scripts/agentic_strategy_repair.py",
    "scripts/github_issue_autorepair.py",
    "genesis/anti_stuck.py",
    "genesis/coding.py",
    "genesis/github_issue_capability_builder.py",
    ".github/workflows/genesis-agentic-lab-recovery.yml",
    ".github/workflows/genesis-agentic-strategy-worker.yml",
    ".github/workflows/genesis-bounded-repair-worker.yml",
)

# Changes to these files materially change what the repair worker can execute or
# validate, so exhausted strategies must be re-armed. Controller-only edits are
# deliberately excluded so orchestration refactors do not erase retry history.
REPAIR_EXECUTION_PATHS = (
    "scripts/agentic_strategy_repair.py",
    "scripts/github_issue_autorepair.py",
    "genesis/coding.py",
    "genesis/compact_proposal_retry.py",
    "genesis/python_syntax_retry.py",
    ".github/workflows/gate/manifest.json",
    "genesis/github_issue_capability_builder.py",
    "genesis/selfdev.py",
    "genesis/system_issue_repair_policy.py",
    "tests/test_agentic_strategy_repair.py",
    "tests/test_github_issue_capability_builder.py",
    "tests/test_selfdev_policy.py",
    "tests/test_system_issue_repair_policy.py",
    ".github/workflows/genesis-agentic-strategy-worker.yml",
    ".github/workflows/genesis-deepseek-agentic-solver.yml",
    # The worker validates the whole repository before executing a strategy.
    # Repairs to baseline gates must re-arm attempts that never reached repair.
    "tests/test_agentic_capability_dependency_policy.py",
    "tests/test_agentic_lab_recovery_dispatch.py",
    "tests/test_autonomy_heartbeat.py",
    "tests/test_live_nexus_pages_chat.py",
    "tests/test_neutral_team_ui.py",
    "tests/test_team_chat_web_ui.py",
    "genesis/communication_server.py",
    "web/index.html",
)


def request(repository: str, token: str, method: str, path: str, payload: dict | None = None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repository}{path}",
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "Genesis-AI-Network/agentic-lab-strategy-recovery",
        },
    )
    # GitHub occasionally closes an Actions connection before returning a
    # response. Retry transient transport/server/rate-limit failures so one
    # network blip cannot abort the whole Agentic Lab recovery cycle.
    retryable_http = {429, 500, 502, 503, 504}
    max_attempts = 4
    for attempt in range(1, max_attempts + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                raw = response.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as exc:
            if method == "DELETE" and exc.code == 404:
                return {}
            detail = exc.read().decode("utf-8", errors="replace")[:1000]
            if exc.code not in retryable_http or attempt == max_attempts:
                raise RuntimeError(
                    f"GitHub HTTP {exc.code} for {method} {path}: {detail}"
                ) from exc
        except (urllib.error.URLError, http.client.RemoteDisconnected, TimeoutError, ConnectionError) as exc:
            if attempt == max_attempts:
                raise RuntimeError(
                    f"GitHub transport failure for {method} {path} after {max_attempts} attempts: {exc}"
                ) from exc
        time.sleep(min(2 ** (attempt - 1), 8))


def labels(issue: dict) -> set[str]:
    result: set[str] = set()
    for row in issue.get("labels") or []:
        if isinstance(row, dict):
            name = str(row.get("name") or "").strip()
        else:
            name = str(row or "").strip()
        if name:
            result.add(name)
    return result


def issue_task_type(body: str) -> str:
    prefix = "- **Task type:** `"
    for line in str(body or "").splitlines():
        if line.startswith(prefix) and "`" in line[len(prefix):]:
            return line[len(prefix):].split("`", 1)[0].strip().lower()
    return ""


def actionable_issue(issue: dict) -> bool:
    title = str(issue.get("title") or "").strip().lower()
    body = str(issue.get("body") or "")
    if title.startswith("[performance indicator]") or title.startswith("[monitoring]"):
        return False
    if NON_ACTIONABLE_MARKER in body:
        return False
    if issue_task_type(body) in NON_ACTIONABLE_TASK_TYPES:
        return False
    return True


def explicit_target(body: str) -> str:
    prefix = "- **Target:** `"
    for line in str(body or "").splitlines():
        if line.startswith(prefix) and "`" in line[len(prefix):]:
            return line[len(prefix):].split("`", 1)[0].strip()
    return ""


def safe_lane(target: str) -> str:
    if not target or ".." in Path(target).parts or target in PROTECTED_TARGETS:
        return ""
    if target.startswith("genesis/architecture_extensions/") and target.endswith(".py"):
        return "generic"
    if not (ROOT / target).is_file():
        return ""
    if target.startswith("genesis/") and target.endswith(".py"):
        return "generic"
    if target.startswith("scripts/") and target.endswith(".py"):
        return "specialist"
    return ""


def integration_sensitive(issue: dict, target: str) -> bool:
    body = str(issue.get("body") or "")
    title = str(issue.get("title") or "")
    task_type = issue_task_type(body)
    text = f"{title}\n{body}".lower()
    target_sensitive = target in INTEGRATION_TARGETS
    language_sensitive = (
        ("benchmark" in text and ("integration" in text or "runner" in text or "swe-bench" in text or "swe_bench" in text))
        or ("integration" in text and target.startswith("genesis/"))
    )
    return task_type in INTEGRATION_TASK_TYPES or target_sensitive or language_sensitive


def apply_integration_route(repository: str, token: str, issue: dict, target: str) -> None:
    if not integration_sensitive(issue, target):
        return
    number = int(issue.get("number") or 0)
    if number <= 0:
        return
    body = str(issue.get("body") or "")
    issue_labels = labels(issue)
    if INTEGRATION_ROUTE_MARKER in body and INTEGRATION_ROUTE_LABEL in issue_labels:
        return
    ensure_label(
        repository,
        token,
        INTEGRATION_ROUTE_LABEL,
        "5319e7",
        "Integration-sensitive repair route selected by Agentic Lab",
    )
    guidance = (
        f"{INTEGRATION_ROUTE_MARKER}\n\n"
        "### Genesis integration repair route\n"
        "- **Routing class:** `integration_sensitive`\n"
        + (f"- **Integration target:** `{target}`\n" if target else "")
        + "\nTreat this as integration-sensitive work, not a blind generic retry. Preserve existing public behavior and test ordering first. "
        "Add or isolate the new integration path behind the narrowest condition possible. Use existing validation failures as contracts: "
        "do not reorder unrelated context, weaken tests, or replace working benchmark paths. Prefer an adapter/branch specific to the requested integration. "
        "Add focused regression coverage when allowed, then require the full repository suite before promotion.\n\n"
        "This routing narrows repair strategy only. Security, protected-file boundaries, exact candidate promotion, independent validation, "
        "and verified closure remain mandatory.\n"
    )
    new_body = body.rstrip() + "\n\n" + guidance
    request(repository, token, "PATCH", f"/issues/{number}", {"body": new_body})
    request(repository, token, "POST", f"/issues/{number}/labels", {"labels": [INTEGRATION_ROUTE_LABEL]})

def open_agentic_issues(repository: str, token: str) -> list[dict]:
    encoded = urllib.parse.quote(AGENTIC_LABEL)
    rows: list[dict] = []
    for page in range(1, 101):
        batch = request(
            repository,
            token,
            "GET",
            f"/issues?state=open&labels={encoded}&sort=created&direction=asc&per_page=100&page={page}",
        )
        if not isinstance(batch, list):
            raise RuntimeError("Agentic Lab issue response was not a list")
        rows.extend(
            row
            for row in batch
            if isinstance(row, dict) and not row.get("pull_request") and actionable_issue(row)
        )
        if len(batch) < 100:
            break
    return rows


def _capability_parent_numbers(issue: dict, comments: list[dict]) -> set[int]:
    if CAPABILITY_WORK_PREFIX not in str(issue.get("body") or ""):
        return set()
    pattern = re.compile(r"genesis-capability-parent:(\d+)")
    parents: set[int] = set()
    corpus = [str(issue.get("body") or "")]
    corpus.extend(str(row.get("body") or "") for row in comments)
    for text in corpus:
        for match in pattern.finditer(text):
            number = int(match.group(1))
            if number > 0 and number != int(issue.get("number") or 0):
                parents.add(number)
    return parents


def _live_priority_order(repository: str, token: str, issues: list[dict]) -> list[dict]:
    """Put shared capability blockers ahead of unrelated FIFO work when safe."""
    ranked: list[tuple[tuple, dict]] = []
    for issue in issues:
        number = int(issue.get("number") or 0)
        body = str(issue.get("body") or "")
        if CAPABILITY_WORK_PREFIX in body and number > 0:
            parents = _capability_parent_numbers(issue, issue_comments(repository, token, number))
            capability_rank = 0 if parents else 1
            unlock_rank = -len(parents)
        else:
            capability_rank = 1
            unlock_rank = 0
        ranked.append(
            (
                (
                    capability_rank,
                    unlock_rank,
                    str(issue.get("created_at") or issue.get("createdAt") or ""),
                    number,
                ),
                issue,
            )
        )
    ranked.sort(key=lambda row: row[0])
    return [issue for _key, issue in ranked]


def remove_label(repository: str, token: str, number: int, label: str) -> None:
    request(repository, token, "DELETE", f"/issues/{number}/labels/{urllib.parse.quote(label, safe='')}")


def ensure_label(repository: str, token: str, name: str, color: str, description: str) -> None:
    try:
        request(repository, token, "POST", "/labels", {"name": name, "color": color, "description": description})
    except RuntimeError as exc:
        if "HTTP 422" not in str(exc):
            raise


def issue_comments(repository: str, token: str, number: int) -> list[dict]:
    # Retry history is stored in issue comments. Reading only GitHub's first
    # 100 comments makes long-running issues forget newer attempts and causes
    # the dispatcher to repeat already-consumed strategies/providers forever.
    rows: list[dict] = []
    for page in range(1, 101):
        path = (
            f"/issues/{number}/comments?per_page=100"
            if page == 1
            else f"/issues/{number}/comments?per_page=100&page={page}"
        )
        batch = request(repository, token, "GET", path) or []
        if not isinstance(batch, list):
            raise RuntimeError("GitHub issue comments response was not a list")
        rows.extend(row for row in batch if isinstance(row, dict))
        if len(batch) < 100:
            break
    return rows


def recovery_engine_generation(root: Path = ROOT) -> str:
    digest = hashlib.sha256()
    for relative in RECOVERY_ENGINE_PATHS:
        path = Path(root) / relative
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        try:
            digest.update(path.read_bytes())
        except OSError:
            digest.update(b"<missing>")
        digest.update(b"\0")
    return digest.hexdigest()[:20]


def repair_execution_generation(root: Path = ROOT) -> str:
    digest = hashlib.sha256()
    for relative in REPAIR_EXECUTION_PATHS:
        path = Path(root) / relative
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        try:
            digest.update(path.read_bytes())
        except OSError:
            digest.update(b"<missing>")
        digest.update(b"\0")
    return digest.hexdigest()[:20]


def recovery_material_state_token(
    issue: dict,
    target: str,
    comments: list[dict],
    *,
    root: Path = ROOT,
) -> str:
    # Retry history belongs to the issue's material repair state. Controller-only
    # edits preserve it, while changes to the actual repair execution/validation
    # stack legitimately re-arm strategies because previously failed attempts
    # were made under a different executable capability.
    base = material_state_token(issue, target, comments, root=root)
    digest = hashlib.sha256()
    digest.update(base.encode("utf-8"))
    digest.update(b"\0")
    digest.update(repair_execution_generation(root).encode("utf-8"))
    return digest.hexdigest()[:20]


def _latest_state_token(comments: list[dict]) -> str:
    for row in reversed(comments):
        body = str(row.get("body") or "")
        match = re.search(r"<!-- genesis-anti-stuck-state:([^ ]+) -->", body)
        if match:
            return match.group(1).strip()
    return ""


def _latest_stable_base(comments: list[dict]) -> str:
    for row in reversed(comments):
        body = str(row.get("body") or "")
        # State and stable-base markers are commonly written in the same
        # comment, with the stable marker on the second line.  Requiring the
        # whole comment to start with STABLE_STATE_PREFIX made Genesis forget
        # the recorded base and perform an unnecessary live GitHub write while
        # merely reconstructing retry history (including during unit tests).
        for line in body.splitlines():
            line = line.strip()
            if not line.startswith(STABLE_STATE_PREFIX):
                continue
            return line[len(STABLE_STATE_PREFIX):].split("-->", 1)[0].strip()
    return ""


def ensure_anti_stuck_epoch(
    repository: str,
    token: str,
    issue: dict,
    comments: list[dict],
    target: str,
) -> tuple[str, list[dict]]:
    stable_base = recovery_material_state_token(issue, target, comments, root=ROOT)
    latest_token = _latest_state_token(comments)
    recorded_base = _latest_stable_base(comments)
    number = int(issue.get("number") or 0)

    # One-time migration from the former engine-version-scoped epoch scheme.
    # Keep the latest existing epoch authoritative so controller-only updates do
    # not erase failure history. Record the stable material-state fingerprint
    # separately; only a future change to that fingerprint starts a fresh epoch.
    if latest_token and not recorded_base:
        request(
            repository,
            token,
            "POST",
            f"/issues/{number}/comments",
            {
                "body": (
                    f"{STABLE_STATE_PREFIX}{stable_base} -->\n"
                    f"{MIGRATION_PRESERVE_PREFIX}{stable_base} -->\n"
                    "Genesis migrated anti-stuck state to stable material-state tracking. "
                    "Same-target explicit failures from artificial legacy reset epochs remain active "
                    "for this material state only."
                )
            },
        )
        comments = issue_comments(repository, token, number)
        return latest_token, comments

    if latest_token and recorded_base == stable_base:
        # The stable material fingerprint is authoritative. Older controller
        # versions could append the same state marker repeatedly, which made
        # current_epoch_comments() keep only the empty tail after the newest
        # duplicate marker and forget completed attempts. Do not add another
        # marker for an unchanged state, and return the stable token so callers
        # reconstruct one durable epoch.
        return recorded_base, comments

    if latest_token and recorded_base and recorded_base != stable_base:
        request(
            repository,
            token,
            "POST",
            f"/issues/{number}/comments",
            {
                "body": (
                    f"{state_marker(stable_base)}\n"
                    f"{STABLE_STATE_PREFIX}{stable_base} -->\n"
                    "Genesis Anti-Stuck Controller started a new attempt epoch because the issue's "
                    "material target, evidence, target content, or capability-release state changed."
                )
            },
        )
        comments = issue_comments(repository, token, number)
        return stable_base, comments

    return stable_base, comments


def _marker_number(text: str, prefix: str) -> int | None:
    match = re.search(re.escape(prefix) + r"(\d+)\s*-->", str(text or ""))
    return int(match.group(1)) if match else None


def capability_dependency_number(comments: list[dict]) -> int | None:
    for row in reversed(comments):
        number = _marker_number(str(row.get("body") or ""), CAPABILITY_DEPENDENCY_PREFIX)
        if number:
            return number
    return None


def unresolved_capability_dependency(comments: list[dict]) -> int | None:
    dependency: int | None = None
    for row in comments:
        body = str(row.get("body") or "")
        found = _marker_number(body, CAPABILITY_DEPENDENCY_PREFIX)
        if found:
            dependency = found
            continue
        released = _marker_number(body, CAPABILITY_RELEASE_PREFIX)
        if released and dependency == released:
            dependency = None
    return dependency


def released_capability_for_reason(comments: list[dict], reason: str) -> int | None:
    """Return a dependency already consumed for this blocker class.

    A verified capability may re-arm its parent once. If the parent exhausts
    the same blocker class again without a material repair-engine change, the
    same capability cannot provide new evidence and must not start another
    dependency/release loop.
    """
    capability_reasons: dict[int, str] = {}
    released: int | None = None
    expected = _capability_class(reason)
    for row in comments:
        body = str(row.get("body") or "")
        dependency = _marker_number(body, CAPABILITY_DEPENDENCY_PREFIX)
        if dependency:
            match = re.search(r"Blocker:\s*`([^`]+)`", body)
            if match:
                capability_reasons[dependency] = _capability_class(match.group(1))
            continue
        capability_release = _marker_number(body, CAPABILITY_RELEASE_PREFIX)
        if capability_release and capability_reasons.get(capability_release) == expected:
            released = capability_release
    return released


def _latest_release_index(comments: list[dict]) -> int:
    latest = -1
    for index, row in enumerate(comments):
        if str(row.get("body") or "").startswith(CAPABILITY_RELEASE_PREFIX):
            latest = index
    return latest


def attempted_strategies(comments: list[dict]) -> list[str]:
    release_index = _latest_release_index(comments)
    attempted: list[str] = []
    for row in comments[release_index + 1 :]:
        body = str(row.get("body") or "")
        if not body.startswith(STRATEGY_MARKER_PREFIX):
            continue
        strategy = body[len(STRATEGY_MARKER_PREFIX) :].split("-->", 1)[0].strip()
        if strategy in STRATEGIES and strategy not in attempted:
            attempted.append(strategy)
    return attempted


def next_strategy(comments: list[dict]) -> str:
    used = set(attempted_strategies(comments))
    for strategy in STRATEGIES:
        if strategy not in used:
            return strategy
    return ""


def latest_result_status(comments: list[dict], state_token: str = "") -> str:
    scoped = current_epoch_comments(comments, state_token) if state_token else comments[_latest_release_index(comments) + 1 :]
    for row in reversed(scoped):
        body = str(row.get("body") or "")
        if not body.startswith(RESULT_MARKER_PREFIX):
            continue
        match = re.search(r"repair status:\s*`([^`]+)`", body)
        if match:
            return match.group(1).strip()
        return "unknown"
    return ""


def capability_gap_status(status: str) -> bool:
    normalized = str(status or "").strip().lower()
    return normalized in {
        "retry_pending_capability",
        "blocked_no_safe_context",
    }


def _all_issues(repository: str, token: str) -> list[dict]:
    rows: list[dict] = []
    for page in range(1, 101):
        batch = request(repository, token, "GET", f"/issues?state=all&sort=created&direction=asc&per_page=100&page={page}")
        if not isinstance(batch, list):
            # This repository-wide scan is auxiliary to capability release.
            # Unit-test request stubs and transient API anomalies may not
            # implement this endpoint. Do not abort the primary issue
            # reservation/dispatch path because the optional scan is
            # unavailable; an empty result simply releases nothing this pass.
            return rows
        rows.extend(row for row in batch if isinstance(row, dict) and not row.get("pull_request"))
        if len(batch) < 100:
            break
    return rows


def _capability_class(reason: str) -> str:
    normalized = str(reason or "strategy_set_exhausted").strip().lower().replace(" ", "_")
    return normalized or "strategy_set_exhausted"


def _capability_identity(body: str) -> str:
    blocker = ""
    for line in str(body or "").splitlines():
        if line.startswith("- **Observed blocker:** `"):
            blocker = line.split("`", 2)[1].strip()
    return _capability_class(blocker)


def _capability_fingerprint(target: str, reason: str) -> str:
    # Capability work is reusable by blocker class, not by one blocked file.
    # Keep the target parameter for API compatibility, but do not fragment the
    # capability pool by target path.
    raw = f"agentic-capability:v3:{_capability_class(reason)}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def ensure_capability_issue(
    repository: str,
    token: str,
    issue: dict,
    target: str,
    reason: str,
) -> dict:
    parent_number = int(issue.get("number") or 0)
    capability_class = _capability_class(reason)
    fingerprint = _capability_fingerprint(target, capability_class)
    marker = f"{CAPABILITY_WORK_PREFIX}{fingerprint} -->"

    open_matches: list[dict] = []
    completed_matches: list[dict] = []
    for row in _all_issues(repository, token):
        row_body = str(row.get("body") or "")
        matches = marker in row_body or (
            CAPABILITY_WORK_PREFIX in row_body
            and _capability_identity(row_body) == capability_class
        )
        if not matches:
            continue
        state = str(row.get("state") or "open").lower()
        state_reason = str(row.get("state_reason") or "").lower()
        row_labels = labels(row)
        if state == "open":
            open_matches.append(row)
        elif "genesis-verified" in row_labels or state_reason == "completed":
            completed_matches.append(row)
        # Closed not-planned/superseded capability Issues are historical only
        # and must never become new dependencies.

    if open_matches:
        return max(open_matches, key=lambda row: int(row.get("number") or 0))
    if completed_matches:
        return max(completed_matches, key=lambda row: int(row.get("number") or 0))

    ensure_label(
        repository,
        token,
        CAPABILITY_GAP_LABEL,
        "5319e7",
        "Genesis capability work required before a blocked parent Issue can resume",
    )

    title = f"[Genesis Capability] Repair {target} blocker: {capability_class}"
    body = (
        f"{marker}\n"
        f"<!-- genesis-capability-parent:{parent_number} -->\n"
        "This capability Issue was created automatically because materially different Agentic Lab repair strategies could not safely complete one or more parent Issues with current Genesis capabilities.\n\n"
        f"- **Parent issue:** #{parent_number}\n"
        f"- **Blocked target:** `{target}`\n"
        f"- **Observed blocker:** `{capability_class}`\n"
        "- **Task type:** `capability_growth`\n"
        "- **Target:** `genesis/github_issue_capability_builder.py`\n\n"
        "### Objective\n"
        "Add the smallest reusable Genesis repair capability that addresses this blocker class without hard-coding any parent Issue. The capability may improve evidence interpretation, repair-plan generation, provider/tool routing, or safe context selection as justified by repository evidence.\n\n"
        "### Acceptance\n"
        "- Capability is reusable for the blocker class, not specific to one Issue number.\n"
        "- Parents with the same blocked target and blocker class reuse this capability Issue instead of creating another one.\n"
        "- Existing tests, Security, protected-file boundaries, signing, validation, exact promotion, secret boundaries, and owner control remain unchanged or stronger.\n"
        "- Add focused regression coverage for the new repair capability.\n"
        "- Close this Issue only after the capability is verified and promoted.\n\n"
        "### Dependency rule\n"
        "Each linked parent remains open but paused. Once this shared capability Issue is verified/completed, Agentic Lab may independently resume every linked parent with a fresh strategy cycle.\n"
    )
    created = request(
        repository,
        token,
        "POST",
        "/issues",
        {
            "title": title[:240],
            "body": body,
            "labels": ["genesis-task", "genesis-repair", "genesis-autonomous", CAPABILITY_GAP_LABEL],
        },
    )
    if not isinstance(created, dict) or not int(created.get("number") or 0):
        raise RuntimeError("GitHub did not return a valid capability Issue")
    return created


def ensure_capability_escalation_issue(
    repository: str,
    token: str,
    issue: dict,
    target: str,
    reason: str,
    consumed_capability: int,
) -> dict:
    """Create/reuse a higher-order capability task when a verified capability proved insufficient.

    This remains bounded capability work: it cannot recursively create another
    capability dependency because CAPABILITY_WORK_PREFIX is present in its body.
    It must improve the reusable repair mechanism and pass the same validation
    and promotion gates before the blocked parent can resume.
    """
    parent_number = int(issue.get("number") or 0)
    capability_class = _capability_class(reason)
    raw = f"agentic-capability-escalation:v1:{capability_class}:{int(consumed_capability)}".encode("utf-8")
    fingerprint = hashlib.sha256(raw).hexdigest()[:16]
    escalation_marker = f"{CAPABILITY_ESCALATION_PREFIX}{fingerprint} -->"
    capability_marker = f"{CAPABILITY_WORK_PREFIX}escalation-{fingerprint} -->"

    open_matches: list[dict] = []
    completed_matches: list[dict] = []
    for row in _all_issues(repository, token):
        row_body = str(row.get("body") or "")
        if escalation_marker not in row_body:
            continue
        state = str(row.get("state") or "open").lower()
        state_reason = str(row.get("state_reason") or "").lower()
        row_labels = labels(row)
        if state == "open":
            open_matches.append(row)
        elif "genesis-verified" in row_labels or state_reason == "completed":
            completed_matches.append(row)

    if open_matches:
        return max(open_matches, key=lambda row: int(row.get("number") or 0))
    if completed_matches:
        return max(completed_matches, key=lambda row: int(row.get("number") or 0))

    ensure_label(
        repository,
        token,
        CAPABILITY_GAP_LABEL,
        "5319e7",
        "Genesis capability work required before a blocked parent Issue can resume",
    )
    title = f"[Genesis Capability Escalation] {capability_class} after capability #{int(consumed_capability)}"
    body = (
        f"{capability_marker}\n"
        f"{escalation_marker}\n"
        f"<!-- genesis-capability-parent:{parent_number} -->\n"
        "A previously verified repair capability was consumed by the parent but the same blocker class returned. "
            "Genesis must autonomously improve the reusable repair mechanism through independent validation.\n\n"
        f"- **Parent issue:** #{parent_number}\n"
        f"- **Prior verified capability:** #{int(consumed_capability)}\n"
        f"- **Blocked target:** `{target}`\n"
        f"- **Observed blocker:** `capability_class_exhausted:{capability_class}`\n"
        "- **Task type:** `capability_growth`\n"
        "- **Target:** `genesis/github_issue_capability_builder.py`\n\n"
        "### Objective\n"
        "Determine why the prior reusable capability was insufficient and add the smallest materially stronger, reusable repair capability. "
        "The change must generalize to the blocker class and must not hard-code the parent Issue.\n\n"
        "### Required evidence\n"
        "- Compare the prior capability's intended behavior with the parent's new failure evidence.\n"
        "- Add focused regression coverage proving the newly observed failure class is handled.\n"
        "- Preserve Security, protected-file boundaries, signing, exact promotion, secret boundaries, independent validation, and owner control.\n"
        "- Do not weaken tests or validation to obtain completion.\n"
        "- Close only after the stronger capability is verified and promoted.\n\n"
        "### Dependency rule\n"
        "The parent remains open and paused until this escalation capability is verified/completed, then Recovery automatically resumes it with a fresh material-state epoch.\n"
    )
    created = request(
        repository,
        token,
        "POST",
        "/issues",
        {
            "title": title[:240],
            "body": body,
            "labels": ["genesis-task", "genesis-repair", "genesis-autonomous", CAPABILITY_GAP_LABEL],
        },
    )
    if not isinstance(created, dict) or not int(created.get("number") or 0):
        raise RuntimeError("GitHub did not return a valid capability escalation Issue")
    return created


def capability_ready(repository: str, token: str, number: int) -> bool:
    issue = request(repository, token, "GET", f"/issues/{int(number)}")
    if not isinstance(issue, dict):
        return False
    issue_labels = labels(issue)
    state = str(issue.get("state") or "").lower()
    reason = str(issue.get("state_reason") or "").lower()
    return "genesis-verified" in issue_labels or (state == "closed" and reason == "completed")


def _post_once(repository: str, token: str, number: int, comments: list[dict], marker: str, body: str) -> None:
    if any(marker in str(row.get("body") or "") for row in comments):
        return
    request(repository, token, "POST", f"/issues/{number}/comments", {"body": body})


def pause_for_capability(
    repository: str,
    token: str,
    issue: dict,
    comments: list[dict],
    target: str,
    reason: str,
) -> dict:
    number = int(issue.get("number") or 0)
    if CAPABILITY_WORK_PREFIX in str(issue.get("body") or ""):
        # Capability work must not escape the autonomous loop. Do not create a
        # recursive capability chain and do not park it for a human. Hand the
        # same authoritative Issue back to Agentic routing so it can derive an
        # isolated architecture-extension implementation and continue through
        # the normal solve -> verify -> close lifecycle.
        ensure_label(
            repository,
            token,
            "genesis-needs-routing",
            "fbca04",
            "Agentic Lab must derive a safer implementation route for this open Issue",
        )
        request(
            repository,
            token,
            "POST",
            f"/issues/{number}/labels",
            {"labels": ["genesis-needs-routing", AGENTIC_LABEL, "genesis-autonomous"]},
        )
        for label in (
            "genesis-repair-in-progress",
            "genesis-validating",
            "genesis-deferred",
            EXHAUSTED_LABEL,
            NEEDS_HUMAN_LABEL,
        ):
            remove_label(repository, token, number, label)
        marker = "<!-- genesis-capability-self-reroute -->"
        _post_once(
            repository,
            token,
            number,
            comments,
            marker,
            (
                f"{marker}\n"
                "Genesis exhausted the current capability-builder strategies without a verified solution. "
                "This same capability Issue remains autonomous and is returned to Agentic routing for a bounded "
                "architecture-extension implementation. No child capability Issue is created."
            ),
        )
        return {"status": "reroute_capability", "issue_number": number, "reason": reason}

    consumed_capability = released_capability_for_reason(comments, reason)
    if not consumed_capability:
        capability = ensure_capability_issue(repository, token, issue, target, reason)
        capability_number = int(capability.get("number") or 0)
        # Already-ready dependencies can be released without a waiting marker.
        # Match only the verified dependency selected for this blocker.
        if capability_number and any(
            str(row.get("body") or "").startswith(f"{CAPABILITY_RELEASE_PREFIX}{capability_number} -->")
            for row in comments
        ) and capability_ready(repository, token, capability_number):
            consumed_capability = capability_number
    if consumed_capability:
        capability_class = _capability_class(reason)
        escalation = ensure_capability_escalation_issue(
            repository,
            token,
            issue,
            target,
            capability_class,
            consumed_capability,
        )
        escalation_number = int(escalation.get("number") or 0)

        if escalation_number and capability_ready(repository, token, escalation_number):
            refreshed = _release_waiting_issue(
                repository,
                token,
                issue,
                comments,
                escalation_number,
            )
            marker = f"<!-- genesis-capability-class-escalated:{capability_class}:{escalation_number} -->"
            _post_once(
                repository,
                token,
                number,
                refreshed,
                marker,
                (
                    f"{marker}\n"
                    f"Genesis consumed capability #{consumed_capability}, then verified stronger escalation capability "
                    f"#{escalation_number} for blocker class `{capability_class}`. The parent is re-armed for a fresh "
                    "autonomous repair epoch."
                ),
            )
            try:
                wake_lab_recovery(lambda method, path, payload: request(repository, token, method, path, payload))
            except Exception:
                pass
            return {
                "status": "capability_escalation_already_ready",
                "issue_number": number,
                "capability_issue": consumed_capability,
                "escalation_issue": escalation_number,
                "reason": capability_class,
                "released": True,
            }

        ensure_label(
            repository,
            token,
            WAITING_CAPABILITY_LABEL,
            "fbca04",
            "Parent Issue is open but paused until a linked Genesis capability is verified",
        )
        request(
            repository,
            token,
            "POST",
            f"/issues/{number}/labels",
            {"labels": [WAITING_CAPABILITY_LABEL, EXHAUSTED_LABEL, AGENTIC_LABEL]},
        )
        for label in ACTIVE_LABELS | {"genesis-autonomous", "genesis-deferred", NEEDS_HUMAN_LABEL}:
            remove_label(repository, token, number, label)

        marker = f"{CAPABILITY_DEPENDENCY_PREFIX}{escalation_number} -->"
        _post_once(
            repository,
            token,
            number,
            comments,
            marker,
            (
                f"{marker}\n"
                f"Genesis already consumed verified capability Issue #{consumed_capability} for blocker class "
                f"`{capability_class}`, but the blocker returned. Instead of stopping for maintainer review, "
                f"Genesis escalated autonomously to stronger reusable capability Issue #{escalation_number}. "
                "The parent remains open and paused until that capability is independently verified."
            ),
        )
        escalation_comments = issue_comments(repository, token, escalation_number)
        parent_marker = f"<!-- genesis-capability-parent:{number} -->"
        _post_once(
            repository,
            token,
            escalation_number,
            escalation_comments,
            parent_marker,
            (
                f"{parent_marker}\n"
                f"Capability escalation #{escalation_number} must unlock parent Issue #{number} after prior verified "
                f"capability #{consumed_capability} proved insufficient for blocker class `{capability_class}`."
            ),
        )
        try:
            wake_lab_recovery(lambda method, path, payload: request(repository, token, method, path, payload))
        except Exception:
            pass
        return {
            "status": "waiting_capability_escalation",
            "issue_number": number,
            "capability_issue": consumed_capability,
            "escalation_issue": escalation_number,
            "reason": capability_class,
            "requires_human": False,
        }

    # A previously created capability dependency may already be verified.
    # Never recreate a waiting loop around a satisfied dependency.
    if capability_number and capability_ready(repository, token, capability_number):
        refreshed = _release_waiting_issue(
            repository,
            token,
            issue,
            comments,
            capability_number,
        )
        # Re-enter Recovery immediately. The capability-release marker changes
        # the material state and therefore starts a fresh anti-stuck epoch on
        # the next pass. Without this handoff an exhausted sequential-focus
        # issue can remain open with no worker even though its dependency is
        # already verified.
        try:
            wake_lab_recovery(lambda method, path, payload: request(repository, token, method, path, payload))
        except Exception:
            pass
        return {
            "status": "capability_already_ready",
            "issue_number": number,
            "capability_issue": capability_number,
            "reason": reason,
            "released": True,
        }

    ensure_label(
        repository,
        token,
        WAITING_CAPABILITY_LABEL,
        "fbca04",
        "Parent Issue is open but paused until a linked Genesis capability is verified",
    )
    request(
        repository,
        token,
        "POST",
        f"/issues/{number}/labels",
        {"labels": [WAITING_CAPABILITY_LABEL, EXHAUSTED_LABEL, AGENTIC_LABEL]},
    )
    for label in ("genesis-repair-in-progress", "genesis-validating", "genesis-autonomous", "genesis-deferred"):
        remove_label(repository, token, number, label)

    marker = f"{CAPABILITY_DEPENDENCY_PREFIX}{capability_number} -->"
    _post_once(
        repository,
        token,
        number,
        comments,
        marker,
        (
            f"{marker}\n"
            f"Genesis identified a repair-capability dependency after trying materially different methods. Parent Issue #{number} stays open but is paused. "
            f"Capability Issue #{capability_number} must be verified before this Issue resumes. Blocker: `{reason or 'strategy_set_exhausted'}`."
        ),
    )

    capability_comments = issue_comments(repository, token, capability_number)
    parent_marker = f"<!-- genesis-capability-parent:{number} -->"
    _post_once(
        repository,
        token,
        capability_number,
        capability_comments,
        parent_marker,
        (
            f"{parent_marker}\n"
            f"Shared capability dependency also blocks parent Issue #{number}. The parent remains independently paused and will be released when this capability is verified/completed."
        ),
    )

    try:
        wake_lab_recovery(lambda method, path, payload: request(repository, token, method, path, payload))
    except Exception:
        pass

    return {
        "status": "waiting_capability",
        "issue_number": number,
        "capability_issue": capability_number,
        "reason": reason,
    }


def _release_waiting_issue(
    repository: str,
    token: str,
    issue: dict,
    comments: list[dict],
    dependency: int,
) -> list[dict]:
    number = int(issue.get("number") or 0)
    for label in (WAITING_CAPABILITY_LABEL, "genesis-blocked", "genesis-deferred", EXHAUSTED_LABEL, NEEDS_HUMAN_LABEL):
        remove_label(repository, token, number, label)
    request(
        repository,
        token,
        "POST",
        f"/issues/{number}/labels",
        {"labels": ["genesis-autonomous", AGENTIC_LABEL]},
    )
    marker = f"{CAPABILITY_RELEASE_PREFIX}{dependency} -->"
    _post_once(
        repository,
        token,
        number,
        comments,
        marker,
        (
            f"{marker}\n"
            f"Capability Issue #{dependency} is verified/completed. Genesis is releasing this parent Issue for a fresh Agentic Lab strategy cycle using the new capability state."
        ),
    )
    return issue_comments(repository, token, number)


def release_ready_capability_dependencies(repository: str, token: str) -> list[int]:
    released: list[int] = []
    for issue in _all_issues(repository, token):
        if str(issue.get("state") or "").lower() != "open":
            continue
        issue_labels = labels(issue)
        if WAITING_CAPABILITY_LABEL not in issue_labels:
            continue
        number = int(issue.get("number") or 0)
        if number <= 0:
            continue
        comments = issue_comments(repository, token, number)
        dependency = unresolved_capability_dependency(comments)
        if not dependency or not capability_ready(repository, token, dependency):
            continue
        _release_waiting_issue(repository, token, issue, comments, dependency)
        released.append(number)
    return released


DISPATCH_WORKFLOWS = (
    "genesis-agentic-strategy-worker.yml",
    "genesis-deepseek-agentic-solver.yml",
)


def inactive_dispatch_workflows(repository: str, token: str) -> list[str]:
    """Return the dispatch target workflows that are not currently active.

    Anything other than an explicit state "active" is treated as inactive (fail closed),
    so Recovery never reserves, labels or comments on an Issue it cannot hand off.
    """
    inactive: list[str] = []
    for workflow in DISPATCH_WORKFLOWS:
        try:
            info = request(repository, token, "GET", f"/actions/workflows/{workflow}")
        except Exception:
            inactive.append(workflow)
            continue
        if not isinstance(info, dict) or info.get("state") != "active":
            inactive.append(workflow)
    return inactive


def architecture_creation_blocker(issue: dict, target: str) -> dict | None:
    """An incomplete creation route may not consume an existing-file repair slot."""
    body = str(issue.get("body") or "")
    if (
        issue_task_type(body) != "architecture_expansion"
        or not target.startswith("genesis/architecture_extensions/")
        or not target.endswith(".py")
        or ".." in Path(target).parts
        or (ROOT / target).is_file()
    ):
        return None
    new_target = re.search(r"^- \*\*Architecture new target:\*\* `([^`]+)`", body, re.M)
    if (
        "genesis-architecture-route" in labels(issue)
        and "<!-- genesis-architecture-plan:" in body
        and new_target is not None
        and new_target.group(1) == target
    ):
        return None
    return {
        "status": "skipped",
        "reason": "architecture_creation_route_missing",
        "issue_number": int(issue.get("number") or 0),
        "target": target,
    }


def reserve_and_dispatch(repository: str, token: str) -> dict:
    inactive = inactive_dispatch_workflows(repository, token)
    # DeepSeek is an optional escalation lane, not a prerequisite for standard
    # Agentic repair. An unavailable optional worker must not freeze the queue.
    required_inactive = [
        workflow for workflow in inactive
        if workflow == "genesis-agentic-strategy-worker.yml"
    ]
    if required_inactive:
        # Never reserve an issue when the mandatory worker cannot accept it.
        result = {"status": "idle", "reason": "dispatch_workflow_inactive", "workflows": required_inactive}
        print(json.dumps(result, sort_keys=True))
        return result

    released_parents = release_ready_capability_dependencies(repository, token)
    if released_parents:
        print(json.dumps({
            "status": "released_verified_capability_parents",
            "parents": released_parents,
            "count": len(released_parents),
        }, sort_keys=True))

    ordered_issues = _live_priority_order(
        repository,
        token,
        open_agentic_issues(repository, token),
    )
    for issue in ordered_issues:
        if str(issue.get("state") or "").lower() == "closed":
            continue

        issue_labels = labels(issue)
        if "genesis-verified" in issue_labels:
            continue

        number = int(issue.get("number") or 0)
        if number <= 0:
            continue

        comments = issue_comments(repository, token, number)
        lifecycle_block = local_claim_block_reason(issue, comments)
        if lifecycle_block:
            for stale_label in (
                "genesis-repair-in-progress",
                "genesis-validating",
                "genesis-autonomous",
                "genesis-deferred",
                "genesis-blocked",
                EXHAUSTED_LABEL,
                NEEDS_HUMAN_LABEL,
                AGENTIC_LABEL,
            ):
                remove_label(repository, token, number, stale_label)
            continue

        dependency = unresolved_capability_dependency(comments)
        if dependency:
            if not capability_ready(repository, token, dependency):
                continue
            comments = _release_waiting_issue(repository, token, issue, comments, dependency)
            issue_labels -= {WAITING_CAPABILITY_LABEL, "genesis-blocked", "genesis-deferred", EXHAUSTED_LABEL, NEEDS_HUMAN_LABEL}
            issue_labels |= {"genesis-autonomous", AGENTIC_LABEL}
        elif WAITING_CAPABILITY_LABEL in issue_labels:
            continue

        if issue_labels & ACTIVE_LABELS:
            continue

        body = str(issue.get("body") or "")
        target = explicit_target(body)
        lane = safe_lane(target)
        creation_blocker = architecture_creation_blocker(issue, target)
        if creation_blocker is not None:
            print(json.dumps(creation_blocker, sort_keys=True))
            continue
        if not lane:
            # An unsafe/missing target is a routing condition, not a reason to
            # silently skip the authoritative Issue. Mark it for retargeting so
            # Agentic routing can derive a safe implementation path.
            for label in ACTIVE_LABELS | {EXHAUSTED_LABEL, "genesis-blocked", "genesis-deferred"}:
                remove_label(repository, token, number, label)
            ensure_label(
                repository,
                token,
                "genesis-needs-routing",
                "fbca04",
                "Genesis needs a safer implementation target before autonomous repair can continue",
            )
            request(
                repository,
                token,
                "POST",
                f"/issues/{number}/labels",
                {"labels": ["genesis-needs-routing", AGENTIC_LABEL, "genesis-autonomous"]},
            )
            _post_once(
                repository,
                token,
                number,
                comments,
                "<!-- genesis-policy-block-rerouted -->",
                (
                    "<!-- genesis-policy-block-rerouted -->\n"
                    f"Genesis classified target `{target}` as protected/unsupported for the current repair lane. "
                    "This is a routing/policy condition, not a reusable capability gap. The Issue remains open "
                    "and is marked for Agentic retargeting to a safe implementation path."
                ),
            )
            continue

        # Agentic Lab owns integration-sensitive classification and guidance.
        # Legacy integration workflow is now only a manual compatibility wake-up.
        apply_integration_route(repository, token, issue, target)

        state_token, comments = ensure_anti_stuck_epoch(
            repository, token, issue, comments, target
        )
        migration_preserve = any(
            str(row.get("body") or "").startswith(f"{MIGRATION_PRESERVE_PREFIX}{_latest_stable_base(comments)} -->")
            for row in comments
        )
        # Explicit same-target attempt markers are the durable retry ledger.
        # Use them across duplicate/legacy state markers so a controller wake
        # cannot make an already-consumed strategy look unused. Capability
        # releases are already a hard boundary inside target_attempt_history().
        epoch_history = attempt_history(comments, state_token, target)
        durable_history = target_attempt_history(comments, target)
        # Cross-epoch history exists only to migrate legacy controller state.
        # Once Genesis has an explicit stable material-state marker, a genuinely
        # new epoch must re-arm strategies; otherwise repaired code/tests can
        # never escape exhaustion because old same-target failures dominate.
        history = durable_history if migration_preserve else epoch_history
        status = latest_result_status(comments, state_token)
        if migration_preserve and durable_history and durable_history[-1].result:
            status = durable_history[-1].result.strip().lower()
        policy = anti_stuck_decision(history)

        if status == "blocked_protected_or_unsupported_target":
            # Worker rejection historically conflated an actually unsafe target
            # with stale/not-owned reservations. Re-evaluate the CURRENT target
            # before parking the authoritative Issue. If safe_lane() accepts it,
            # the rejection was not a present routing blocker and the same Issue
            # must remain in the autonomous chain.
            if not safe_lane(target):
                for label in ACTIVE_LABELS | {EXHAUSTED_LABEL, "genesis-blocked", "genesis-deferred"}:
                    remove_label(repository, token, number, label)
                ensure_label(
                    repository,
                    token,
                    "genesis-needs-routing",
                    "fbca04",
                    "Genesis needs a safer implementation target before autonomous repair can continue",
                )
                request(
                    repository,
                    token,
                    "POST",
                    f"/issues/{number}/labels",
                    {"labels": ["genesis-needs-routing", AGENTIC_LABEL, "genesis-autonomous"]},
                )
                _post_once(
                    repository,
                    token,
                    number,
                    comments,
                    "<!-- genesis-policy-block-rerouted -->",
                    (
                        "<!-- genesis-policy-block-rerouted -->\n"
                        f"Genesis classified target `{target}` as protected/unsupported for the current repair lane. "
                        "This is a routing/policy condition, not a reusable capability gap. The Issue remains open and "
                        "is removed from autonomous repair until a safer target is derived."
                    ),
                )
                continue

            # Current route is valid: clear a stale routing hold and let
            # anti-stuck/capability policy choose the next material attempt.
            remove_label(repository, token, number, "genesis-needs-routing")
            status = ""

        if capability_gap_status(status) or policy.action == "capability":
            result = pause_for_capability(
                repository,
                token,
                issue,
                comments,
                target,
                status or policy.reason,
            )
            print(json.dumps(result, sort_keys=True))
            if result.get("status") != "capability_already_ready":
                return result

            # A satisfied dependency is a material state change. Recompute the
            # epoch and strategy immediately so this same Recovery pass can
            # dispatch the released parent instead of idling until another wake.
            comments = issue_comments(repository, token, number)
            state_token, comments = ensure_anti_stuck_epoch(
                repository, token, issue, comments, target
            )
            history = attempt_history(comments, state_token, target)
            policy = anti_stuck_decision(history)
            status = latest_result_status(comments, state_token)

        provider = "agentic-default"
        gene = "Gene 0"
        workflow = "genesis-agentic-strategy-worker.yml"

        if policy.action == "switch_lane" and policy.provider == "qwen3":
            provider = "qwen3"
            strategy = "qwen3_fallback"
        elif policy.action == "switch_lane" and policy.provider == "deepseek":
            # A DeepSeek handoff is useful only if the worker actually accepts
            # ownership. Repeated lane-switch comments without a matching
            # DeepSeek attempt are durable evidence that the transport/workflow
            # is unavailable for this material state. Continue the SAME Issue
            # through the next unused standard Agentic strategy instead of
            # freezing or creating another dependency.
            release_index = _latest_release_index(comments)
            recent_comments = comments[release_index + 1 :]
            deepseek_switches = sum(
                "<!-- genesis-anti-stuck-lane-switch:deepseek -->" in str(row.get("body") or "")
                for row in recent_comments
            )
            deepseek_attempts = sum(
                "<!-- genesis-deepseek-attempt:" in str(row.get("body") or "")
                for row in recent_comments
            )
            deepseek_exhausted = any(
                "<!-- genesis-deepseek-epoch-exhausted:" in str(row.get("body") or "")
                for row in recent_comments
            )
            deepseek_transport_failed = deepseek_switches > deepseek_attempts

            if deepseek_transport_failed or "genesis-deepseek-agentic-solver.yml" in inactive:
                remove_label(repository, token, number, DEEPSEEK_HANDOFF_LABEL)
                provider = "agentic-default"
                gene = "Gene 0"
                workflow = "genesis-agentic-strategy-worker.yml"
                strategy = next_lane_strategy(
                    target_attempt_history(comments, target),
                    provider=provider,
                    gene=gene,
                    target=target,
                    strategies=STRATEGIES,
                )
                if not strategy:
                    result = pause_for_capability(
                        repository,
                        token,
                        issue,
                        comments,
                        target,
                        "standard_strategy_epoch_exhausted_after_deepseek_transport_failure",
                    )
                    print(json.dumps(result, sort_keys=True))
                    return result
                _post_once(
                    repository,
                    token,
                    number,
                    comments,
                    "<!-- genesis-deepseek-transport-bypass -->",
                    (
                        "<!-- genesis-deepseek-transport-bypass -->\n"
                        "Genesis detected an unavailable DeepSeek lane or a handoff without an accepted attempt. "
                        f"The same Issue will continue through standard Agentic strategy `{strategy}`; "
                        "no successor Issue is created and the authoritative chain is unchanged."
                    ),
                )
            elif deepseek_exhausted:
                result = pause_for_capability(
                    repository,
                    token,
                    issue,
                    comments,
                    target,
                    "deepseek_strategy_epoch_exhausted",
                )
                print(json.dumps(result, sort_keys=True))
                return result
            else:
                provider = "deepseek"
                gene = "Gene 003"
                workflow = "genesis-deepseek-agentic-solver.yml"
                strategy = next_lane_strategy(
                    history,
                    provider=provider,
                    gene=gene,
                    target=target,
                    strategies=("evidence_first", "alternative_implementation", "diagnostic_reframe"),
                )
                if not strategy:
                    result = pause_for_capability(
                        repository,
                        token,
                        issue,
                        comments,
                        target,
                        "deepseek_strategy_epoch_exhausted",
                    )
                    print(json.dumps(result, sort_keys=True))
                    return result
        else:
            strategy = next_lane_strategy(
                history,
                provider=provider,
                gene=gene,
                target=target,
                strategies=STRATEGIES,
            )

        # Hard idempotency boundary: explicit attempt comments are the durable
        # reservation ledger. Even if an epoch/history parser is confused by
        # legacy duplicate state markers, never redispatch the same
        # provider/gene/target/strategy tuple after the latest capability
        # release. Advance to the next unused strategy instead.
        reservation_history = durable_history if migration_preserve else epoch_history
        durable_keys = {attempt.material_key for attempt in reservation_history}
        if strategy:
            candidate_key = Attempt(
                strategy=strategy,
                provider=provider,
                gene=gene,
                target=target,
                blocker=status,
            ).material_key
            if candidate_key in durable_keys:
                strategy = next_lane_strategy(
                    reservation_history,
                    provider=provider,
                    gene=gene,
                    target=target,
                    strategies=(
                        ("evidence_first", "alternative_implementation", "diagnostic_reframe")
                        if provider == "deepseek"
                        else STRATEGIES
                    ),
                )

        if not strategy:
            result = pause_for_capability(
                repository,
                token,
                issue,
                comments,
                target,
                "strategy_set_exhausted",
            )
            print(json.dumps(result, sort_keys=True))
            return result

        candidate = Attempt(
            strategy=strategy,
            provider=provider,
            gene=gene,
            target=target,
            blocker=status,
        )
        if materially_equivalent_attempt(history, candidate):
            # Reject duplicate work before it consumes a repair slot and let the
            # loop consider another eligible Issue.
            continue

        ensure_label(
            repository,
            token,
            AGENTIC_LABEL,
            "8250df",
            "Normal bounded solver exhausted; Agentic Lab owns materially different recovery strategies for this open Issue",
        )
        for label in ("genesis-deferred", "genesis-blocked", EXHAUSTED_LABEL, NEEDS_HUMAN_LABEL):
            remove_label(repository, token, number, label)
        claim_labels = ["genesis-autonomous", AGENTIC_LABEL]
        if provider == "deepseek":
            ensure_label(
                repository,
                token,
                DEEPSEEK_HANDOFF_LABEL,
                "0e8a16",
                "DeepSeek handoff dispatched and awaiting accept/reject acknowledgement",
            )
            claim_labels.insert(0, DEEPSEEK_HANDOFF_LABEL)
        else:
            claim_labels.insert(0, "genesis-repair-in-progress")
        request(
            repository,
            token,
            "POST",
            f"/issues/{number}/labels",
            {"labels": claim_labels},
        )

        if not has_state_marker(comments, state_token):
            request(
                repository,
                token,
                "POST",
                f"/issues/{number}/comments",
                {
                    "body": (
                        f"{state_marker(state_token)}\n"
                        "Genesis Anti-Stuck Controller established the initial material-state epoch "
                        "after preserving prior lane-local attempt history."
                    )
                },
            )

        strategy_marker = f"{STRATEGY_MARKER_PREFIX}{strategy} -->"
        if provider == "deepseek":
            comment_body = (
                "<!-- genesis-anti-stuck-lane-switch:deepseek -->\n"
                f"Genesis Anti-Stuck Controller is switching Issue #{number} to provider `deepseek` "
                f"through supporting Gene `Gene 003` for state epoch `{state_token}`. "
                "The DeepSeek lane records its own concrete attempt only after it accepts the reservation, "
                "so a failed handoff does not consume an attempt."
            )
        else:
            comment_body = (
                f"{attempt_marker(candidate)}\n"
                f"{strategy_marker}\n"
                f"Genesis Anti-Stuck Controller selected provider `{provider}`, supporting Gene `{gene}`, "
                f"and materially different strategy `{strategy}` for state epoch `{state_token}`. "
                "Prior failure evidence remains attached to this same authoritative Issue. "
                "Validation, protected-file, signing, secret, exact-promotion, and owner-control boundaries remain mandatory."
            )
        request(
            repository,
            token,
            "POST",
            f"/issues/{number}/comments",
            {"body": comment_body},
        )

        dispatch_path = (
            "/actions/workflows/genesis-deepseek-agentic-solver.yml/dispatches"
            if workflow == "genesis-deepseek-agentic-solver.yml"
            else "/actions/workflows/genesis-agentic-strategy-worker.yml/dispatches"
        )
        dispatch_inputs = {"issue_number": str(number)}
        if workflow == "genesis-agentic-strategy-worker.yml":
            dispatch_inputs["strategy"] = strategy
        elif workflow == "genesis-deepseek-agentic-solver.yml":
            dispatch_inputs["target"] = target
            dispatch_inputs["strategy"] = strategy
            dispatch_inputs["state_token"] = state_token

        try:
            request(
                repository,
                token,
                "POST",
                dispatch_path,
                {"ref": "main", "inputs": dispatch_inputs},
            )
        except Exception as exc:
            if workflow == "genesis-deepseek-agentic-solver.yml":
                # A provider workflow failure must not freeze the authoritative
                # issue chain. Release the DeepSeek handoff and immediately use
                # the next unused standard Agentic strategy on this same Issue.
                remove_label(repository, token, number, DEEPSEEK_HANDOFF_LABEL)
                fallback_history = target_attempt_history(
                    issue_comments(repository, token, number),
                    target,
                )
                fallback_strategy = next_lane_strategy(
                    fallback_history,
                    provider="agentic-default",
                    gene="Gene 0",
                    target=target,
                    strategies=STRATEGIES,
                )
                if fallback_strategy:
                    request(
                        repository,
                        token,
                        "POST",
                        f"/issues/{number}/labels",
                        {"labels": ["genesis-repair-in-progress", "genesis-autonomous", AGENTIC_LABEL]},
                    )
                    fallback_candidate = Attempt(
                        strategy=fallback_strategy,
                        provider="agentic-default",
                        gene="Gene 0",
                        target=target,
                    )
                    request(
                        repository,
                        token,
                        "POST",
                        f"/issues/{number}/comments",
                        {
                            "body": (
                                f"{attempt_marker(fallback_candidate)}\n"
                                f"{STRATEGY_MARKER_PREFIX}{fallback_strategy} -->\n"
                                "<!-- genesis-deepseek-handoff-fallback -->\n"
                                "DeepSeek dispatch could not start, so Genesis immediately "
                                f"continued the same Issue through standard Agentic strategy `{fallback_strategy}` "
                                "instead of leaving the chain pending."
                            )
                        },
                    )
                    request(
                        repository,
                        token,
                        "POST",
                        "/actions/workflows/genesis-agentic-strategy-worker.yml/dispatches",
                        {
                            "ref": "main",
                            "inputs": {
                                "issue_number": str(number),
                                "strategy": fallback_strategy,
                            },
                        },
                    )
                    provider = "agentic-default"
                    gene = "Gene 0"
                    workflow = "genesis-agentic-strategy-worker.yml"
                    strategy = fallback_strategy
                else:
                    remove_label(repository, token, number, "genesis-autonomous")
                    request(
                        repository,
                        token,
                        "POST",
                        f"/issues/{number}/labels",
                        {"labels": [EXHAUSTED_LABEL, AGENTIC_LABEL]},
                    )
                    raise
            else:
                # A disabled worker or transport failure is NOT a failed code
                # repair. Release the reservation without exhausting the Issue.
                # Keep the diagnostic on the authoritative Issue for recovery.
                remove_label(repository, token, number, "genesis-repair-in-progress")
                remove_label(repository, token, number, "genesis-autonomous")
                request(
                    repository, token, "POST", f"/issues/{number}/comments",
                    {"body": (
                        "<!-- genesis-agentic-dispatch-unavailable -->\\n"
                        f"Agentic worker dispatch unavailable for `{workflow}`. "
                        "No candidate was executed or validated. The reservation "
                        "was released; the Issue remains open for an enabled lane. "
                        f"Reason: {type(exc).__name__}."
                    )},
                )
                result = {
                    "status": "dispatch_unavailable",
                    "issue_number": number,
                    "workflow": workflow,
                    "reason": type(exc).__name__,
                }
                print(json.dumps(result, sort_keys=True))
                return result

        result = {
            "status": "dispatched",
            "issue_number": number,
            "target": target,
            "lane": lane,
            "strategy": strategy,
            "provider": provider,
            "gene": gene,
            "state_token": state_token,
            "workflow": workflow,
        }
        print(json.dumps(result, sort_keys=True))
        return result

    result = {"status": "idle", "reason": "no_safely_routable_agentic_issue"}
    print(json.dumps(result, sort_keys=True))
    return result


def main() -> int:
    repository = os.environ.get("GITHUB_REPOSITORY", "").strip()
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not repository or not token:
        raise RuntimeError("GITHUB_REPOSITORY and GITHUB_TOKEN are required")
    reserve_and_dispatch(repository, token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
