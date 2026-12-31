from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "web" / "dashboard.html"


def test_dashboard_shows_promoted_genesis_self_improvements():
    dashboard = DASHBOARD.read_text(encoding="utf-8")

    assert 'id="self-improvement"' in dashboard
    assert "Self Improvement" in dashboard
    assert "Promoted capabilities" in dashboard
    assert "genesis/learned_capabilities.py" in dashboard
    assert "Promoted to main" in dashboard
    assert "Learned capability" in dashboard
    assert "Candidate-only work and human-authored fixes are excluded" in dashboard


def test_dashboard_self_improvement_feed_reads_promoted_registry_safely():
    dashboard = DASHBOARD.read_text(encoding="utf-8")

    assert "const LEARNED_RAW=" in dashboard
    assert "learnedCapabilityNames" in dashboard
    assert "renderLearnedCapabilities" in dashboard
    assert "read <code>genesis/learned_capabilities.py</code> directly from <code>main</code>" in dashboard
    assert "/commits?author=genesis-ai&per_page=" not in dashboard
    assert "const esc=" in dashboard
    assert "setInterval(loadSelfImprovements,300000)" in dashboard


REFRESH_NODE_TEST = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(process.argv[1], 'utf8');
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)]
  .map(match => match[1]).find(script => script.includes('async function loadSelfImprovements()'));
assert.ok(script);
const startup = script.indexOf('load();loadIssueSolver();');
assert.notEqual(startup, -1);
const scenario = process.argv[2];
const elements = new Map();
let settleFirst, settleBody, bodyReached;
const first = new Promise(resolve => { settleFirst = resolve; });
const body = new Promise(resolve => { settleBody = resolve; });
const bodyWaiting = new Promise(resolve => { bodyReached = resolve; });
let calls = 0;
const response = source => ({ok: true, async text() { return source; }});
const failure = {ok: false, status: 403};
const oldSource = 'register_capability("old_one")';
const newSource = 'register_capability("new_one")\nregister_capability("new_two")';
let deadline, stalledSignal;
const context = vm.createContext({
  AbortSignal: {timeout(ms) {
    assert.ok(ms > 0 && ms < 300000);
    deadline = new AbortController();
    return deadline.signal;
  }},
  document: {querySelector(id) {
    if (!elements.has(id)) elements.set(id, {});
    return elements.get(id);
  }},
  async fetch(url, options) {
    calls += 1;
    if (scenario === 'timeout' || scenario === 'body-timeout') {
      if (calls !== 2) return response(newSource);
      stalledSignal = options.signal;
      const stalled = () => new Promise((resolve, reject) => {
        stalledSignal?.addEventListener('abort', () => reject(new Error('timeout')), {once: true});
      });
      return scenario === 'timeout' ? stalled() : {ok: true, text: stalled};
    }
    if (calls === 1) {
      return scenario === 'older-delayed-body'
        ? {ok: true, async text() { bodyReached(); return body; }}
        : first;
    }
    return scenario === 'latest-failure' ? failure : response(newSource);
  },
});
(async () => {
  vm.runInContext(script.slice(0, startup), context);
  if (scenario === 'timeout' || scenario === 'body-timeout') {
    const refresh = () => vm.runInContext('loadSelfImprovements()', context);
    await refresh();
    assert.equal(elements.get('#selfCount').textContent, 2);
    const previous = deadline;
    const pending = refresh();
    await new Promise(resolve => setImmediate(resolve));
    assert.ok(stalledSignal && deadline !== previous, 'stalled refresh has no fresh deadline');
    assert.equal(stalledSignal, deadline.signal);
    deadline.abort();
    await Promise.race([pending, new Promise((_, reject) => {
      setImmediate(() => reject(new Error('aborted refresh did not settle')));
    })]);
    assert.equal(elements.get('#selfCount').textContent, '—');
    assert.equal(elements.get('#selfLatest').textContent, '—');
    assert.equal(elements.get('#selfSource').textContent, 'unavailable');
    assert.match(elements.get('#improvements').innerHTML, /unavailable/i);
    await refresh();
    assert.equal(elements.get('#selfCount').textContent, 2);
    assert.equal(elements.get('#selfSource').textContent, 'main registry');
    return;
  }
  const older = vm.runInContext('loadSelfImprovements()', context);
  if (scenario === 'older-delayed-body') await bodyWaiting;
  await vm.runInContext('loadSelfImprovements()', context);
  const before = JSON.stringify([...elements]);
  const available = scenario !== 'latest-failure';
  assert.equal(elements.get('#selfCount').textContent, available ? 2 : '—');
  assert.equal(elements.get('#selfSource').textContent, available ? 'main registry' : 'unavailable');
  if (scenario === 'older-delayed-body') settleBody(oldSource);
  else settleFirst(scenario === 'older-failure' ? failure : response(oldSource));
  await older;
  assert.equal(JSON.stringify([...elements]), before,
    'Older refresh overwrote newer promoted-registry evidence');
})().catch(error => { console.error(error); process.exitCode = 1; });
"""


@pytest.mark.parametrize("scenario", ["older-success", "older-failure", "latest-failure", "older-delayed-body",
                                      "timeout", "body-timeout"])
def test_self_improvement_dashboard_ignores_out_of_order_refresh(scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for the inline dashboard test")
    subprocess.run([node, "-e", REFRESH_NODE_TEST, str(DASHBOARD), scenario], check=True, timeout=15)
