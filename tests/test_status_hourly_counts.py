"""Keep missing hourly issue evidence distinct from a measured empty queue."""

from pathlib import Path
import shutil
import subprocess

import pytest

from scripts.build_live_status import parse_hourly


@pytest.mark.parametrize("text", ["", "ISSUES: open=3 blocked=? resolved=0"])
def test_missing_issue_summary_is_not_an_empty_queue(text):
    assert parse_hourly(text)["issues"] == dict.fromkeys(("open", "blocked", "resolved"))


def test_explicit_issue_counts_include_zero():
    assert parse_hourly("ISSUES: open=4 blocked=0 resolved=7")["issues"] == {
        "open": 4,
        "blocked": 0,
        "resolved": 7,
    }


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js required for the Pages dashboard")
def test_pages_issue_cards_distinguish_unavailable_from_zero():
    page = Path(__file__).resolve().parents[1] / "docs" / "status" / "index.html"
    subprocess.run(["node", "-e", r"""
const assert = require('node:assert/strict');
const html = require('node:fs').readFileSync(process.argv[1], 'utf8');
const script = Array.from(html.matchAll(/<script>([\s\S]*?)<\/script>/g), m => m[1])
  .find(source => source.includes('async function loadAll('));
const fields = {};
const context = {
  document: {querySelector: id => fields[id] ??= {style: {}, value: '0'}},
  setInterval() {},
  fetch: async () => ({ok: true, json: async () => ({issues: {open: 4, blocked: 0, resolved: 7}})}),
};
require('node:vm').runInNewContext(script, context);
const counts = () => ['#iOpen', '#iBlocked', '#iResolved'].map(id => String(fields[id].textContent));
setImmediate(async () => {
  assert.deepEqual(counts(), ['4', '0', '7']);
  for (const data of [{issues: {open: null, blocked: null, resolved: null}}, {}]) {
    context.fetch = async () => ({ok: true, json: async () => data});
    await context.loadAll();
    assert.deepEqual(counts(), ['—', '—', '—']);
  }
});
""", str(page)], check=True)
