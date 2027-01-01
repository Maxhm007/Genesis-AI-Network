(function () {
  'use strict';

  const panel = document.getElementById('issue-solver');
  if (!panel) return;

  const api = 'https://api.github.com/repos/Maxhm007/Genesis-AI-Network/issues';
  const issuePage = 'https://github.com/Maxhm007/Genesis-AI-Network/issues/';
  const pageSize = 100;
  const maxPages = 10;
  const countFields = ['solver-open', 'solver-active', 'solver-routing', 'solver-specialist']
    .map(id => document.getElementById(id));
  const result = document.getElementById('solver-result');
  const refresh = document.getElementById('solver-refresh');
  let lastAttemptAt = null;

  async function openIssues() {
    const seen = new Set();
    const issues = [];
    const signal = AbortSignal.timeout(15000);
    for (let page = 1; page <= maxPages; page++) {
      const response = await fetch(
        `${api}?state=open&sort=created&direction=asc&per_page=${pageSize}&page=${page}`,
        {cache: 'no-store', signal},
      );
      if (!response.ok) throw new Error('GitHub issue request failed');
      const rows = await response.json();
      if (!Array.isArray(rows) || rows.length > pageSize) throw new Error('Invalid issue page');
      for (const row of rows) {
        if (!Number.isSafeInteger(row?.number) || row.number < 1 || seen.has(row.number)) {
          throw new Error('Issue listing is unstable');
        }
        seen.add(row.number);
        if (row.pull_request) continue;
        if (typeof row.title !== 'string' || !Array.isArray(row.labels)) throw new Error('Invalid issue');
        // An unreadable label can hide an active repair; an empty list is valid.
        for (const label of row.labels) {
          const name = typeof label === 'string' ? label : label?.name;
          if (typeof name !== 'string' || !name.trim()) throw new Error('Invalid issue label');
        }
        issues.push(row);
      }
      if (rows.length < pageSize) return issues;
    }
    throw new Error('Issue listing is incomplete');
  }

  const hasLabel = (issue, name) => issue.labels.some(label => (label?.name ?? label) === name);

  async function loadQueue() {
    if (refresh.disabled) return;
    lastAttemptAt = Date.now();
    refresh.disabled = true;
    countFields.forEach(field => { field.textContent = '—'; });
    result.textContent = 'Loading the live GitHub queue…';
    try {
      const issues = await openIssues();
      const active = issues.filter(issue => hasLabel(issue, 'genesis-repair-in-progress'));
      const routing = issues.filter(issue => hasLabel(issue, 'genesis-needs-routing'));
      const specialist = issues.filter(issue => hasLabel(issue, 'genesis-deepseek-handoff-pending'));
      [issues.length, active.length, routing.length, specialist.length]
        .forEach((value, index) => { countFields[index].textContent = String(value); });
      if (!active.length) {
        result.textContent = 'No bounded repair is currently marked active.';
        return;
      }
      const children = [active.length > 1 ? 'Active bounded repairs:' : 'Current bounded repair: '];
      for (const issue of active) {
        if (active.length > 1) children.push(document.createElement('br'));
        const link = document.createElement('a');
        link.href = issuePage + issue.number;
        link.textContent = `#${issue.number} — ${issue.title}`;
        children.push(link);
      }
      result.replaceChildren(...children);
    } catch {
      result.textContent = 'Complete live counts are unavailable. Check GitHub or try again.';
    } finally {
      refresh.disabled = false;
    }
  }

  refresh.addEventListener('click', loadQueue);
  const loadOnVisit = () => {
    if (window.location.hash !== '#view-issues') return;
    // Recheck on return, but avoid extra requests on rapid tab switches.
    if (lastAttemptAt === null || Date.now() - lastAttemptAt >= 60000) void loadQueue();
  };
  window.addEventListener('hashchange', loadOnVisit);
  loadOnVisit();
})();
