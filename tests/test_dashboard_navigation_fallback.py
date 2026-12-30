from pathlib import Path

from scripts import dashboard_navigation_fallback as nav


def _page() -> str:
    return '''<!doctype html><html><head><style>.view{display:none}.view.active{display:block}.nav button{color:#fff}</style></head><body>
<nav class="nav"><button class="active" data-view="overview">Overview</button><button data-view="issues">Issues</button><button data-view="tasks">Tasks</button></nav>
<section class="view active" id="view-overview">Overview data</section><section class="view" id="view-issues">Issues data</section><section class="view" id="view-tasks">Tasks data</section>
<script>function switchView(v){}document.querySelectorAll('.nav button').forEach(b=>b.onclick=()=>switchView(b.dataset.view));document.querySelectorAll('.nav button').forEach(x=>x.classList.toggle('active',false));</script>
</body></html>'''


def test_navigation_fallback_converts_buttons_to_hash_links(tmp_path: Path):
    page = tmp_path / "index.html"
    page.write_text(_page(), encoding="utf-8")
    nav.patch_navigation(page)
    html = page.read_text(encoding="utf-8")
    assert '<a class="active" data-view="overview" href="#view-overview" aria-current="page">Overview</a>' in html
    assert 'data-view="issues" href="#view-issues"' in html
    assert 'data-view="tasks" href="#view-tasks"' in html
    assert 'genesis-no-js-navigation' in html
    assert '.view:target{display:block}' in html
    assert "document.querySelectorAll('.nav [data-view]')" in html


def test_navigation_fallback_selected_state_follows_hash_target(tmp_path: Path):
    page = tmp_path / "index.html"
    page.write_text(_page(), encoding="utf-8")
    nav.patch_navigation(page)
    html = page.read_text(encoding="utf-8")
    assert 'genesis-target-aware-navigation' in html
    assert 'body:has(.view:target) .nav a.active{background:transparent;color:#9eb2c8;box-shadow:none}' in html
    assert 'body:has(#view-overview:target) .nav a[data-view="overview"]' in html
    assert 'body:has(#view-issues:target) .nav a[data-view="issues"]' in html
    assert 'body:has(#view-tasks:target) .nav a[data-view="tasks"]' in html


def test_navigation_fallback_exposes_current_item_to_assistive_technology(tmp_path: Path):
    page = tmp_path / "index.html"
    page.write_text(_page(), encoding="utf-8")
    nav.patch_navigation(page)
    html = page.read_text(encoding="utf-8")
    assert html.count('aria-current="page"') == 1
    assert 'genesis-aria-current-navigation' in html
    assert "item.setAttribute('aria-current', 'page')" in html
    assert "item.removeAttribute('aria-current')" in html
    assert "window.addEventListener('hashchange'" in html


def test_navigation_fallback_hashchange_synchronizes_full_dashboard_state(tmp_path: Path):
    page = tmp_path / "index.html"
    page.write_text(_page(), encoding="utf-8")
    nav.patch_navigation(page)
    html = page.read_text(encoding="utf-8")
    assert "function syncFromLocation()" in html
    assert "typeof window.switchView === 'function'" in html
    assert "window.switchView(view)" in html
    assert "window.addEventListener('hashchange', syncFromLocation)" in html


def test_navigation_fallback_unknown_hash_falls_back_to_default_view(tmp_path: Path):
    page = tmp_path / "index.html"
    page.write_text(_page(), encoding="utf-8")
    nav.patch_navigation(page)
    html = page.read_text(encoding="utf-8")
    assert "if (navItems.some((item) => item.dataset.view === requested)) return requested;" in html
    assert "return navItems[0].dataset.view;" in html


def test_navigation_fallback_is_idempotent(tmp_path: Path):
    page = tmp_path / "index.html"
    page.write_text(_page(), encoding="utf-8")
    nav.patch_navigation(page)
    first = page.read_text(encoding="utf-8")
    nav.patch_navigation(page)
    second = page.read_text(encoding="utf-8")
    assert first == second
    assert second.count('genesis-no-js-navigation') == 1
    assert second.count('genesis-target-aware-navigation') == 1
    assert second.count('genesis-aria-current-navigation') == 1


def test_navigation_fallback_rejects_missing_target(tmp_path: Path):
    page = tmp_path / "index.html"
    page.write_text('<html><head><style></style></head><body><nav class="nav"><button data-view="missing">Missing</button></nav></body></html>', encoding="utf-8")
    try:
        nav.patch_navigation(page)
    except RuntimeError as exc:
        assert "Broken dashboard navigation target" in str(exc)
    else:
        raise AssertionError("fallback must reject missing tab targets")


def test_pages_workflow_builds_hash_navigation_before_static_render():
    workflow = Path('.github/workflows/pages-status.yml').read_text(encoding='utf-8')
    assert 'python scripts/dashboard_navigation_fallback.py' in workflow
    assert workflow.index('python scripts/self_evaluation_dashboard.py') < workflow.index('python scripts/dashboard_navigation_fallback.py')
    assert workflow.index('python scripts/dashboard_navigation_fallback.py') < workflow.index('python scripts/render_static_dashboard.py')


def test_pages_artifact_already_contains_target_aware_fallback(tmp_path: Path):
    source = Path(__file__).resolve().parents[1] / nav.DASHBOARD
    artifact = tmp_path / "index.html"
    original = source.read_text(encoding="utf-8")
    artifact.write_text(original, encoding="utf-8")

    # Deploy Genesis Pages copies this file without running the converter.
    # Deploying it must never depend on a build-time conversion of buttons.
    nav.patch_navigation(artifact)
    assert artifact.read_text(encoding="utf-8") == original
    assert original.count('aria-current="page"') == 1
    for view in ("overview", "evolution", "issues", "tasks", "peers", "activity", "prs", "reports", "chat"):
        assert f'data-view="{view}" href="#view-{view}"' in original
        assert f'body:has(#view-{view}:target) .nav a[data-view="{view}"]' in original


def test_current_tab_follows_navigation_not_click_intent(tmp_path: Path):
    import re
    import shutil
    import subprocess

    import pytest

    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for the dashboard navigation test")

    generated = tmp_path / "index.html"
    generated.write_text(_page(), encoding="utf-8")
    nav.patch_navigation(generated)
    published = Path(__file__).resolve().parents[1] / nav.DASHBOARD
    for page in (generated, published):
        markup = page.read_text(encoding="utf-8")
        script = next(
            part for part in re.findall(r"<script>(.*?)</script>", markup, re.S)
            if nav.ARIA_CURRENT_MARKER in part
        )
        # Run the dashboard's legacy click binding too, if still generated.
        legacy_bindings = re.findall(
            r"document\.querySelectorAll\('\.nav [^']+'\)\.forEach"
            r"\(b=>b\.onclick=\(\)=>switchView\(b\.dataset\.view\)\);",
            markup,
        )
        program = r"""
        const assert = require('node:assert/strict');
        const vm = require('node:vm');
        const fs = require('node:fs');
        const items = ['overview', 'issues'].map(view => ({
          dataset: {view}, current: false, events: {},
          setAttribute() { this.current = true; },
          removeAttribute() { this.current = false; },
          addEventListener(event, callback) { this.events[event] = callback; }
        }));
        const events = {};
        const location = {hash: '#view-overview'};
        let visible = 'overview';
        function switchView(view) { visible = view; }
        const window = {location, switchView,
          addEventListener(event, callback) { events[event] = callback; }};
        const document = {querySelectorAll: () => items};
        vm.runInNewContext(fs.readFileSync(0, 'utf8'), {window, document, switchView});
        const current = () => items.filter(x => x.current).map(x => x.dataset.view);
        assert.deepEqual(current(), ['overview']);
        // A modified or canceled click does not navigate the current page.
        for (const event of [{ctrlKey: true}, {defaultPrevented: true}]) {
          items[1].onclick?.(event);
          items[1].events.click?.(event);
          assert.deepEqual(current(), ['overview']);
          assert.equal(visible, 'overview');
        }
        // A real navigation and Back update the current page marker.
        location.hash = '#view-issues';
        events.hashchange();
        assert.deepEqual(current(), ['issues']);
        assert.equal(visible, 'issues');
        location.hash = '#view-overview';
        events.hashchange();
        assert.deepEqual(current(), ['overview']);
        assert.equal(visible, 'overview');
        """
        completed = subprocess.run(
            [node, "-e", program],
            input="\n".join([*legacy_bindings, script]),
            text=True,
            capture_output=True,
        )
        assert completed.returncode == 0, f"{page.name}: {completed.stderr}"


def test_browser_back_to_unhashed_dashboard_restores_default_tab(tmp_path: Path):
    import re
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        import pytest
        pytest.skip("Node.js is required for the dashboard navigation test")

    generated = tmp_path / "index.html"
    generated.write_text(_page(), encoding="utf-8")
    nav.patch_navigation(generated)
    published = Path(__file__).resolve().parents[1] / nav.DASHBOARD
    for page in (generated, published):
        script = next(
            part for part in re.findall(r"<script>(.*?)</script>", page.read_text(encoding="utf-8"), re.S)
            if nav.ARIA_CURRENT_MARKER in part
        )
        program = r"""
        const assert = require('node:assert/strict');
        const vm = require('node:vm');
        const fs = require('node:fs');
        const items = ['overview', 'issues'].map(view => ({
          dataset: {view}, current: false, active: view === 'overview',
          setAttribute() { this.current = true; },
          removeAttribute() { this.current = false; }
        }));
        const events = {};
        const location = {hash: ''};
        let visible = 'overview';
        const window = {location, addEventListener(event, callback) { events[event] = callback; },
          switchView(view) {
            visible = view;
            items.forEach(item => { item.active = item.dataset.view === view; });
          }
        };
        const document = {
          querySelectorAll: () => items,
          querySelector: () => items.find(item => item.active)
        };
        vm.runInNewContext(fs.readFileSync(0, 'utf8'), {window, document});
        const current = () => items.filter(item => item.current).map(item => item.dataset.view);
        assert.deepEqual(current(), ['overview']);
        location.hash = '#view-issues';
        events.hashchange();
        assert.equal(visible, 'issues');
        assert.deepEqual(current(), ['issues']);
        // Browser Back returns to the original URL with no fragment.
        location.hash = '';
        events.hashchange();
        assert.equal(visible, 'overview');
        assert.deepEqual(current(), ['overview']);
        // Browser Forward restores the issue tab.
        location.hash = '#view-issues';
        events.hashchange();
        assert.equal(visible, 'issues');
        assert.deepEqual(current(), ['issues']);
        // Back to Overview's keyboard skip destination must also restore Overview.
        location.hash = '#main-content';
        events.hashchange();
        assert.equal(visible, 'overview');
        assert.deepEqual(current(), ['overview']);
        """
        completed = subprocess.run([node, "-e", program], input=script, text=True, capture_output=True)
        assert completed.returncode == 0, f"{page.name}: {completed.stderr}"


def _assert_skip_link(html: str) -> None:
    assert html.count('class="skip-link"') == 1
    assert html.count('id="main-content"') == 1
    assert '<body><!-- genesis-view-skip-links --><a class="skip-link" href="#main-content">Skip to main content</a>' in html or (
        '<body>\n<!-- genesis-view-skip-links --><a class="skip-link" href="#main-content">Skip to main content</a>' in html
    )
    assert '<main id="main-content" tabindex="-1" class="content">' in html
    assert '.skip-link:focus{transform:translateY(0);}' in html


def test_keyboard_skip_link_is_present_in_artifact_and_survives_regeneration(tmp_path: Path):
    source = Path(__file__).resolve().parents[1] / nav.DASHBOARD
    original = source.read_text(encoding="utf-8")
    _assert_skip_link(original)
    page = tmp_path / "index.html"
    # Reproduce older generated pages that missed the accessibility patch.
    import re
    old = re.sub(r'<!-- genesis-view-skip-links -->.*?<!-- /genesis-view-skip-links -->', '', original, count=1, flags=re.S)
    old = re.sub(r'(<section[^>]*\bid="view-[^"]+"[^>]*?) tabindex="-1"', r'\1', old)
    old = old.replace('<main id="main-content" tabindex="-1" class="content">', '<main class="content">')
    old = re.sub(r'<style id="genesis-skip-link-style">.*?</style>', '', old, count=1, flags=re.S)
    page.write_text(old, encoding="utf-8")
    nav.patch_navigation(page)
    _assert_skip_link(page.read_text(encoding="utf-8"))
    first = page.read_text(encoding="utf-8")
    nav.patch_navigation(page)
    assert page.read_text(encoding="utf-8") == first


def test_skip_links_preserve_fragment_selected_view_without_javascript(tmp_path: Path):
    import re
    page = tmp_path / "index.html"
    # Exercise a generated page with the legacy generic skip link.
    legacy = _page().replace('<body>', '<body><a class="skip-link" href="#main-content">Skip to main content</a>')
    legacy = legacy.replace('<section class="view active"', '<main id="main-content" tabindex="-1" class="content"><section class="view active"', 1)
    legacy = legacy.replace('<script>', '</main><script>', 1)
    page.write_text(legacy, encoding="utf-8")
    nav.patch_navigation(page)
    html = page.read_text(encoding="utf-8")
    # The only native skip link available for a targeted panel points back to
    # that very panel, so activating it cannot replace the selected fragment.
    assert '.skip-link-view{display:none}' in html
    assert 'body:has(.view:target) .skip-link:not(.skip-link-view){display:none}' in html
    for view in ('overview', 'issues', 'tasks'):
        assert f'data-skip-view="{view}" href="#view-{view}"' in html
        assert re.search(rf'<section[^>]*id="view-{view}"[^>]*tabindex="-1"', html)
        assert f'body:has(#view-{view}:target) .skip-link-view[data-skip-view="{view}"]' in html
    assert ']{display:block}' in html
    assert html.count('id="genesis-skip-link-style"') == 1
    first = html
    nav.patch_navigation(page)
    assert page.read_text(encoding="utf-8") == first
