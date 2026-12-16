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
    if (
        repository.casefold() != "maxhm007/genesis-ai-network"
        or number != 426
        or target != "genesis/provider_lifecycle.py"
        or sha256(body.strip().encode()).hexdigest() != ISSUE_426_BODY
    ):
        return False
    return probe(number) == "passes"


def main() -> int:
    number = int(sys.argv[1])
    result = probe(number)
    print(result)
    return 0 if result in {"passes", "reproduces"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
