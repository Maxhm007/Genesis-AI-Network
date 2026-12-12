import json

import pytest

from scripts import build_live_status as status


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (None, (None, None, None, None)),
        ({"message": "unavailable"}, (None, None, None, None)),
        ([{"state": "other"}], (None, None, None, None)),
        ([{"state": "closed"}] * 100, (None, None, None, None)),
        ([], (0, 0, 0, None)),
        ([{"state": "closed"}], (0, 1, 1, 100)),
        (
            [{"state": "open"}, {"state": "closed"}, {"state": "closed", "pull_request": {}}],
            (1, 1, 2, 50),
        ),
    ],
)
def test_issue_kpis_require_complete_evidence(monkeypatch, response, expected):
    monkeypatch.setattr(
        status,
        "safe_api",
        lambda path, default: (default if response is None else response)
        if "/issues?state=all" in path else default,
    )
    kpis = status.gene_snapshot("0", "Genesis-AI-Network")["kpis"]
    keys = "pending_issues", "solved_issues", "total_issues", "issue_closure_rate"
    assert tuple(kpis[key] for key in keys) == expected


@pytest.mark.parametrize(("second", "totals"), [(None, (None, None)), ([], (1, 0))])
def test_published_issue_totals_never_treat_missing_nodes_as_zero(tmp_path, monkeypatch, second, totals):
    output = tmp_path / "status.json"
    monkeypatch.setattr(status, "OUT", output)
    monkeypatch.setattr(status, "REPOS", {"0": "Genesis-AI-Network", "2": "example"})
    monkeypatch.setattr(
        status,
        "safe_api",
        lambda path, default: [{"state": "open"}]
        if "Genesis-AI-Network/issues?state=all" in path
        else (default if second is None else second)
        if "example/issues?state=all" in path
        else default,
    )
    status.main()
    network = json.loads(output.read_text(encoding="utf-8"))["network"]
    assert (network["pending_issues"], network["solved_issues"]) == totals
