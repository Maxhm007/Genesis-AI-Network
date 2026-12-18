"""Bounded, repository-owned probes. Never execute instructions from issues."""
from __future__ import annotations

from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

ISSUE_511_BODY = "e6a8e27f855111bb60de38b6a23a3e5e95d1618a93e718d3fb7a02bbc92a8f83"
ISSUE_426_BODY = "d865a7b56096cba83313a3d020e415a661a10c44f1ad571ff6746dae85f916f8"


def _provider_requires_evidence(path: Path) -> bool:
    from genesis.provider_lifecycle import ProviderCandidate, ProviderTrustRegistry

    registry = ProviderTrustRegistry(path / "providers.json")
    registry.register(ProviderCandidate(
        provider_id="probe", provider_type="local-open-weight", model_id="probe/local",
        state="QUARANTINED", source="https://example.invalid", license="apache-2.0",
    ))
    try:
        registry.transition("probe", "TESTED")
    except ValueError as exc:
        if str(exc) != "evidence is required for trust advancement":
            raise
        if registry.get("probe").state != "QUARANTINED":
            return False
        return registry.transition("probe", "TESTED", {"benchmark": "pass"}).state == "TESTED"
    return False


def _large_capability_replay_is_bounded(root: Path) -> bool:
    """Verify #511's original byte-budget defect using only local fixtures."""
    from genesis.coding import CodingModule
    # The recovery workflow runs the controller as a file, not as a module.
    # In that mode Python exposes sibling scripts but not the scripts package.
    if __package__:
        from .github_issue_autorepair import propose_issue_repair
    else:
        from github_issue_autorepair import propose_issue_repair

    target = "genesis/learned_capabilities.py"
    marker = "# GENESIS_LEARNED_CAPABILITY_INSERTION_POINT"
    issue = {
        "number": 393,
        "title": "[Genesis Task] new capability — learned_de5bc409af893198",
        "user": {"login": "github-actions[bot]"},
        "body": (
            "<!-- genesis-task-id:task-34eddb68a1da0a52 -->\n"
            "- **Task type:** `new_capability`\n"
            "- **Source:** `genesis.evolution_learning`\n"
            "- **Target:** `genesis/learned_capabilities.py`\n\n"
            "### Objective\n"
            "Use the learned idea: Implement this verified transferable lesson: "
            "use webp input through a compatible media path. Acceptance: preserve safeguards. "
            "External learning evidence: upstream release documents webp support. "
            "Incubator evidence: # GENESIS_LEARNED_CAPABILITY_INSERTION_POINT\n\n"
            "### Acceptance\nVerify the result independently.\n"
        ),
    }

    class NeverCallModel:
        name = "offline-replay-probe"

        def available(self):
            return True

        def reason(self, _prompt):
            raise RuntimeError("expected existing deterministic repair route")

    if CodingModule.MAX_TOTAL_BYTES != 80_000:
        raise ValueError("unexpected full-file budget")
    source = root / target
    source.parent.mkdir()
    existing = (
        "def register_capability(name, description, evidence, handler):\n"
        "    return (name, description, evidence, handler)\n\n"
        + "# " + "x" * 80_000 + "\n"
        + marker + "\n"
    )
    source.write_text(existing, encoding="utf-8")
    try:
        result = propose_issue_repair(issue, [target], root, provider=NeverCallModel())
    except ValueError as exc:
        if str(exc) == "coding proposal exceeds byte limit":
            return False
        raise

    if result.provider != "genesis-deterministic-capability-builder" or set(result.files) != {target}:
        raise ValueError("unexpected deterministic replay scope")
    rendered = result.files[target]
    prefix, tail = existing.split(marker, 1)
    if (
        not rendered.startswith(prefix)
        or not rendered.endswith(marker + tail)
        or rendered.count(marker) != 1
        or "learned_de5bc409af893198" not in rendered[len(prefix):]
        or source.read_text(encoding="utf-8") != existing
    ):
        raise ValueError("unexpected deterministic insertion")
    try:
        CodingModule(root).validate_proposal({"files": {target: rendered}}, "offline-probe")
    except ValueError as exc:
        if str(exc) == "coding proposal exceeds byte limit":
            return True
        raise
    raise ValueError("oversized model proposal was not rejected")


def _candidate_evidence_handles_missing_row(path: Path) -> bool:
    from scripts import task_lifecycle_reconcile as reconcile

    (path / "autonomous_engineering.json").write_text(json.dumps({"attempted_tasks": [
        {"task": {"task_id": "incomplete"}},
        {"task": {"task_id": "complete"}, "candidate": {"commit_sha": "sample"}},
    ]}), encoding="utf-8")
    out = StringIO()
    with patch.object(reconcile, "RUNTIME", path), redirect_stdout(out):
        try:
            result = reconcile._candidate_evidence()
        except AttributeError as exc:
            if str(exc) == "'NoneType' object has no attribute 'get'":
                return False
            raise
    if result == {"complete": "sample"} and not out.getvalue():
        return True
    raise ValueError("unexpected candidate-evidence behavior")


def _missing_probe_is_unmeasured(path: Path) -> bool:
    from genesis.capabilities import CapabilityEvaluator
    from genesis.providers import ProviderRegistry

    def health(name, test_probe):
        evaluator = CapabilityEvaluator(
            path / name, ProviderRegistry(include_bootstrap=True), test_probe=test_probe,
        )
        return next(row for row in evaluator.report()["results"] if row["capability"] == "software_health")

    missing = health("missing", None)
    positive = health("positive", lambda: True)
    negative = health("negative", lambda: False)
    if (positive["status"], positive["score"], negative["status"], negative["score"]) != ("ready", 15, "failing", 0):
        raise ValueError("explicit probe behavior changed")
    if (missing["status"], missing["score"], missing["evidence"]) == ("ready", 15, "test probe passed"):
        return False
    if (missing["status"], missing["score"]) == ("unmeasured", 0) and "no" in missing["evidence"].casefold() and "probe" in missing["evidence"].casefold():
        return True
    raise ValueError("unexpected missing-probe behavior")


def probe(number: int) -> str:
    check = {
        426: _provider_requires_evidence,
        469: _candidate_evidence_handles_missing_row,
        511: _large_capability_replay_is_bounded,
        1303: _missing_probe_is_unmeasured,
    }.get(number)
    if check is None:
        return "unmapped"
    try:
        with TemporaryDirectory(prefix="genesis-repair-probe-") as directory:
            return "passes" if check(Path(directory)) else "reproduces"
    except Exception:
        # Import errors, broken setup, or unexpected exceptions are not proof.
        return "inconclusive"


def should_skip_retry(repository: str, number: int, target: str, body: str) -> bool:
    expected = {
        426: ("genesis/provider_lifecycle.py", ISSUE_426_BODY),
        511: ("genesis/learned_capabilities.py", ISSUE_511_BODY),
    }.get(number)
    if repository.casefold() != "maxhm007/genesis-ai-network" or expected is None:
        return False
    if (target, sha256(body.strip().encode()).hexdigest()) != expected:
        return False
    return probe(number) == "passes"


def main() -> int:
    number = int(sys.argv[1])
    result = probe(number)
    print(result)
    return 0 if result in {"passes", "reproduces"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
