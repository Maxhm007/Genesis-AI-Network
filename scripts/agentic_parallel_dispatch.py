from __future__ import annotations

from datetime import datetime, timezone
import json
import os
import re

try:
    from scripts import agentic_lab_capability_first_dispatch as policy
    from scripts import agentic_lab_recovery_dispatch as agentic
    from scripts import agentic_repair_probe
except ModuleNotFoundError:
    # Direct execution via "python scripts/agentic_parallel_dispatch.py" places
    # scripts/ itself on sys.path; package-style imports are then unavailable.
    import agentic_lab_capability_first_dispatch as policy
    import agentic_lab_recovery_dispatch as agentic
    import agentic_repair_probe
from genesis.autonomy_kernel import decide_issue
from genesis.comment_trust import is_automation_comment
from genesis.issue_governor import issue_value_score


# Genesis runs a bounded parallel worker pool. Development and recovery lanes
# are independently configurable so normal work can continue while automation
# or capability failures are repaired. Issues targeting the same file/module
# are never admitted together, so parallelism cannot create same-target edits.
#
# Defaults: 4 development + 2 recovery workers = 6 issue workers. The Action
# Repair Worker is intentionally separate and can run alongside this pool.
def _positive_int_env(name: str, default: int, *, maximum: int = 12) -> int:
    raw = os.environ.get(name, "").strip()
    try:
        value = int(raw) if raw else default
    except ValueError:
        value = default
    return max(1, min(value, maximum))


DEVELOPMENT_SLOTS = _positive_int_env("GENESIS_AGENTIC_DEVELOPMENT_SLOTS", 4)
RECOVERY_SLOTS = _positive_int_env("GENESIS_AGENTIC_RECOVERY_SLOTS", 2)
MAX_PARALLEL = min(
    _positive_int_env("GENESIS_AGENTIC_MAX_PARALLEL", 6),
    DEVELOPMENT_SLOTS + RECOVERY_SLOTS,
)
SEQUENTIAL_FOCUS_LABEL = "genesis-sequential-focus"  # deprecated compatibility label

RECOVERY_LABELS = {
    "genesis-solver-exhausted",
    "genesis-capability-gap",
    "genesis-blocked",
    "genesis-needs-routing",
    "genesis-waiting-capability",
}

KERNEL_DISPATCH_ACTIONS = {"dispatch_solver", "recover_with_new_strategy"}
NOOP_COOLDOWN_MINUTES = 30
NOOP_COOLDOWN_MARKER = "<!-- genesis-agentic-noop-cooldown -->"

if "qwen3_fallback" not in agentic.STRATEGIES:
    agentic.STRATEGIES = (*agentic.STRATEGIES, "qwen3_fallback")


def _created_at(issue: dict) -> datetime:
    raw = str(issue.get("created_at") or issue.get("createdAt") or "").strip()
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _updated_at(issue: dict) -> datetime:
    raw = str(issue.get("updated_at") or issue.get("updatedAt") or issue.get("created_at") or issue.get("createdAt") or "").strip()
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _repeat_failure_pause(comments: list[dict], *, now: datetime | None = None) -> bool:
    """Yield one hour after two distinct workers hit the same diagnostic."""
    current = now or datetime.now(timezone.utc)
    previous = None
    for row in reversed(comments):
        if not is_automation_comment(row):
            continue
        body = str(row.get("body") or "")
        if body.startswith(("<!-- genesis-anti-stuck-state:", "<!-- genesis-agentic-capability-release:")):
            return False
        if not body.startswith("<!-- genesis-agentic-strategy-result:"):
            continue
        header, marker, payload = body.partition("<!-- genesis-agentic-failure-evidence -->")
        run = re.search(r"Worker run: (\d+)\.", header)
        if not marker or not run or "did not produce a verified promotion" not in header:
            return False
        try:
            result = json.loads(payload.split("```json\n", 1)[1].split("\n```", 1)[0])
        except (ValueError, IndexError, RecursionError):
            return False
        if not isinstance(result, dict):
            return False
        failure = result.get("provider_failure")
        if not isinstance(failure, dict):
            # Scope/permission failures carry old repair memory unchanged.
            # Only a failed validation run guarantees a new last record.
            if result.get("repair_status") != "repair_failed_validation":
                return False
            memory = result.get("repair_memory")
            failure = memory[-1] if isinstance(memory, list) and memory else None
            if not isinstance(failure, dict) or failure.get("outcome") not in {
                "tests_failed", "candidate_not_committed", "preflight_failed"
            }:
                return False
        detail = failure.get("validation") if isinstance(failure, dict) else None
        if not isinstance(detail, str) or not detail.strip():
            return False
        # Match the actual test or diagnostic, not a broad "retry" status.
        # Durations vary between runs, but a different error in the same
        # test is a new signal. Keep all diagnostics and their values.
        signature = re.sub(r" in \d+(?:\.\d+)?s$", "", detail.strip())
        if previous is not None:
            return previous == signature and run.group(1) != latest_run
        age = (current - _created_at(row)).total_seconds()
        if not 0 <= age < 3600:
            return False
        previous, latest_run = signature, run.group(1)
    return False


def _recent_noop_cooldown(comments: list[dict], *, now: datetime | None = None) -> bool:
    current = now or datetime.now(timezone.utc)
    cutoff = current.timestamp() - (NOOP_COOLDOWN_MINUTES * 60)
    for row in reversed(comments):
        if NOOP_COOLDOWN_MARKER not in str(row.get("body") or ""):
            continue
        raw = str(row.get("created_at") or "").strip()
        try:
            created = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return False
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        return created.timestamp() >= cutoff
    return False


def _record_noop_cooldown(repository: str, token: str, issue_number: int, *, status: str, reason: str, comments_cache: dict[int, list[dict]]) -> None:
    if issue_number <= 0:
        return
    comments = comments_cache.get(issue_number)
    if comments is None:
        try:
            comments = policy._all_issue_comments(repository, token, issue_number)
        except RuntimeError:
            return
        comments_cache[issue_number] = comments
    now = datetime.now(timezone.utc)
    if _recent_noop_cooldown(comments, now=now):
        return
    body = (
        NOOP_COOLDOWN_MARKER + "\n"
        + "**Genesis bounded no-op cooldown**\n\n"
        + "This issue produced bounded no-op status `" + (status or "unknown") + "` with reason `" + (reason or "unknown") + "`. "
        + "Genesis will temporarily deprioritize it for " + str(NOOP_COOLDOWN_MINUTES) + " minutes so later Kernel-approved work can advance. "
        + "The issue remains open and authoritative; cooldown does not mark it solved or verified."
    )
    try:
        agentic.request(repository, token, "POST", f"/issues/{issue_number}/comments", {"body": body})
    except RuntimeError:
        return
    comments.append({"body": body, "created_at": now.isoformat()})

def _severity(issue_labels: set[str]) -> str:
    lowered = {label.lower() for label in issue_labels}
    if lowered & {"critical", "severity-critical", "security-critical"}:
        return "critical"
    if lowered & {"high", "severity-high", "priority-high"}:
        return "high"
    if lowered & {"low", "severity-low", "priority-low"}:
        return "low"
    return "medium"


def _retry_depth(comments: list[dict]) -> int:
    markers = 0
    for row in comments:
        text = str(row.get("body") or "").lower()
        if (
            "genesis-agentic-strategy-result:" in text
            or "genesis-requeue-engine:" in text
            or "repair attempt" in text
            or "retry" in text
        ):
            markers += 1
    return markers


def _dependency_unlock_counts(
    issues: list[dict],
    comments_by_issue: dict[int, list[dict]],
) -> dict[int, int]:
    counts: dict[int, set[int]] = {}
    pattern = re.compile(r"genesis-capability-dependency:(\d+)")
    for issue in issues:
        parent = int(issue.get("number") or 0)
        corpus = [str(issue.get("body") or "")]
        corpus.extend(str(row.get("body") or "") for row in comments_by_issue.get(parent, []))
        for text in corpus:
            for match in pattern.finditer(text):
                dependency = int(match.group(1))
                if dependency > 0 and dependency != parent:
                    counts.setdefault(dependency, set()).add(parent)
    return {number: len(parents) for number, parents in counts.items()}


def _score_issue(
    issue: dict,
    comments: list[dict],
    *,
    unlock_count: int,
    now: datetime,
) -> dict:
    labels = agentic.labels(issue)
    age_hours = max(0.0, (now - _created_at(issue).astimezone(timezone.utc)).total_seconds() / 3600.0)
    retry_depth = _retry_depth(comments)
    owner_priority = 1.0 if labels & {"owner-priority", "owner_priority", "user-priority"} else 0.0
    is_capability = "genesis-capability-gap" in labels or "<!-- genesis-capability-work:" in str(issue.get("body") or "")
    reuse_value = 0.95 if is_capability else (0.85 if labels & {"genesis-capability", "capability-blocker"} else 0.65)
    success_probability = max(0.25, 0.9 - 0.07 * retry_depth)
    value = issue_value_score(
        severity=_severity(labels),
        blocked_issues=unlock_count,
        age_hours=age_hours,
        reuse_value=reuse_value,
        owner_priority=owner_priority,
        retry_depth=retry_depth,
        success_probability=success_probability,
    )
    return {
        "number": int(issue.get("number") or 0),
        "score": value.score,
        "breakdown": value.breakdown,
        "unlock_count": unlock_count,
        "retry_depth": retry_depth,
        "created_at": _created_at(issue).isoformat(),
    }


def _kernel_decomposition_order(issues: list[dict]) -> list[dict]:
    """Prioritize targetless work the Autonomy Kernel has already approved.

    Before this guard, a kernel-approved issue could be correctly classified as
    dispatch/recovery work and then silently disappear because the generic
    selector requires a safe target. Put those issues at the front of the
    decomposition pass so they receive a deterministic repository target first.

    Agentic-Lab-owned recovery work is preferred, then other recovery work, then
    fresh dispatchable work. Within a class, least-recently-touched work wins so
    repeatedly reprocessed old issues cannot starve untouched later work.
    """
    now = datetime.now(timezone.utc)
    ranked: list[tuple[int, float, int, dict]] = []
    remainder: list[dict] = []
    for index, issue in enumerate(issues):
        if not policy._actionable(issue):
            remainder.append(issue)
            continue
        target = agentic.explicit_target(str(issue.get("body") or ""))
        if agentic.safe_lane(target):
            remainder.append(issue)
            continue
        decision = decide_issue(issue, now=now)
        if decision.action not in KERNEL_DISPATCH_ACTIONS:
            remainder.append(issue)
            continue
        labels = agentic.labels(issue)
        owned = 0 if agentic.AGENTIC_LABEL in labels else 1
        action_rank = 0 if decision.action == "recover_with_new_strategy" else 1
        ranked.append((owned * 10 + action_rank, _updated_at(issue).timestamp(), index, issue))

    ranked.sort(key=lambda row: (row[0], row[1], row[2]))
    prioritized = [row[3] for row in ranked]
    prioritized_numbers = {int(row.get("number") or 0) for row in prioritized}
    return prioritized + [
        issue for issue in remainder
        if int(issue.get("number") or 0) not in prioritized_numbers
    ]


def _first_kernel_targetless_issue(issues: list[dict]) -> dict | None:
    """Return the highest-priority targetless issue the Kernel already approved."""
    ordered = _kernel_decomposition_order(issues)
    now = datetime.now(timezone.utc)
    for issue in ordered:
        if not policy._actionable(issue):
            continue
        target = agentic.explicit_target(str(issue.get("body") or ""))
        if agentic.safe_lane(target):
            continue
        decision = decide_issue(issue, now=now)
        if decision.action in KERNEL_DISPATCH_ACTIONS:
            return issue
    return None


def _decompose_kernel_priority_issue(repository: str, token: str, issues: list[dict]) -> dict | None:
    """Route one Kernel-approved targetless issue before generic FIFO routing."""
    issue = _first_kernel_targetless_issue(issues)
    if issue is None:
        return None
    number = int(issue.get("number") or 0)
    result = policy._decompose_oldest_issue(repository, token, [issue])
    if not isinstance(result, dict):
        result = {"status": "routing_failed", "issue_number": number, "reason": "invalid_decomposer_result"}
    status = str(result.get("status") or "")
    if status in {"decomposed", "retargeted", "target_revoked", "routing_released"}:
        return result

    reason = str(result.get("reason") or "kernel_priority_targetless_issue_not_routed")
    marker = "<!-- genesis-kernel-routing-failure -->"
    try:
        comments = agentic.issue_comments(repository, token, number)
        if not any(marker in str(row.get("body") or "") for row in comments):
            agentic.request(
                repository,
                token,
                "POST",
                f"/issues/{number}/comments",
                {"body": (
                    f"{marker}\n"
                    "**Genesis Kernel routing failure**\n\n"
                    "Autonomy Kernel approved this Issue for dispatch/recovery, but target decomposition did not produce a safe target. "
                    f"Reason: `{reason}`. The Issue remains authoritative and must be retried after routing repair; it was not silently skipped."
                )},
            )
    except RuntimeError as exc:
        print(json.dumps({
            "status": "routing_failure_evidence_deferred",
            "issue_number": number,
            "reason": reason,
            "detail": str(exc)[:300],
        }, sort_keys=True))
    return {
        "status": "routing_failed",
        "issue_number": number,
        "reason": reason,
    }

def _parallel_routable_issues(
    repository: str,
    token: str,
    *,
    all_open: list[dict] | None = None,
    comments_cache: dict[int, list[dict]] | None = None,
) -> list[dict]:
    """Return safely routable issues ordered by deterministic operational value.

    A controller pass may call this selector several times while filling worker
    lanes. Reuse the same issue snapshot/comment cache to avoid multiplying
    GitHub API reads by the number of parallel lanes.
    """
    all_open = list(all_open) if all_open is not None else policy._all_open_issues_fifo(repository, token)
    comments_by_issue = comments_cache if comments_cache is not None else {}
    eligible: list[dict] = []
    cooled_down: list[int] = []
    evaluation_only: list[int] = []
    repeated_failures: list[int] = []
    kernel_actions: dict[int, str] = {}
    now = datetime.now(timezone.utc)
    for issue in all_open:
        # This selector replaces open_agentic_issues during parallel recovery.
        # Keep its exclusions before a measurement consumes a repair slot.
        if not policy._actionable(issue) or not agentic.actionable_issue(issue):
            continue
        number = int(issue.get("number") or 0)
        if agentic.issue_task_type(str(issue.get("body") or "")) == "model_evaluation":
            evaluation_only.append(number)
            continue
        kernel_decision = decide_issue(issue, now=now)
        kernel_actions[number] = kernel_decision.action
        if kernel_decision.action not in KERNEL_DISPATCH_ACTIONS:
            continue
        target = agentic.explicit_target(str(issue.get("body") or ""))
        if not agentic.safe_lane(target):
            continue
        if number not in comments_by_issue:
            comments_by_issue[number] = policy._all_issue_comments(repository, token, number)
        quarantine_marker = (
            f"{policy.INFRA_QUARANTINE_MARKER[:-4]}:"
            f"{agentic.recovery_engine_generation()} -->"
        )
        if any(
            quarantine_marker in str(row.get("body") or "")
            for row in comments_by_issue[number]
        ):
            continue
        if _recent_noop_cooldown(comments_by_issue[number], now=now):
            cooled_down.append(number)
            continue
        if _repeat_failure_pause(comments_by_issue[number], now=now):
            # The dispatcher writes a new epoch only after selection. Compare
            # the recorded material base now, before excluding this issue.
            history = [row for row in comments_by_issue[number] if is_automation_comment(row)]
            recorded = agentic._latest_stable_base(history)
            if recorded and recorded == agentic.recovery_material_state_token(issue, target, history):
                repeated_failures.append(number)
                continue
        eligible.append(issue)

    unlock_counts = _dependency_unlock_counts(all_open, comments_by_issue)
    scored = [
        (
            issue,
            _score_issue(
                issue,
                comments_by_issue.get(int(issue.get("number") or 0), []),
                unlock_count=unlock_counts.get(int(issue.get("number") or 0), 0),
                now=now,
            ),
        )
        for issue in eligible
    ]
    scored.sort(
        key=lambda row: (
            0 if (
                "genesis-capability-gap" in agentic.labels(row[0])
                or "<!-- genesis-capability-work:" in str(row[0].get("body") or "")
            ) else (1 if "genesis-solver-exhausted" in agentic.labels(row[0]) else 2),
            -int(row[1]["unlock_count"]),
            -float(row[1]["score"]),
            row[1]["created_at"],
            int(row[1]["number"]),
        )
    )
    ordered = [row[0] for row in scored]
    print(json.dumps({
        "selector": "bounded_parallel_capability_first_exhausted_second",
        "eligible": [int(row.get("number") or 0) for row in ordered],
        "ranked_candidates": [row[1] for row in scored[:10]],
        "max_parallel": MAX_PARALLEL,
        "strategies": list(agentic.STRATEGIES),
        "kernel_actions": {str(number): action for number, action in sorted(kernel_actions.items())},
        "noop_cooldown": sorted(cooled_down),
        "evaluation_only": sorted(evaluation_only),
        "repeat_failure_pause": sorted(repeated_failures),
    }, sort_keys=True))
    return ordered


def _is_recovery_issue(issue: dict) -> bool:
    # The kernel is the canonical state interpreter. A real GitHub issue always
    # carries updated_at; when it declares the issue stalled/blocked, Recovery
    # owns the next attempt even if legacy labels have not caught up yet.
    if issue.get("updated_at"):
        decision = decide_issue(issue, now=datetime.now(timezone.utc))
        # A recently failed issue cooling down is still recovery work; the
        # routable selector keeps it out until the cooldown ends.
        if decision.action in {"recover_with_new_strategy", "cooldown"}:
            return True
        if decision.action not in KERNEL_DISPATCH_ACTIONS:
            return False

    # Compatibility fallback for synthetic/unit-test records that omit GitHub
    # timestamps, plus capability/action-failure families that are intrinsically
    # recovery work.
    labels = agentic.labels(issue)
    title = str(issue.get("title") or "").strip().lower()
    body = str(issue.get("body") or "").lower()
    return bool(
        labels & RECOVERY_LABELS
        or title.startswith("genesis action failure:")
        or "action-failure-watcher" in body
        or "<!-- genesis-capability-work:" in body
    )


def _lane_routable_issues(
    repository: str,
    token: str,
    *,
    all_open: list[dict] | None = None,
    comments_cache: dict[int, list[dict]] | None = None,
    excluded_issue_numbers: set[int] | None = None,
) -> list[dict]:
    """Return work for the first free bounded lane without target collisions.

    Development work and recovery/capability work use separate configurable
    lane pools so broken automation cannot consume all development capacity.
    Every active target acts as a lock: another issue with that exact target is
    skipped until the owner leaves its active/validation state.
    """
    all_open = list(all_open) if all_open is not None else policy._all_open_issues_fifo(repository, token)
    excluded = {int(number) for number in (excluded_issue_numbers or set()) if int(number) > 0}
    active_labels = (set(agentic.ACTIVE_LABELS) - {"genesis-deepseek-handoff-pending"}) | {
        "genesis-claimed",
        "genesis-deepseek-working",
    }
    active = [issue for issue in all_open if agentic.labels(issue) & active_labels]

    active_recovery = sum(1 for issue in active if _is_recovery_issue(issue))
    active_development = sum(1 for issue in active if not _is_recovery_issue(issue))
    recovery_free = max(0, RECOVERY_SLOTS - active_recovery)
    development_free = max(0, DEVELOPMENT_SLOTS - active_development)

    locked_targets = {
        agentic.explicit_target(str(issue.get("body") or ""))
        for issue in active
        if agentic.explicit_target(str(issue.get("body") or ""))
    }

    ordered = _parallel_routable_issues(
        repository,
        token,
        all_open=all_open,
        comments_cache=comments_cache,
    )
    recovery_candidates: list[dict] = []
    development_candidates: list[dict] = []
    seen_targets = set(locked_targets)

    for issue in ordered:
        number = int(issue.get("number") or 0)
        if number in excluded:
            continue
        if agentic.labels(issue) & active_labels:
            continue
        body = str(issue.get("body") or "")
        target = agentic.explicit_target(body)
        if agentic_repair_probe.should_skip_retry(repository, number, target, body):
            print(json.dumps({
                "issue_number": number,
                "reason": "repository_probe_passes_on_base",
                "status": "skip_retry_for_review",
                "target": target,
            }, sort_keys=True))
            continue
        # Filter before limiting each lane to its free slots. Otherwise the
        # first unrouteable issue hides later candidates in a one-slot lane.
        creation_blocker = agentic.architecture_creation_blocker(issue, target)
        if creation_blocker is not None:
            print(json.dumps(creation_blocker, sort_keys=True))
            continue
        if target and target in seen_targets:
            continue
        if target:
            seen_targets.add(target)
        if _is_recovery_issue(issue):
            recovery_candidates.append(issue)
        else:
            development_candidates.append(issue)

    # Service a recovery lane first when it is free, then normal development.
    # reserve_and_dispatch() is called repeatedly; after each reservation the
    # freshly applied active label makes the next call select another lane.
    if recovery_free and development_free:
        return recovery_candidates[:recovery_free] + development_candidates[:development_free]
    if recovery_free:
        return recovery_candidates[:recovery_free]
    if development_free:
        return development_candidates[:development_free]
    return []


def _sequential_routable_issues(repository: str, token: str) -> list[dict]:
    """Compatibility alias for older callers; scheduling is no longer global-serial."""
    return _lane_routable_issues(repository, token)


LIVE_RUN_STATUSES = ("queued", "in_progress", "waiting", "pending", "requested")
WAITING_RUN_STATUSES = ("queued", "waiting", "pending", "requested")


def _pending_solver_run_exists(
    repository: str, token: str, diagnostic: dict[str, object] | None = None
) -> bool:
    """Return whether a solver run is already waiting for the single lane.

    GitHub keeps only one pending run per concurrency group; dispatching
    another would cancel the waiting one before it starts and leave its Issue
    reserved until the orphan reclaim runs.
    """
    return _live_agentic_worker_exists(
        repository, token, statuses=WAITING_RUN_STATUSES, diagnostic=diagnostic
    )


def _live_agentic_worker_exists(
    repository: str,
    token: str,
    *,
    statuses: tuple[str, ...] = LIVE_RUN_STATUSES,
    issue_number: int | None = None,
    diagnostic: dict[str, object] | None = None,
) -> bool:
    """Find live solver runs, optionally restricted to a specific Issue.

    The Agentic Strategy Worker has an explicit `Issue #N — strategy` run-name.
    A run for a DIFFERENT issue cannot justify preserving an orphaned label.
    Legacy/DeepSeek/bounded worker runs with no authoritative issue number are
    conservatively treated as possibly matching: never reclaim on ambiguity.
    GitHub Actions lookup errors also fail closed. Diagnostics deliberately
    use fixed reason codes, never raw response bodies or exception text.
    """
    def blocked(reason: str, status: str, run_id: object = None) -> bool:
        if diagnostic is not None:
            diagnostic.update(reason=reason, query_status=status)
            if type(run_id) is int and run_id > 0:
                diagnostic["run_id"] = run_id
        return True

    def read_runs(query: str) -> tuple[list, str | None]:
        # A live queue can change while GitHub is assembling its response.
        # Retry a short/inconsistent listing once, but never interpret a partial
        # listing as an empty queue. Paginate complete pages with stable counts
        # and unique run IDs; cap reads at GitHub's 1,000-result search limit.
        for attempt in range(2):
            try:
                payload = agentic.request(repository, token, "GET", query)
            except Exception:
                return [], "github_lookup_failed"
            if not isinstance(payload, dict):
                return [], "github_response_invalid"
            runs = payload.get("workflow_runs")
            if not isinstance(runs, list):
                return [], "github_response_invalid"
            total_count = payload.get("total_count")
            if type(total_count) is not int or total_count < len(runs):
                return [], "github_response_invalid"
            if total_count == len(runs) or len(runs) == 100:
                break
        if total_count > len(runs):
            if len(runs) != 100 or total_count > 1000:
                return runs, "github_results_truncated"
            runs = list(runs)
            for page in range(2, (total_count + 99) // 100 + 1):
                try:
                    payload = agentic.request(repository, token, "GET", f"{query}&page={page}")
                except Exception:
                    return [], "github_lookup_failed"
                if not isinstance(payload, dict):
                    return [], "github_response_invalid"
                batch = payload.get("workflow_runs")
                if (
                    type(payload.get("total_count")) is not int
                    or payload["total_count"] != total_count
                    or not isinstance(batch, list)
                    or len(batch) != min(100, total_count - len(runs))
                ):
                    return runs, "github_results_truncated"
                runs.extend(batch)
            ids = [run.get("id") if isinstance(run, dict) else None for run in runs]
            if any(type(run_id) is not int or run_id <= 0 for run_id in ids) or len(set(ids)) != total_count:
                return runs, "github_results_truncated"
        return runs, None

    solver_workflows = (
        ("genesis-agentic-strategy-worker.yml", "Genesis Agentic Strategy Worker"),
        ("genesis-deepseek-agentic-solver.yml", "Genesis DeepSeek Agentic Solver"),
        ("genesis-bounded-repair-worker.yml", "Genesis Bounded Repair Worker"),
    )
    for status in statuses:
        runs, reason = read_runs(f"/actions/runs?status={status}&per_page=100")
        if reason == "github_results_truncated":
            # Repository-wide search may be truncated by unrelated workflows.
            # Obtain complete listings of every known solver before clearing.
            # Keep partial positive evidence; never clear on a scoped error.
            runs = list(runs)
            for filename, workflow_name in solver_workflows:
                scoped, scoped_reason = read_runs(
                    f"/actions/workflows/{filename}/runs?status={status}&per_page=100"
                )
                if scoped_reason:
                    return blocked(scoped_reason, status)
                for row in scoped:
                    if not isinstance(row, dict):
                        return blocked("github_response_invalid", status)
                    path = row.get("path")
                    name = row.get("name")
                    if (
                        (isinstance(path, str) and path.split("@", 1)[0] != f".github/workflows/{filename}")
                        or (not isinstance(path, str) and (path is not None or name != workflow_name))
                    ):
                        return blocked("github_response_invalid", status)
                runs.extend(scoped)
        elif reason:
            return blocked(reason, status)
        for run in runs:
            if not isinstance(run, dict):
                return blocked("github_response_invalid", status)
            event = run.get("event")
            if not isinstance(event, str) or not re.fullmatch(r"[a-z_][a-z0-9_]*", event):
                return blocked("github_response_invalid", status)
            if event != "workflow_dispatch":
                continue
            raw_path, name = run.get("path"), run.get("name")
            workflow_path = raw_path.split("@", 1)[0] if isinstance(raw_path, str) else ""
            workflow_name = name.strip() if isinstance(name, str) else ""
            is_solver_name = workflow_name in {
                "Genesis Agentic Strategy Worker",
                "Genesis DeepSeek Agentic Solver",
                "Genesis Bounded Repair Worker",
            }
            # A custom display name alone cannot establish that a run is unrelated.
            if not is_solver_name and not re.fullmatch(
                r"[.]github/workflows/[^/]+[.]ya?ml", workflow_path
            ):
                return blocked("github_response_invalid", status)
            if not is_solver_name and workflow_path not in {
                ".github/workflows/genesis-agentic-strategy-worker.yml",
                ".github/workflows/genesis-deepseek-agentic-solver.yml",
                ".github/workflows/genesis-bounded-repair-worker.yml",
            }:
                continue
            if issue_number is None:
                return blocked("solver_waiting", status, run.get("id"))
            # GitHub exposes custom run-name as display_title; 'name' is the
            # workflow's static name on some API versions.
            title = str(run.get("display_title") or run.get("name") or "")
            match = re.match(r"^Issue #([1-9][0-9]*)\b", title)
            if match:
                if int(match.group(1)) == issue_number:
                    return True
                continue
            # Legacy run has no usable issue identity: preserve the reservation.
            return True
    return False

def _reclaim_stale_sequential_reservation(repository: str, token: str) -> list[int]:
    """Release a focus reservation only when no solver worker exists at all."""
    if _live_agentic_worker_exists(repository, token):
        return []
    reclaimed: list[int] = []
    for issue in policy._all_open_issues_fifo(repository, token):
        labels = agentic.labels(issue)
        if SEQUENTIAL_FOCUS_LABEL not in labels:
            continue
        if not (labels & set(agentic.ACTIVE_LABELS)):
            continue
        number = int(issue.get("number") or 0)
        if number <= 0:
            continue
        for stale in (
            "genesis-repair-in-progress",
            "genesis-validating",
            "genesis-working",
            "genesis-verifying",
            "genesis-deepseek-handoff-pending",
            "genesis-claimed",
            "genesis-deepseek-working",
        ):
            agentic.remove_label(repository, token, number, stale)
        reclaimed.append(number)
    return reclaimed



def _reclaim_orphaned_reservations(
    repository: str, token: str, issues: list[dict], *, stale_minutes: int = 90
) -> list[int]:
    """Release aged worker labels only when GitHub confirms no live solver.

    An unavailable Actions API fails closed via _live_agentic_worker_exists.
    No unverified issue is closed and no capability/deferred hold is removed.
    """
    active_labels = (set(agentic.ACTIVE_LABELS) - {"genesis-deepseek-handoff-pending"}) | {
        "genesis-claimed", "genesis-deepseek-working",
    }
    now = datetime.now(timezone.utc)
    stale = []
    for issue in issues:
        labels = agentic.labels(issue)
        if not labels & active_labels:
            continue
        try:
            updated = datetime.fromisoformat(str(issue.get("updated_at") or "").replace("Z", "+00:00"))
        except ValueError:
            continue
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        if (now - updated).total_seconds() < stale_minutes * 60:
            continue
        number = int(issue.get("number") or 0)
        if number > 0:
            stale.append((number, labels & active_labels))
    if not stale:
        return []
    reclaimed = []
    for number, labels in stale:
        # Another issue's worker may legitimately be running. It must not keep
        # THIS expired reservation alive forever. Unknown worker identities,
        # incomplete run lists, and API errors still fail closed.
        if _live_agentic_worker_exists(repository, token, issue_number=number):
            continue
        for label in sorted(labels):
            agentic.remove_label(repository, token, number, label)
        reclaimed.append(number)
    return reclaimed


def _active_issue_numbers_from_issues(issues: list[dict]) -> list[int]:
    active: list[int] = []
    active_labels = (set(agentic.ACTIVE_LABELS) - {"genesis-deepseek-handoff-pending"}) | {
        "genesis-claimed",
        "genesis-deepseek-working",
    }
    for issue in issues:
        if agentic.labels(issue) & active_labels:
            number = int(issue.get("number") or 0)
            if number > 0:
                active.append(number)
    return active


def _active_issue_numbers(repository: str, token: str) -> list[int]:
    active: list[int] = []
    # A handoff-pending label is only a dispatch reservation, not proof that a
    # worker is actually running. Counting it as active can permanently consume
    # the single sequential slot after a failed/stale provider handoff and stop
    # Recovery from reclaiming the focused issue.
    active_labels = (set(agentic.ACTIVE_LABELS) - {"genesis-deepseek-handoff-pending"}) | {
        "genesis-claimed",
        "genesis-deepseek-working",
    }
    for issue in policy._all_open_issues_fifo(repository, token):
        if agentic.labels(issue) & active_labels:
            number = int(issue.get("number") or 0)
            if number > 0:
                active.append(number)
    return active


def main() -> int:
    repository = os.environ.get("GITHUB_REPOSITORY", "").strip()
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not repository or not token:
        raise RuntimeError("GITHUB_REPOSITORY and GITHUB_TOKEN are required")

    skipped_this_pass: set[int] = set()
    comments_cache: dict[int, list[dict]] = {}

    def cached_comments(repo: str, gh_token: str, issue_number: int) -> list[dict]:
        number = int(issue_number)
        if number not in comments_cache:
            comments_cache[number] = policy._all_issue_comments(repo, gh_token, number)
        return comments_cache[number]

    agentic.issue_comments = cached_comments
    agentic.next_strategy = policy._least_recently_used_strategy

    try:
        all_open = policy._all_open_issues_fifo(repository, token)
    except RuntimeError as exc:
        message = str(exc)
        if "rate limit exceeded" in message.lower() or "http 403" in message.lower():
            print(json.dumps({
                "status": "deferred_rate_limit",
                "reason": "github_api_quota_unavailable",
                "detail": message[:500],
            }, sort_keys=True))
            return 0
        raise
    reclaimed_orphans = _reclaim_orphaned_reservations(repository, token, all_open)
    if reclaimed_orphans:
        all_open = policy._all_open_issues_fifo(repository, token)
    restored = policy._restore_agentic_visibility(repository, token, all_open)
    terminalized = policy._terminalize_non_actionable_issues(repository, token, all_open)
    if terminalized:
        all_open = policy._all_open_issues_fifo(repository, token)
    released = agentic.release_ready_capability_dependencies(repository, token)

    # Routing/decomposition is bounded per controller pass. One step per
    # configured worker slot is enough to prepare candidates without turning
    # every wake-up into an unbounded repository-wide maintenance scan.
    decomposition_steps: list[dict] = []
    seen_decomposition_actions: set[tuple[str, int, str]] = set()
    for _ in range(MAX_PARALLEL):
        step = _decompose_kernel_priority_issue(repository, token, all_open)
        if step is None:
            decomposition_order = _kernel_decomposition_order(all_open)
            step = policy._decompose_oldest_issue(repository, token, decomposition_order)
        key = (
            str(step.get("status") or ""),
            int(step.get("issue_number") or 0),
            str(step.get("target") or step.get("previous_target") or ""),
        )
        if key in seen_decomposition_actions:
            break
        seen_decomposition_actions.add(key)
        decomposition_steps.append(step)
        if step.get("status") not in {"decomposed", "retargeted", "target_revoked", "routing_released"}:
            break
        all_open = policy._all_open_issues_fifo(repository, token)
    decomposition = decomposition_steps[-1] if decomposition_steps else {"status": "idle"}

    # Freeze one bounded routing snapshot for this controller pass. Newly
    # dispatched issues are excluded locally through skipped_this_pass; a later
    # heartbeat gets a fresh repository snapshot.
    routing_snapshot = list(all_open)

    def routable_without_noops(repo: str, gh_token: str) -> list[dict]:
        # Exclude bounded no-op candidates *before* lane capacity is applied.
        # With one production slot, filtering after the lane selector allowed an
        # older no-op issue to consume the sole candidate position and made the
        # controller incorrectly report an empty queue.
        return _lane_routable_issues(
            repo,
            gh_token,
            all_open=routing_snapshot,
            comments_cache=comments_cache,
            excluded_issue_numbers=skipped_this_pass,
        )

    agentic.open_agentic_issues = routable_without_noops

    active_before = _active_issue_numbers_from_issues(routing_snapshot)
    free_slots = max(0, MAX_PARALLEL - len(active_before))
    pending_solver_check: dict[str, object] = {
        "reason": "no_waiting_solver" if free_slots else "no_free_slot",
    }
    pending_solver_run = bool(free_slots) and _pending_solver_run_exists(
        repository, token, pending_solver_check
    )
    if pending_solver_run:
        free_slots = 0
    dispatched: list[dict] = []

    noops: list[dict] = []
    attempts = 0
    max_attempts = max(
        MAX_PARALLEL,
        len(
            _parallel_routable_issues(
                repository,
                token,
                all_open=routing_snapshot,
                comments_cache=comments_cache,
            )
        ),
    )

    while len(dispatched) < free_slots and attempts < max_attempts:
        attempts += 1
        result = agentic.reserve_and_dispatch(repository, token)
        if not isinstance(result, dict):
            break
        if result.get("status") == "dispatched":
            dispatched.append(result)
            issue_number = int(result.get("issue_number") or 0)
            if issue_number > 0:
                skipped_this_pass.add(issue_number)
            continue

        issue_number = int(result.get("issue_number") or 0)
        noops.append({
            "issue_number": issue_number or None,
            "status": result.get("status"),
            "reason": result.get("reason"),
        })
        if issue_number > 0:
            _record_noop_cooldown(
                repository,
                token,
                issue_number,
                status=str(result.get("status") or ""),
                reason=str(result.get("reason") or ""),
                comments_cache=comments_cache,
            )

        # A candidate can legitimately produce a bounded no-op (for example a
        # capability dependency is already ready). That must not starve other
        # independent lanes. Exclude only that candidate for this controller
        # pass, then continue scanning the ranked backlog.
        if issue_number > 0 and issue_number not in skipped_this_pass:
            skipped_this_pass.add(issue_number)
            continue

        # An idle/no-candidate result has nothing concrete to skip, so the
        # current admission pass is exhausted.
        break

    result = {
        "status": "parallel_dispatch_complete",
        "max_parallel": MAX_PARALLEL,
        "development_slots": DEVELOPMENT_SLOTS,
        "recovery_slots": RECOVERY_SLOTS,
        "active_before": active_before,
        "dispatched": [row.get("issue_number") for row in dispatched],
        "skipped_noop_candidates": sorted(skipped_this_pass),
        "noop_results": noops,
        "dispatch_attempts": attempts,
        "pending_solver_run_blocked_dispatch": pending_solver_run,
        "pending_solver_check": pending_solver_check,
        "active_after": sorted(set(active_before + [int(row.get("issue_number") or 0) for row in dispatched if int(row.get("issue_number") or 0) > 0])),
        "legacy_dependencies_released": released,
        "capability_escalation": "enabled",
        "agentic_visibility_restored": restored,
        "orphaned_reservations_reclaimed": reclaimed_orphans,
        "terminalized_non_actionable": terminalized,
        "decomposition": decomposition,
        "decomposition_steps": decomposition_steps,
        "strategies": list(agentic.STRATEGIES),
    }
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
