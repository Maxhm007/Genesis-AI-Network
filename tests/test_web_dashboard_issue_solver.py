"""Exercise the dashboard's inline Issue Solver with mocked GitHub pages."""

from pathlib import Path
import shutil
import subprocess

import pytest


DASHBOARD = Path(__file__).resolve().parents[1] / "web" / "dashboard.html"

NODE_TEST = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const html = fs.readFileSync(process.argv[1], 'utf8');
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)]
  .map(match => match[1]).find(script => script.includes('async function loadIssueSolver()'));
assert.ok(script);
const startup = script.indexOf('load();loadIssueSolver();');
assert.notEqual(startup, -1);
const elements = new Map();
const pages = [];
const elementsWithCounts = ['#issues', '#solverOpen', '#solverActive', '#solverRouting', '#solverOther'];
const scenario = process.argv[2];
const context = vm.createContext({
  document: {querySelector(id) {
    if (!elements.has(id)) elements.set(id, {classList: new Set()});
    const element = elements.get(id);
    element.classList.remove = element.classList.delete;
    element.classList.toggle = function(name, on) { on ? this.add(name) : this.delete(name); };
    return element;
  }},
  async fetch(url) {
    const page = Number(new URL(url).searchParams.get('page'));
    pages.push(page);
    if (scenario === 'failure' && page === 4) return {ok: false, status: 403};
    const issues = Array.from({length: page === 4 && scenario !== 'bounded' ? 1 : 100}, (_, offset) => ({
      number: (page - 1) * 100 + offset + 1,
      title: 'Issue ' + ((page - 1) * 100 + offset + 1),
      html_url: 'https://github.com/example/example/issues/' + ((page - 1) * 100 + offset + 1),
      labels: page === 4 && offset === 0 ? [{name: 'genesis-repair-in-progress'}] : [],
      ...(page === 1 && offset === 0 ? {pull_request: {}} : {}),
    }));
    return {ok: true, async json() { return issues; }};
  },
});

(async () => {
  vm.runInContext(script.slice(0, startup), context);
  await vm.runInContext('loadIssueSolver()', context);
  const values = elementsWithCounts.map(key => elements.get(key).textContent);
  const current = elements.get('#currentRepair').innerHTML;
  if (scenario === 'complete') {
    assert.deepEqual(pages, [1, 2, 3, 4]);
    assert.deepEqual(values, [300, 300, 1, 0, 299]);
    assert.match(current, /#301/);
    assert.ok(elements.get('#repairStage').classList.has('live'));
  } else {
    assert.deepEqual(pages, Array.from({length: scenario === 'bounded' ? 10 : 4}, (_, index) => index + 1));
    assert.deepEqual(values, ['—', '—', '—', '—', '—']);
    assert.match(current, scenario === 'bounded' ? /too many open issues/i : /unavailable/i);
    assert.ok(!elements.get('#repairStage').classList.has('live'));
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
"""


@pytest.mark.parametrize("scenario", ["complete", "bounded", "failure"])
def test_issue_solver_does_not_publish_partial_counts(scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for the inline dashboard test")
    subprocess.run([node, "-e", NODE_TEST, str(DASHBOARD), scenario], check=True, timeout=15)
