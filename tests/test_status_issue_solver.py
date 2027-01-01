"""Exercise the Pages Issue Solver entry point without live API calls."""

from pathlib import Path
import shutil
import subprocess

import pytest


PAGES = Path(__file__).resolve().parents[1] / "docs" / "status"

NODE_TEST = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const scenario = process.argv[2];
const ids = ['issue-solver', 'solver-open', 'solver-active', 'solver-routing',
             'solver-specialist', 'solver-result', 'solver-refresh'];
const els = Object.fromEntries(ids.map(id => [id, {
  addEventListener(type, callback) { this[type] = callback; },
  replaceChildren(...children) { this.children = children; },
}]));
const pages = [];
let now = 1000;
const window = {
  location: {hash: '#view-overview'},
  addEventListener(type, callback) { this[type] = callback; },
};
const context = vm.createContext({
  window, AbortSignal, Date: {now: () => now},
  document: {getElementById: id => els[id], createElement: tagName => ({tagName})},
  async fetch(url, options) {
    const endpoint = new URL(url);
    assert.equal(endpoint.origin, 'https://api.github.com');
    assert.equal(endpoint.pathname, '/repos/Maxhm007/Genesis-AI-Network/issues');
    assert.equal(endpoint.searchParams.get('state'), 'open');
    assert.ok(options.signal instanceof AbortSignal);
    const page = Number(endpoint.searchParams.get('page'));
    pages.push(page);
    if (page === 2 && scenario === 'rate-limit') return {ok: false, status: 403};
    const rows = Array.from({length: page === 1 || scenario === 'cap' ? 100 : 1}, (_, offset) => ({
      number: (page - 1) * 100 + offset + 1,
      title: page === 2 ? '<img src=x> Bounded repair' : 'Other issue',
      html_url: 'javascript:unused',
      labels: page === 2 ? [{name: 'genesis-repair-in-progress'}] : [],
    }));
    if (page === 1) {
      rows[0].pull_request = {};
      rows[0].labels.push('genesis-repair-in-progress');
      if (scenario === 'multiple') rows[3].labels.push('genesis-repair-in-progress');
      rows[1].labels.push('genesis-needs-routing');
      rows[2].labels.push({name: 'genesis-deepseek-handoff-pending'});
    }
    if (page === 2 && scenario === 'duplicate') rows[0].number = 100;
    if (page === 2 && (scenario === 'idle' || (scenario === 'revisit' && pages.length > 2))) rows[0].labels = [];
    if (page === 2 && scenario === 'missing-name') rows[0].labels = [{}];
    if (page === 2 && scenario === 'null-label') rows[0].labels = [null];
    if (page === 2 && scenario === 'blank-label') rows[0].labels.push('  ');
    return {ok: true, async json() {return rows;}};
  },
});

(async () => {
  vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), context);
  assert.deepEqual(pages, [], 'do not pull the queue on unrelated dashboard tabs');
  if (scenario === 'revisit') {
    const visit = async hash => {
      window.location.hash = hash;
      window.hashchange();
      await new Promise(resolve => setImmediate(resolve));
    };
    await visit('#view-issues');
    assert.equal(els['solver-active'].textContent, '1');
    await visit('#view-overview');
    now += 30000;
    await visit('#view-issues');
    assert.deepEqual(pages, [1, 2], 'do not poll on quick tab switches');
    await visit('#view-overview');
    now += 30000;
    assert.deepEqual(pages, [1, 2]);
    await visit('#view-issues');
    assert.equal(els['solver-active'].textContent, '0', 'stale active repair on return');
    assert.match(els['solver-result'].textContent, /No bounded repair/);
    assert.deepEqual(pages, [1, 2, 1, 2]);
    return;
  }
  await els['solver-refresh'].click();
  assert.equal(els['solver-refresh'].disabled, false);
  assert.deepEqual(pages, Array.from({length: scenario === 'cap' ? 10 : 2}, (_, idx) => idx + 1));
  const counts = ids.slice(1, 5).map(id => els[id].textContent);
  const result = els['solver-result'];
  if (scenario === 'complete') {
    assert.deepEqual(counts, ['100', '1', '1', '1']);
    assert.equal(result.children[1].href, 'https://github.com/Maxhm007/Genesis-AI-Network/issues/101');
    assert.equal(result.children[1].textContent, '#101 — <img src=x> Bounded repair');
  } else if (scenario === 'multiple') {
    assert.deepEqual(counts, ['100', '2', '1', '1']);
    const links = result.children.filter(child => child.tagName === 'a');
    assert.deepEqual(links.map(link => link.href), [
      'https://github.com/Maxhm007/Genesis-AI-Network/issues/4',
      'https://github.com/Maxhm007/Genesis-AI-Network/issues/101',
    ]);
    assert.deepEqual(links.map(link => link.textContent), [
      '#4 — Other issue', '#101 — <img src=x> Bounded repair',
    ]);
  } else if (scenario === 'idle') {
    assert.deepEqual(counts, ['100', '0', '1', '1']);
    assert.match(result.textContent, /No bounded repair/);
  } else {
    assert.deepEqual(counts, ['—', '—', '—', '—']);
    assert.match(result.textContent, /unavailable/);
    assert.equal(result.children, undefined);
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
"""


def test_pages_issues_tab_includes_the_solver_asset():
    html = (PAGES / "index.html").read_text(encoding="utf-8")
    issues = html.split('id="view-issues"', 1)[1].split("</section>", 1)[0]
    assert 'id="issue-solver"' in issues
    assert 'src="./issue-solver.js" defer' in html
    assert "exact fix is verified" in issues


@pytest.mark.parametrize("scenario", [
    "complete", "multiple", "idle", "revisit", "rate-limit", "duplicate", "cap", "missing-name", "null-label", "blank-label",
])
def test_pages_solver_displays_only_complete_github_results(scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for dashboard JavaScript")
    subprocess.run([node, "-e", NODE_TEST, str(PAGES / "issue-solver.js"), scenario], check=True, timeout=15)
