const { readFileSync } = require('node:fs');
const { runInNewContext } = require('node:vm');
const assert = require('node:assert/strict');
const { test } = require('node:test');
const html = readFileSync(new URL('../ui/index.html', `file://${__filename}`), 'utf8');
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1]
  .replace(/^health\(\);$|^checkUpdates\(\);$/gm, '');

function page(fetch) {
  const elements = new Map();
  const links = [];
  const window = { open: url => links.push(url) };
  const document = {
    querySelectorAll: () => [],
    getElementById: id => {
      if (!elements.has(id)) elements.set(id, {});
      return elements.get(id);
    },
  };
  const context = { document, window, fetch };
  runInNewContext(script, context);
  return {
    check: () => elements.get('checkUpdate').onclick(),
    text: () => elements.get('updateText').textContent,
    open: () => elements.get('openRelease').onclick(),
    links,
  };
}

const windowsTag = 'v0.2.0-desktop-alpha.3';
const windowsRelease = {
  tag_name: windowsTag,
  html_url: 'https://example.invalid/unexpected',
  assets: [{name: `Genesis-AI-Setup-${windowsTag}.exe`}],
};
const androidTag = n => `v0.1.0-android-alpha.${n}`;
const androidRelease = n => ({
  tag_name: androidTag(n),
  assets: [{name: `Genesis-AI-Setup-${androidTag(n)}.exe`}],
});
const response = (items, ok = true) => ({ok, json: async () => items});
const releasesUrl = 'https://github.com/Maxhm007/Genesis-AI-Network/releases';

test('finds the Windows build beyond newer Android releases', async () => {
  const calls = [];
  const releases = [...Array.from({length: 35}, (_, i) => androidRelease(i + 1)), windowsRelease];
  const ui = page(async url => {
    calls.push(url);
    const u = new URL(url);
    const size = Number(u.searchParams.get('per_page'));
    const start = (Number(u.searchParams.get('page') || 1) - 1) * size;
    return response(releases.slice(start, start + size));
  });
  await ui.check();
  assert.equal(calls.length, 2);
  assert.match(ui.text(), /Latest Windows build: v0\.2\.0-desktop-alpha\.3/);
  ui.open();
  assert.deepEqual(ui.links, [`${releasesUrl}/tag/${windowsTag}`]);
});

test('expired or failed lookup discards the previous release link', async () => {
  let fail = false;
  const ui = page(async () => fail ? response({message: 'rate limited'}, false) : response([windowsRelease]));
  await ui.check();
  fail = true;
  await ui.check();
  assert.match(ui.text(), /Could not check GitHub Releases/);
  ui.open();
  assert.deepEqual(ui.links, [releasesUrl]);
});

test('reports when the search reaches its cap instead of claiming there is no build', async () => {
  let requests = 0;
  const ui = page(async () => {
    requests++;
    return response(Array.from({length: 30}, (_, i) => androidRelease(requests * 30 + i)));
  });
  await ui.check();
  assert.equal(requests, 4);
  assert.match(ui.text(), /search limit/);
});
