import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts import build_live_status, render_static_dashboard


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        ("Genesis Hourly Update", [None, None, None, None]),
        (
            "Genesis Hourly Update\nDevelopment attribution: autonomous=0 | "
            "assisted=0 | owner=0 | proven_cycles=0",
            [0, 0, 0, 0],
        ),
    ],
)
def test_autonomy_snapshot_distinguishes_absent_evidence_from_zero(tmp_path, monkeypatch, report, expected):
    output = tmp_path / "status.json"
    monkeypatch.setattr(build_live_status, "OUT", output)
    monkeypatch.setattr(
        build_live_status,
        "safe_api",
        lambda path, default: [{"body": report}] if "/issues/4/comments" in path else default,
    )
    monkeypatch.setattr(
        build_live_status,
        "gene_snapshot",
        lambda *_: {
            "health": {},
            "kpis": {"pending_issues": 0, "solved_issues": 0, "self_development_index": 0},
            "recent_activity": [],
        },
    )
    build_live_status.main()
    evidence = json.loads(output.read_text(encoding="utf-8"))["verified_autonomy"]
    assert evidence == dict(zip(
        ("autonomous_promotions", "assisted_promotions", "owner_promotions", "proven_cycles"),
        expected,
    ))


@pytest.mark.parametrize("count,display", [(None, "—"), (0, "0")])
def test_autonomy_static_first_paint_shows_unknown_without_conflating_zero(count, display):
    values = render_static_dashboard.values({"verified_autonomy": {
        "autonomous_promotions": count, "assisted_promotions": count, "owner_promotions": count,
    }})
    assert values["heroAuto"] == values["autonomy"] == display
    assert values["autonomyCap"] == f"Assisted {display} · Owner {display}"


def test_autonomy_dashboard_refresh_distinguishes_null_and_zero():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required to run the dashboard renderer")
    page = Path(__file__).resolve().parents[1] / "docs/status/index.html"
    script = next(
        code for code in re.findall(r"<script>(.*?)</script>", page.read_text(encoding="utf-8"), re.S)
        if "function render()" in code
    )
    program = r"""
    const assert = require('node:assert/strict');
    const vm = require('node:vm');
    const fs = require('node:fs');
    const elements = new Map();
    const document = {querySelector(selector) {
      if (!elements.has(selector)) elements.set(selector, {value: '0', style: {}});
      return elements.get(selector);
    }};
    const context = vm.createContext({document, fetch: () => new Promise(() => {}),
      setInterval() {}});
    vm.runInContext(fs.readFileSync(0, 'utf8'), context);
    for (const [count, label] of [[null, '—'], [0, '0']]) {
      const evidence = JSON.stringify({autonomous_promotions: count,
        assisted_promotions: count, owner_promotions: count});
      vm.runInContext('DATA={verified_autonomy:' + evidence + '}; render();', context);
      assert.equal(String(elements.get('#heroAuto').textContent), label);
      assert.equal(String(elements.get('#autonomy').textContent), label);
      assert.equal(elements.get('#autonomyCap').textContent, 'Assisted ' + label + ' · Owner ' + label);
    }
    """
    run = subprocess.run([node, "-e", program], input=script, text=True, capture_output=True)
    assert run.returncode == 0, run.stderr
