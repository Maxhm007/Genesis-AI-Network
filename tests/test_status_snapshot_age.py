"""Exercise the Pages snapshot header with a fixed browser clock."""

from pathlib import Path
import shutil
import subprocess

import pytest


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js required for the Pages dashboard")
def test_snapshot_header_does_not_report_unreliable_times_as_fresh():
    page = Path(__file__).resolve().parents[1] / "docs" / "status" / "index.html"
    subprocess.run(["node", "-e", r"""
const assert = require('node:assert/strict');
const html = require('node:fs').readFileSync(process.argv[1], 'utf8');
const script = Array.from(html.matchAll(/<script>([\s\S]*?)<\/script>/g), m => m[1])
  .find(source => source.includes('async function loadAll('));
const fields = {};
const document = {querySelector: id => fields[id] ??= {style: {}, value: '0'}};
const context = {
  document,
  Date: class extends Date { static now() { return Date.parse('2027-01-01T12:00:00Z'); } },
  setInterval() {},
  fetch: async () => ({ok: true, json: async () => ({
    generated_at: '2027-01-01T12:05:00Z',
    hourly_report: {updated_at: 'not-a-date'},
    recent_activity: [{date: '2027-01-01T11:58:00Z', message: 'update'}],
  })}),
};
require('node:vm').runInNewContext(script, context);
setImmediate(() => {
  for (const id of ['#updated', '#sideUpdated']) {
    assert.equal(fields[id].textContent, 'Snapshot unknown · report unknown');
  }
  assert.match(fields['#activity'].innerHTML, /2m ago/);
});
""", str(page)], check=True)
