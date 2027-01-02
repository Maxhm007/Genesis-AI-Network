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
let deadline;
let stalled = false;
let now = 1800000000000;
const epoch = now;
const context = vm.createContext({
  Date: class extends Date {static now() {return now;}},
  AbortSignal: {timeout(ms) {
    assert.ok(ms > 0 && ms < 60000);
    deadline = new AbortController();
    return deadline.signal;
  }},
  document: {querySelector(id) {
    if (!elements.has(id)) elements.set(id, {classList: new Set()});
    const element = elements.get(id);
    element.classList.remove = element.classList.delete;
    element.classList.toggle = function(name, on) { on ? this.add(name) : this.delete(name); };
    return element;
  }},
  async fetch(url, options) {
    if (url.includes('GENE_REGISTRY.json')) return {ok:true, async json(){return {genes:[]};}};
    const page = Number(new URL(url).searchParams.get('page'));
    pages.push(page);
    if (scenario.startsWith('quota-') && pages.length === 2) {
      const primary = scenario === 'quota-reset';
      const headers = primary
        ? {'x-ratelimit-remaining':'0', 'x-ratelimit-reset':String(epoch/1000 + 180)}
        : {'retry-after':'180', 'x-ratelimit-remaining':'7'};
      return {ok:false, status:primary ? 403 : 429, headers:{get:key=>headers[key.toLowerCase()] ?? null}};
    }
    if (stalled) {
      if (deadline) assert.equal(options.signal, deadline.signal);
      if (page === 2) {
        return new Promise((resolve, reject) => {
          options.signal?.addEventListener('abort', () => reject(new Error('deadline')), {once: true});
        });
      }
    }
    if (scenario === 'failure' && page === 4) return {ok: false, status: 403};
    const issues = Array.from({length: page === 4 && scenario !== 'bounded' ? 1 : 100}, (_, offset) => ({
      number: (page - 1) * 100 + offset + 1,
      title: 'Issue ' + ((page - 1) * 100 + offset + 1),
      html_url: 'https://github.com/example/example/issues/' + ((page - 1) * 100 + offset + 1),
      labels: page === 4 && offset === 0
        ? [{name: 'genesis-repair-in-progress'}, ...(scenario === 'overlap' ? ['genesis-needs-routing'] : [])]
        : scenario === 'overlap' && page === 1 && offset === 1
          ? [{name: 'genesis-needs-routing'}] : [],
      ...(page === 1 && offset === 0 ? {pull_request: {}} : {}),
    }));
    if (scenario === 'exhausted') {
      // A PR must not count. A retry can still carry the exhausted label.
      if (page === 1) {
        issues[0].labels = ['genesis-solver-exhausted'];
        issues[1].labels = [{name: 'genesis-solver-exhausted'}];
      }
      if (page === 2) issues[0].labels = ['genesis-solver-exhausted'];
      if (page === 4) issues[0].labels.push('genesis-solver-exhausted');
    }
    if (scenario === 'concurrent' && page === 1) {
      for (const issue of issues.slice(0, 2)) issue.labels = ['genesis-repair-in-progress'];
      issues[1].title = 'First <repair>';
      issues[1].body = '- **Target:** `genesis/first.py`';
    }
    if (scenario === 'concurrent' && page === 4) {
      issues[0].body = '- **Target:** `genesis/last.py`';
    }
    if (scenario === 'multiple-targets' && page === 4) {
      // #725 lists the original file and a different FIFO decomposition target.
      issues[0].body = [
        '- **Target:** `web/dashboard.html`',
        '### Genesis FIFO decomposition',
        '- **Target:** `genesis/pipeline_task_state_guard.py`',
        '- **Target:** `web/dashboard.html`',
      ].join('\n');
    }
    if (scenario === 'many-targets' && page === 4) {
      issues[0].body = ['<one>.py', 'b&c.py', 'last.py', 'extra.py', 'final.py']
        .map(path => '- **Target:** `' + path + '`').join('\n');
    }
    if (scenario === 'duplicate-issue' && page === 4) issues[0].number = 100;
    if (scenario === 'duplicate-pr' && page === 4) Object.assign(issues[0], {number: 1, pull_request: {}});
    if (scenario === 'duplicate-within-page' && page === 4) issues.push({...issues[0]});
    if (scenario === 'missing-labels' && page === 4) delete issues[0].labels;
    if (scenario === 'malformed-label' && page === 4) issues[0].labels = [{id: 1}];
    if (scenario === 'empty-labels' && page === 4) issues[0].labels = [];
    if (scenario === 'invalid-number' && page === 4) delete issues[0].number;
    return {ok: true, async json() { return issues; }};
  },
});

(async () => {
  vm.runInContext(script.slice(0, startup), context);
  await vm.runInContext('loadIssueSolver()', context);
  const values = elementsWithCounts.map(key => elements.get(key).textContent);
  const current = elements.get('#currentRepair').innerHTML;
  if (scenario.startsWith('quota-')) {
    assert.deepEqual(values, ['—', '—', '—', '—', '—']);
    assert.deepEqual(pages, [1, 2]);
    now += 60000;
    await vm.runInContext('loadIssueSolver()', context);
    await vm.runInContext('load()', context);
    assert.equal(elements.get('#network').textContent, 0, 'Raw registry remains available');
    assert.match(elements.get('#runs').innerHTML, /unavailable/i);
    assert.deepEqual(pages, [1, 2], 'Do not retry during GitHub backoff');
    assert.match(elements.get('#currentRepair').innerHTML, /unavailable/i);
    now += 121000;
    await vm.runInContext('loadIssueSolver()', context);
    assert.deepEqual(pages, [1, 2, 1, 2, 3, 4]);
    assert.equal(elements.get('#solverOpen').textContent, 300);
  } else if (scenario === 'exhausted') {
    assert.deepEqual(values, [300, 300, 1, 0, 297]);
    assert.match(html, /id="solverExhausted"/);
    assert.equal(elements.get('#solverExhausted').textContent, 3);
  } else if (scenario === 'timeout') {
    assert.deepEqual(values, [300, 300, 1, 0, 299]);
    const previous = deadline;
    stalled = true;
    const pending = vm.runInContext('loadIssueSolver()', context);
    const currentDeadline = deadline;
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(pages.slice(4), [1, 2]);
    assert.ok(currentDeadline && currentDeadline !== previous,
      'stalled page left live status ' + elements.get('#solverActive').textContent + ' without a deadline');
    assert.equal(deadline, currentDeadline, 'later pages must not reset the timeout');
    deadline.abort();
    await Promise.race([pending, new Promise((_, reject) => {
      setImmediate(() => reject(new Error('aborted refresh did not settle')));
    })]);
    for (const key of elementsWithCounts) assert.equal(elements.get(key).textContent, '—');
    assert.match(elements.get('#currentRepair').innerHTML, /unavailable/i);
    assert.ok(!elements.get('#repairStage').classList.has('live'));
    stalled = false;
    await vm.runInContext('loadIssueSolver()', context);
    assert.equal(elements.get('#solverActive').textContent, 1);
    assert.ok(elements.get('#repairStage').classList.has('live'));
  } else if (scenario === 'empty-labels') {
    assert.deepEqual(values, [300, 300, 0, 0, 300]);
    assert.match(current, /idle \/ selecting/);
    assert.ok(!elements.get('#repairStage').classList.has('live'));
  } else if (scenario === 'multiple-targets' || scenario === 'many-targets') {
    assert.deepEqual(values, [300, 300, 1, 0, 299]);
    assert.match(current, /Listed targets:/);
    if (scenario === 'multiple-targets') {
      assert.deepEqual([...current.matchAll(/<code>(.*?)<\/code>/g)].map(m => m[1]),
        ['web/dashboard.html', 'genesis/pipeline_task_state_guard.py']);
    } else {
      assert.match(current, /&lt;one&gt;\.py/);
      assert.match(current, /b&amp;c\.py/);
      assert.match(current, /last\.py/);
      assert.match(current, /2 more/);
      assert.doesNotMatch(current, /<one>|extra\.py|final\.py/);
    }
  } else if (scenario === 'concurrent') {
    assert.deepEqual(values, [300, 300, 2, 0, 298]);
    assert.deepEqual([...current.matchAll(/href="[^"]*\/issues\/(\d+)"/g)].map(m => m[1]), ['2', '301']);
    assert.match(current, /#2 — First &lt;repair&gt;/);
    assert.match(current, /#301 — Issue 301/);
    assert.match(current, /Target: <code>genesis\/first\.py<\/code>/);
    assert.match(current, /genesis\/last\.py/);
    assert.ok(elements.get('#repairStage').classList.has('live'));
  } else if (scenario === 'complete' || scenario === 'overlap') {
    assert.deepEqual(pages, [1, 2, 3, 4]);
    assert.deepEqual(values, scenario === 'overlap' ? [300, 300, 1, 2, 298] : [300, 300, 1, 0, 299]);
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


@pytest.mark.parametrize("scenario", ["complete", "bounded", "failure", "overlap", "duplicate-issue", "duplicate-pr",
                                      "duplicate-within-page", "invalid-number", "concurrent", "timeout",
                                      "missing-labels", "malformed-label", "empty-labels",
                                      "multiple-targets", "many-targets", "exhausted",
                                      "quota-reset", "quota-retry"])
def test_issue_solver_does_not_publish_partial_counts(scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for the inline dashboard test")
    subprocess.run([node, "-e", NODE_TEST, str(DASHBOARD), scenario], check=True, timeout=15)


HEALTH_NODE_TEST = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(process.argv[1], 'utf8');
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)]
  .map(match => match[1]).find(script => script.includes('async function loadIssueSolver()'));
const startup = script.indexOf('load();loadIssueSolver();');
const elements = new Map();
let failed = false;
let empty = false;
let recentFailed = false;
let pulseFailed = false;
let pulseConclusion = 'success';
let pulseStatus = 'completed';
let pulseTime = new Date(Date.now() - 2 * 86400000).toISOString();
let recentTime = new Date().toISOString();
let workerRun, recentPage, jobsResponse;
const jobRequests = [];
const element = id => {
  if (!elements.has(id)) elements.set(id, {});
  return elements.get(id);
};
const context = vm.createContext({
  document: {querySelector: element},
  async fetch(url) {
    if (url.includes('/jobs')) {
      jobRequests.push(url);
      return jobsResponse;
    }
    const registry = url.includes('GENE_REGISTRY.json');
    const pulse = url.includes('/actions/workflows/gene-pulse.yml/runs?');
    if (failed || (pulse && pulseFailed) || (!registry && !pulse && recentFailed))
      return {ok: false, status: 403, async json() { return {message: 'API rate limit exceeded'}; }};
    return {ok: true, async json() {
      return registry
        ? {genes: [{display_identity: 'Gene 0', status: 'active', repository: 'example/genesis'}]}
        : {workflow_runs: empty ? [] : pulse
            ? [{name: 'Gene Pulse', conclusion: pulseConclusion, status: pulseStatus, created_at: pulseTime}]
            : recentPage?.slice(0, Number(new URL(url).searchParams.get('per_page') || 30))
              || [workerRun || {name: 'Genesis PR Baseline', conclusion: 'success', created_at: recentTime}]};
    }};
  },
});
(async () => {
  vm.runInContext(script.slice(0, startup), context);
  await vm.runInContext('load()', context);
  assert.equal(element('#network').textContent, 1);
  assert.equal(element('#active').textContent, 1);
  assert.equal(element('#pulse').textContent, '✓');
  assert.match(element('#pulseTime').textContent, /2d ago/);
  assert.match(element('#runs').innerHTML, /Genesis PR Baseline/);
  // Run 52968712358 completed successfully but its proposed fixes failed tests.
  workerRun = {name: 'Issue #383 — qwen3_fallback', id: 52968712358, event: 'workflow_dispatch',
               path: '.github/workflows/genesis-agentic-strategy-worker.yml',
               conclusion: 'success', status: 'completed', created_at: recentTime};
  await vm.runInContext('load()', context);
  assert.doesNotMatch(element('#runs').innerHTML, /class="ok"|>success</);
  assert.match(element('#runs').innerHTML, /Run finished · check repair result/);
  assert.ok(element('#runs').innerHTML.includes('href="https://github.com/Maxhm007/Genesis-AI-Network/actions/runs/52968712358"'));
  const workerPath = workerRun.path;
  workerRun.path = workerPath + '@refs/heads/main';
  await vm.runInContext('load()', context);
  assert.doesNotMatch(element('#runs').innerHTML, /class="ok"|>success</);
  assert.match(element('#runs').innerHTML, /Run finished · check repair result/);
  assert.match(element('#runs').innerHTML, /actions\/runs\/52968712358"/);
  for (const path of [undefined, workerPath + '.other@refs/heads/main']) {
    workerRun.path = path;
    await vm.runInContext('load()', context);
    assert.match(element('#runs').innerHTML, />success</);
    assert.doesNotMatch(element('#runs').innerHTML, /href=/);
  }
  workerRun.path = workerPath;
  workerRun.event = 'push';
  await vm.runInContext('load()', context);
  assert.match(element('#runs').innerHTML, />success</);
  workerRun.event = 'workflow_dispatch';
  workerRun.conclusion = 'failure';
  workerRun.id = 'bad';
  await vm.runInContext('load()', context);
  assert.match(element('#runs').innerHTML, />failure</);
  assert.doesNotMatch(element('#runs').innerHTML, /href=/);
  // Ten newer runs started before worker 52986446435 finished.
  const busy = {name:'Issue #2163 — evidence_first', id:52986446435,
                event:'workflow_dispatch', path:workerPath + '@refs/heads/main',
                status:'in_progress', conclusion:null, created_at:recentTime};
  const newer = Array.from({length:10}, (_, i) =>
    ({name:'Run ' + i, status:'completed', conclusion:'success', created_at:recentTime}));
  recentPage = [...newer, busy, {...busy, name:'Old worker', status:'completed', conclusion:'success'}];
  await vm.runInContext('load()', context);
  const crowded = element('#runs').innerHTML;
  assert.match(crowded, /actions\/runs\/52986446435">Issue #2163/);
  assert.match(crowded, /in_progress/);
  assert.match(crowded, /Run 6/);
  assert.doesNotMatch(crowded, /Run 7|Old worker/);
  recentPage = [...newer, {...busy, status:'queued'}, {...busy, name:'Not a worker', event:'push'}];
  await vm.runInContext('load()', context);
  assert.match(element('#runs').innerHTML, /Issue #2163.*queued/);
  assert.doesNotMatch(element('#runs').innerHTML, /Not a worker/);
  recentPage = [busy, ...newer];
  await vm.runInContext('load()', context);
  assert.equal(element('#runs').innerHTML.match(/Issue #2163/g).length, 1);
  recentPage = [...newer, {...busy, status:'completed', conclusion:'success'}];
  await vm.runInContext('load()', context);
  assert.doesNotMatch(element('#runs').innerHTML, /Issue #2163/);
  // 18 newer runs started while worker 53011992082 was still running.
  const burst = [...newer, ...newer.slice(0, 8)];
  const repair = {...busy, name:'Issue #353 — dependency_diagnosis', id:53011992082};
  recentPage = [...burst, repair];
  await vm.runInContext('load()', context);
  const activity = element('#runs').innerHTML;
  assert.match(activity, /actions\/runs\/53011992082">Issue #353.*in_progress/);
  assert.equal(activity.match(/class="row"/g).length, 8);
  repair.status = 'completed';
  repair.conclusion = 'success';
  await vm.runInContext('load()', context);
  assert.doesNotMatch(element('#runs').innerHTML, /Issue #353/);
  // Pages run 53083929141 failed after the seven-row window had moved on.
  const failedRun = {name:'Deploy Genesis Pages', id:53083929141, status:'completed',
                     conclusion:'failure', created_at:recentTime};
  const olderFailure = {...failedRun, name:'Older failure', id:53070504259};
  for (const page of [[...newer, busy, failedRun, olderFailure], [failedRun, ...newer, busy, olderFailure]]) {
    recentPage = page;
    await vm.runInContext('load()', context);
    const rows = element('#runs').innerHTML;
    assert.match(rows, /actions\/runs\/53083929141">Deploy Genesis Pages.*>failure</);
    assert.equal(rows.match(/Deploy Genesis Pages/g).length, 1);
    assert.match(rows, /Issue #2163.*in_progress/);
    assert.doesNotMatch(rows, /Older failure|Run 7/);
  }
  // A real Pages failure dropped to position 42 during an hour of CI.
  const flood = Array.from({length: 41}, (_, i) => ({...newer[0], name:'Burst ' + i}));
  recentPage = [...flood, {...failedRun, id:53160735982}, olderFailure];
  await vm.runInContext('load()', context);
  const afterBurst = element('#runs').innerHTML;
  assert.match(afterBurst, /actions\/runs\/53160735982">Deploy Genesis Pages.*>failure</);
  assert.doesNotMatch(afterBurst, /Older failure|Burst 7</);
  assert.equal((afterBurst.match(/class="row"/g) || []).length, 8);
  // Recovery 53155520848 was cancelled during dispatch and fell to row 23.
  const cancelled = {name:'Genesis Agentic Lab Recovery', id:53155520848, status:'completed',
    path:'.github/workflows/genesis-agentic-lab-recovery.yml', conclusion:'cancelled', created_at:recentTime};
  const unrelated = {...cancelled, name:'Another workflow', path:cancelled.path+'.other', id:1};
  const earlier = {...cancelled, id:53151007988, name:'Earlier recovery'};
  for (const page of [
    [...burst, ...newer.slice(0,3), unrelated, cancelled, earlier, failedRun, busy],
    [{...cancelled, path:cancelled.path+'@refs/heads/main'}, ...newer, earlier, failedRun, busy]
  ]) {
    recentPage = page;
    await vm.runInContext('load()', context);
    const rows = element('#runs').innerHTML;
    assert.match(rows, /actions\/runs\/53155520848">Genesis Agentic Lab Recovery.*>cancelled</);
    assert.equal(rows.match(/Genesis Agentic Lab Recovery/g).length, 1);
    assert.match(rows, /Deploy Genesis Pages.*>failure</);
    assert.match(rows, /Issue #2163.*in_progress/);
    assert.doesNotMatch(rows, /Earlier recovery|Another workflow|Run 7/);
  }
  // The run list only says "failure"; attempt 2 failed at Configure Pages.
  const pagesRun = {...failedRun, id:53261854652, run_attempt:2};
  const job = {run_id:pagesRun.id, run_attempt:2, conclusion:'failure',
               steps:[{name:'Checkout', conclusion:'success'},
                      {name:'Configure Pages', conclusion:'failure'}]};
  jobsResponse = {ok:true, async json(){return {jobs:[job]};}};
  recentPage = [...flood, pagesRun, {...olderFailure, run_attempt:2}];
  await vm.runInContext('load()', context);
  assert.match(element('#runs').innerHTML, /Deploy Genesis Pages<\/a><br>[^>]*>Failed step: Configure Pages/);
  assert.equal(element('#runs').innerHTML.match(/Failed step:/g).length, 1);
  assert.doesNotMatch(element('#runs').innerHTML, /Checkout|Older failure/);
  await vm.runInContext('load()', context);
  assert.deepEqual(jobRequests, [
    'https://api.github.com/repos/Maxhm007/Genesis-AI-Network/actions/runs/53261854652/attempts/2/jobs?per_page=100'
  ]);
  pagesRun.run_attempt = 3;
  await vm.runInContext('load()', context);
  assert.doesNotMatch(element('#runs').innerHTML, /Configure Pages/);
  jobsResponse = {ok:false, status:403};
  await vm.runInContext('load()', context);
  assert.match(element('#runs').innerHTML, /Deploy Genesis Pages.*>failure</);
  assert.doesNotMatch(element('#runs').innerHTML, /Failed step|GitHub API rate limit/);
  pagesRun.run_attempt = 4;
  jobsResponse = {ok:true, async json(){return {jobs:[{...job, run_attempt:4,
    steps:[{name:'Build <test>', conclusion:'failure'}]}]};}};
  await vm.runInContext('load()', context);
  assert.match(element('#runs').innerHTML, /Failed step: Build &lt;test&gt;/);
  // Late job details must not replace a newer, successful refresh.
  pagesRun.run_attempt = 5;
  let release, started;
  const waiting = new Promise(resolve => {started = resolve;});
  jobsResponse = {ok:true, json(){started();return new Promise(resolve => {release = resolve;});}};
  const pending = vm.runInContext('load()', context);
  await Promise.race([waiting, pending.then(() => assert.fail('Expected a job lookup'))]);
  assert.match(element('#runs').innerHTML, /Deploy Genesis Pages.*>failure</);
  recentPage = newer;
  await vm.runInContext('load()', context);
  release({jobs:[{...job, run_attempt:5}]});
  await pending;
  assert.doesNotMatch(element('#runs').innerHTML, /Deploy Genesis Pages|Configure Pages/);
  recentPage = undefined;
  workerRun = undefined;
  // An unfinished run must not look identical to a failed or cancelled run.
  for (const [conclusion, status, symbol, label] of [
    ['failure', 'completed', '!', 'failure'],
    ['cancelled', 'completed', '!', 'cancelled'],
    [null, 'in_progress', '•', 'in progress'],
    [null, 'queued', '•', 'queued'],
  ]) {
    pulseConclusion = conclusion;
    pulseStatus = status;
    await vm.runInContext('load()', context);
    assert.equal(element('#pulse').textContent, symbol);
    assert.match(element('#pulseTime').textContent, new RegExp(label + ' · 2d ago'));
  }
  pulseConclusion = 'success';
  pulseStatus = 'completed';
  // Bad timestamps must not invent an age or hide a valid run result.
  // The viewer's clock may lag behind GitHub's creation time.
  const future = new Date(Date.now() + 3600000).toISOString();
  for (const stamp of [null, undefined, 'not-a-date', '', future]) {
    pulseTime = recentTime = stamp;
    await vm.runInContext('load()', context);
    assert.equal(element('#pulseTime').textContent, 'success · time unavailable');
    assert.match(element('#runs').innerHTML, /Genesis PR Baseline.*success.*time unavailable/);
  }
  pulseTime = recentTime = new Date(Date.now() - 3 * 3600000).toISOString();
  await vm.runInContext('load()', context);
  assert.equal(element('#pulseTime').textContent, 'success · 3h ago');
  assert.match(element('#runs').innerHTML, /3h ago/);
  // Each metric stays accurate when only the other endpoint fails.
  recentFailed = true;
  await vm.runInContext('load()', context);
  assert.equal(element('#pulse').textContent, '✓');
  assert.match(element('#runs').innerHTML, /unavailable/i);
  recentFailed = false;
  pulseFailed = true;
  await vm.runInContext('load()', context);
  assert.equal(element('#pulse').textContent, '—');
  assert.match(element('#pulseTime').textContent, /unavailable/i);
  assert.match(element('#runs').innerHTML, /Genesis PR Baseline/);
  pulseFailed = false;
  failed = true;
  await vm.runInContext('load()', context);
  assert.equal(element('#network').textContent, '—');
  assert.equal(element('#active').textContent, '—');
  assert.match(element('#genes').innerHTML, /unavailable/i);
  assert.equal(element('#pulse').textContent, '—');
  assert.match(element('#pulseTime').textContent, /unavailable/i);
  assert.match(element('#runs').innerHTML, /unavailable/i);
  failed = false;
  empty = true;
  await vm.runInContext('load()', context);
  assert.equal(element('#network').textContent, 1);
  assert.equal(element('#active').textContent, 1);
  assert.equal(element('#pulseTime').textContent, 'no pulse run yet');
  assert.match(element('#runs').innerHTML, /no workflow data/i);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""


def test_health_dashboard_marks_failed_refresh_unavailable():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for the inline dashboard test")
    subprocess.run([node, "-e", HEALTH_NODE_TEST, str(DASHBOARD)], check=True, timeout=15)


REFRESH_NODE_TEST = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(process.argv[1], 'utf8');
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)]
  .map(match => match[1]).find(script => script.includes('async function loadIssueSolver()'));
const startup = script.indexOf('load();loadIssueSolver();');
const scenario = process.argv[2];
const elements = new Map();
let settleFirst;
let calls = 0;
const first = new Promise(resolve => { settleFirst = resolve; });
const issue = {number: 7, title: 'Current issue', html_url: 'https://github.com/example/example/issues/7',
  labels: [{name: 'genesis-repair-in-progress'}]};
const response = issues => ({ok: true, async json() { return issues; }});
const failure = {ok: false, status: 403};
const context = vm.createContext({
  document: {querySelector(id) {
    if (!elements.has(id)) elements.set(id, {classList: new Set()});
    const element = elements.get(id);
    element.classList.remove = element.classList.delete;
    element.classList.toggle = function(name, on) { on ? this.add(name) : this.delete(name); };
    return element;
  }},
  async fetch() {
    calls += 1;
    if (calls === 1) return first;
    return scenario === 'latest-failure' ? failure : response([issue]);
  },
});
(async () => {
  vm.runInContext(script.slice(0, startup), context);
  const older = vm.runInContext('loadIssueSolver()', context);
  await vm.runInContext('loadIssueSolver()', context);
  assert.equal(calls, 2);
  settleFirst(scenario === 'older-failure' ? failure : response([]));
  await older;
  const available = scenario !== 'latest-failure';
  assert.equal(elements.get('#solverActive').textContent, available ? 1 : '—');
  assert.equal(elements.get('#solverExhausted').textContent, available ? 0 : '—');
  assert.equal(elements.get('#issues').textContent, available ? 1 : '—');
  assert.match(elements.get('#currentRepair').innerHTML, available ? /#7/ : /unavailable/i);
  assert.equal(elements.get('#repairStage').classList.has('live'), available);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""


@pytest.mark.parametrize("scenario", ["older-success", "older-failure", "latest-failure"])
def test_issue_solver_ignores_out_of_order_refresh(scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for the inline dashboard test")
    subprocess.run([node, "-e", REFRESH_NODE_TEST, str(DASHBOARD), scenario], check=True, timeout=15)


HEALTH_REFRESH_NODE_TEST = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(process.argv[1], 'utf8');
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)]
  .map(match => match[1]).find(script => script.includes('async function loadIssueSolver()'));
const startup = script.indexOf('load();loadIssueSolver();');
const [endpoint, scenario] = process.argv[2].split(':');
const elements = new Map();
const element = id => {
  if (!elements.has(id)) elements.set(id, {});
  return elements.get(id);
};
let settle, reached, abortRequest;
const blocked = new Promise((resolve, reject) => { settle = resolve; abortRequest = reject; });
const waiting = new Promise(resolve => { reached = resolve; });
const failure = {ok: false, status: 403};
let newer = false;
let deadline, stalledSignal;
const response = (kind, fresh) => ({
  ok: true, async json() {
    if (kind === 'registry') return {genes: Array.from({length: fresh ? 2 : 1}, () => ({
      display_identity: fresh ? 'New gene' : 'Old gene', status: 'active', repository: 'example/genesis'
    }))};
    return {workflow_runs: [{name: fresh ? 'New run' : 'Old run',
      conclusion: fresh ? 'success' : 'failure', created_at: new Date().toISOString()}]};
  }
});
const context = vm.createContext({
  document: {querySelector: element},
  AbortSignal: {timeout(ms) {
    assert.ok(ms > 0 && ms < 60000);
    deadline = new AbortController();
    return deadline.signal;
  }},
  async fetch(url, options) {
    const kind = url.includes('GENE_REGISTRY.json') ? 'registry'
      : url.includes('/actions/workflows/gene-pulse.yml/runs?') ? 'pulse' : 'runs';
    if (!newer && kind === endpoint) {
      if (scenario === 'timeout') {
        stalledSignal = options?.signal;
        stalledSignal?.addEventListener('abort', () => abortRequest(new Error('timeout')), {once: true});
      }
      reached();
      return blocked;
    }
    if (options?.signal?.aborted) throw new Error('expired signal');
    return newer && scenario === 'latest-failure' && kind === endpoint ? failure : response(kind, newer);
  }
});
(async () => {
  vm.runInContext(script.slice(0, startup), context);
  if (scenario === 'timeout') {
    newer = true;
    await vm.runInContext('load()', context);
    assert.equal(element('#pulse').textContent, '✓');
    assert.match(element('#runs').innerHTML, /New run/);
    assert.equal(element('#network').textContent, 2);
    newer = false;
  }
  const older = vm.runInContext('load()', context);
  await waiting;
  if (scenario === 'timeout') {
    assert.ok(stalledSignal, endpoint + ' can keep stale health data indefinitely');
    assert.equal(stalledSignal, deadline.signal);
    deadline.abort();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(element('#pulse').textContent, endpoint === 'pulse' ? '—' : '!');
    assert.match(element('#runs').innerHTML, endpoint === 'runs' ? /unavailable/ : /Old run/);
    assert.equal(element('#network').textContent, endpoint === 'registry' ? '—' : 1);
    await older;
    newer = true;
    await vm.runInContext('load()', context);
    assert.equal(element('#pulse').textContent, '✓');
    assert.match(element('#runs').innerHTML, /New run/);
    assert.equal(element('#network').textContent, 2);
    return;
  }
  if (scenario === 'slow-panel') {
    // Let all unblocked responses render while one request is still pending.
    await new Promise(resolve => setImmediate(resolve));
    if (endpoint !== 'registry') assert.equal(element('#network').textContent, 1);
    if (endpoint !== 'runs') assert.match(element('#runs').innerHTML, /Old run/);
    if (endpoint !== 'pulse') assert.equal(element('#pulse').textContent, '!');
    settle(response(endpoint, false));
    await older;
    return;
  }
  newer = true;
  await vm.runInContext('load()', context);
  const before = JSON.stringify([...elements]);
  settle(scenario === 'older-failure' ? failure : response(endpoint, false));
  await older;
  assert.equal(JSON.stringify([...elements]), before, 'Older refresh overwrote newer health data');
})().catch(error => { console.error(error); process.exitCode = 1; });
"""


@pytest.mark.parametrize("endpoint", ["registry", "runs", "pulse"])
@pytest.mark.parametrize("scenario", ["older-success", "older-failure", "latest-failure", "slow-panel", "timeout"])
def test_health_dashboard_ignores_out_of_order_refresh(endpoint, scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for the inline dashboard test")
    subprocess.run([node, "-e", HEALTH_REFRESH_NODE_TEST, str(DASHBOARD),
                    f"{endpoint}:{scenario}"], check=True, timeout=15)

# GitHub run 52992357257: attempt 2 started 76s after creation.
RERUN_NODE_TEST = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(process.argv[1], 'utf8');
const script = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)]
  .map(match => match[1]).find(script => script.includes('async function loadIssueSolver()'));
const run = {
  name: 'Deploy Genesis Pages', status: 'completed', conclusion: 'failure',
  run_attempt: 2, created_at: '2026-12-31T15:39:28Z', run_started_at: '2026-12-31T15:40:44Z'
};
const elements = {};
const context = vm.createContext({
  Date: class extends Date { static now() { return Date.parse('2026-12-31T15:40:56Z'); } },
  document: {querySelector: id => elements[id] ||= {}},
  async fetch() {return {ok: true, async json() {return {workflow_runs: [run]};}};}
});
vm.runInContext(script.slice(0, script.indexOf('load();loadIssueSolver();')), context);
(async () => {
  const pulse = process.argv[2] === 'pulse';
  const render = async () => {
    await vm.runInContext(pulse ? 'loadPulse(healthRefresh)' : 'loadRecentRuns(healthRefresh)', context);
    return pulse ? elements['#pulseTime'].textContent : elements['#runs'].innerHTML;
  };
  assert.match(await render(), /failure.*attempt 2 started 12s ago/);
  for (const stamp of [undefined, 'not-a-time', run.created_at, '2026-12-31T15:20:00Z']) {
    run.run_started_at = stamp;
    assert.match(await render(), /failure.*attempt 2 · time unavailable/);
  }
  run.status = 'queued';
  run.conclusion = null;
  run.run_started_at = '2026-12-31T15:40:44Z';
  assert.match(await render(), /queued.*attempt 2 · time unavailable/);
  run.status = 'in_progress';
  assert.match(await render(), /in[_ ]progress.*attempt 2 started 12s ago/);
  run.run_attempt = 1;
  assert.match(await render(), /1m ago/);
})().catch(error => { console.error(error); process.exitCode = 1; });
"""


@pytest.mark.parametrize("panel", ["recent", "pulse"])
def test_workflow_retry_uses_attempt_start_instead_of_original_age(panel):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js is required for dashboard tests")
    subprocess.run([node, "-e", RERUN_NODE_TEST, str(DASHBOARD), panel], check=True, timeout=15)


def test_follow_up_explains_where_to_track_an_unsuccessful_repair():
    # A failed method (as on #494) does not replace the tracking issue.
    html = DASHBOARD.read_text(encoding="utf-8")
    follow_up = html.split("<strong>Follow-up</strong>", 1)[1].split("</small>", 1)[0]
    assert "same issue" in follow_up.lower()
    assert "open" in follow_up.lower()
    assert "creates a successor" not in follow_up.lower()
