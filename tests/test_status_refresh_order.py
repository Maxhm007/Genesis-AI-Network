"""Prevent out-of-order refreshes from rolling back the Pages dashboard."""

from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js required for the Pages dashboard")
@pytest.mark.parametrize("scenario", ["late-data", "late-error", "current-error", "slow-network"])
def test_refresh_order(scenario):
    page = Path(__file__).resolve().parents[1] / "docs" / "status" / "index.html"
    subprocess.run(["node", "-e", r"""
const assert = require('node:assert/strict');
const html = require('node:fs').readFileSync(process.argv[1], 'utf8');
const script = Array.from(html.matchAll(/<script>([\s\S]*?)<\/script>/g), m => m[1])
  .find(source => source.includes('async function loadAll('));
const fields = {};
const mode = process.argv[2];
let refresh;
const pending = [];
const context = {
  document: {querySelector: id => fields[id] ??= {style: {}, value: '0'}},
  setInterval(fn) {refresh = fn;},
  fetch: async () => ({ok: true, json: () => new Promise((resolve, reject) => {
    pending.push({succeed: open => resolve({issues: {open}}), fail: () => reject(Error('offline'))});
  })}),
};
require('node:vm').runInNewContext(script, context);
let finished = false;
process.on('beforeExit', () => assert.ok(finished, 'refresh promises did not settle'));
const tick = () => new Promise(resolve => setImmediate(resolve));
(async () => {
  await tick();
  pending[0].succeed(4);
  await tick();
  const older = refresh();
  const newer = context.loadAll();
  await tick();
  if (mode === 'slow-network') {
    pending[1].succeed(7);
    await older;
    assert.equal(String(fields['#iOpen'].textContent), '7');
  }
  if (mode === 'current-error') pending[2].fail();
  else pending[2].succeed(0);
  await newer;
  if (mode === 'late-error') pending[1].fail();
  else if (mode !== 'slow-network') pending[1].succeed(7);
  await older;
  assert.equal(String(fields['#iOpen'].textContent), mode === 'current-error' ? '4' : '0');
  for (const id of ['#updated', '#sideUpdated']) {
    assert.equal(fields[id].textContent.includes('unavailable'), mode === 'current-error');
  }
  finished = true;
})().catch(error => {console.error(error); process.exitCode = 1;});
""", str(page), scenario], check=True, timeout=15)
