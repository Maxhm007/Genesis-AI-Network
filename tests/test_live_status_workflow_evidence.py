import pytest

from scripts.build_live_status import node_health_from_runs, run_success_rate


def run(name, conclusion, status="completed"):
    return {"name": name, "status": status, "conclusion": conclusion}


@pytest.mark.parametrize("non_outcome", ["skipped", "neutral", None])
def test_non_outcomes_do_not_dilute_last_twenty_finished_runs(non_outcome):
    name = "Genesis Self Healing"
    runs = [run(name, non_outcome)] * 20 + [run(name, "success"), run(name, "failure")]
    assert run_success_rate(runs, "Self Healing") == (50, 1, 2)


@pytest.mark.parametrize(
    ("runs", "state", "conclusion"),
    [
        ([run("Genesis Self Healing", "skipped"), run("Gene Pulse", "success")], "healthy", "success"),
        ([run("Genesis Self Healing", "neutral"), run("Gene Pulse", "failure")], "failed", "failure"),
        ([run("Genesis Self Healing", "skipped")], "unknown", None),
        ([run("Genesis Self Healing", None, "in_progress")], "working", None),
        ([run("Genesis Self Healing", "timed_out"), run("Gene Pulse", "success")], "failed", "timed_out"),
    ],
)
def test_node_health_reports_workflow_outcomes_not_skips(runs, state, conclusion):
    health = node_health_from_runs("0", "Genesis-AI-Network", runs)
    assert (health["state"], health.get("conclusion")) == (state, conclusion)
