from __future__ import annotations

import re
from pathlib import Path

DASHBOARD = Path("docs/status/index.html")
ARIA_CURRENT_MARKER = "aria-current: page"

FALLBACK_CSS = r'''
/* genesis-no-js-navigation */
.nav a{border:0;background:transparent;color:#9eb2c8;height:37px;border-radius:9px;text-align:left;padding:0 11px;cursor:pointer;font-size:11px;font-weight:680;display:flex;align-items:center;text-decoration:none}
.nav a:hover{background:#ffffff08;color:#fff}.nav a.active{background:#15304a;color:#fff;box-shadow:inset 3px 0 0 var(--cyan)}
.view{scroll-margin-top:12px}.view:target{display:block}
body:has(.view:target) .view.active:not(:target){display:none}
@media(max-width:720px){.nav a{min-height:48px;height:auto}}
'''

TARGET_AWARE_MARKER = "genesis-target-aware-navigation"
ARIA_CURRENT_MARKER = "genesis-aria-current-navigation"


def _target_aware_css(views: list[str]) -> str:
    unique_views = list(dict.fromkeys(views))
    selectors = ",".join(
        f'body:has(#view-{view}:target) .nav a[data-view="{view}"]'
        for view in unique_views
    )
    return rf'''
/* {TARGET_AWARE_MARKER} */
body:has(.view:target) .nav a.active{{background:transparent;color:#9eb2c8;box-shadow:none}}
{selectors}{{background:#15304a;color:#fff;box-shadow:inset 3px 0 0 var(--cyan)}}
'''


def _aria_current_script() -> str:
    return rf'''<script>
/* {ARIA_CURRENT_MARKER} */
(function(){{
  const navItems = Array.from(document.querySelectorAll('.nav [data-view]'));
  if (!navItems.length) return;
  function setCurrent(view) {{
    navItems.forEach((item) => {{
      if (item.dataset.view === view) item.setAttribute('aria-current', 'page');
      else item.removeAttribute('aria-current');
    }});
  }}
  function currentView() {{
    const hash = window.location.hash || '';
    if (!hash || hash === '#main-content') return navItems[0].dataset.view;
    if (hash.startsWith('#view-')) {{
      const requested = hash.slice(6);
      if (navItems.some((item) => item.dataset.view === requested)) return requested;
      return navItems[0].dataset.view;
    }}
    const active = document.querySelector('.nav [data-view].active');
    return active ? active.dataset.view : navItems[0].dataset.view;
  }}
  function syncFromLocation() {{
    const view = currentView();
    if (typeof window.switchView === 'function') window.switchView(view);
    setCurrent(view);
  }}
  window.addEventListener('hashchange', syncFromLocation);
  syncFromLocation();
}})();
</script>'''


SKIP_VIEW_MARKER = "genesis-view-skip-links"
DEFAULT_SKIP_LINK = '<a class="skip-link" href="#main-content">Skip to main content</a>'


def _patch_skip_links(html: str, views: list[str]) -> str:
    # Native fragment navigation must keep the same selected view when JS is
    # unavailable. Only the link appropriate to the current hash is tabbable.
    if '<main class="content">' in html:
        html = html.replace('<main class="content">', '<main id="main-content" tabindex="-1" class="content">', 1)
    if '<main id="main-content" tabindex="-1" class="content">' not in html:
        return html

    links = [DEFAULT_SKIP_LINK]
    selectors = []
    for view in dict.fromkeys(views):
        target = re.compile(r'(<section\b[^>]*\bid="view-' + re.escape(view) + r'"[^>]*)(>)')
        def focusable(match: re.Match[str]) -> str:
            return match.group(0) if re.search(r'\btabindex=', match.group(1)) else match.group(1) + ' tabindex="-1">'
        html, count = target.subn(focusable, html)
        if count != 1:
            raise RuntimeError(f"Expected one dashboard skip target for {view}")
        links.append(f'<a class="skip-link skip-link-view" data-skip-view="{view}" href="#view-{view}">Skip to main content</a>')
        selectors.append(f'body:has(#view-{view}:target) .skip-link-view[data-skip-view="{view}"]')

    # Replace a legacy single link or our complete previous link group.
    group = f'<!-- {SKIP_VIEW_MARKER} -->' + ''.join(links) + f'<!-- /{SKIP_VIEW_MARKER} -->'
    pattern = rf'<!-- {SKIP_VIEW_MARKER} -->.*?<!-- /{SKIP_VIEW_MARKER} -->'
    if SKIP_VIEW_MARKER in html:
        html, count = re.subn(pattern, lambda _: group, html, flags=re.S)
        if count != 1:
            raise RuntimeError("Expected one dashboard skip link group")
    elif DEFAULT_SKIP_LINK in html:
        html = html.replace(DEFAULT_SKIP_LINK, group, 1)
    else:
        body_match = re.search(r'<body[^>]*>', html, re.I)
        if body_match is None:
            raise RuntimeError("Dashboard skip link insertion marker not found")
        html = html[:body_match.end()] + group + html[body_match.end():]

    style = (
        '<style id="genesis-skip-link-style">'
        '.skip-link{position:fixed;left:12px;top:8px;z-index:10000;padding:8px 12px;'
        'background:#15304a;color:#fff;outline:2px solid #55d9de;'
        'transform:translateY(-200%);}'
        '.skip-link:focus{transform:translateY(0);}'
        '.skip-link-view{display:none}'
        'body:has(.view:target) .skip-link:not(.skip-link-view){display:none}'
        + ','.join(selectors) + '{display:block}'
        '</style>'
    )
    if 'id="genesis-skip-link-style"' in html:
        html, count = re.subn(r'<style id="genesis-skip-link-style">.*?</style>', lambda _: style, html, flags=re.S)
        if count != 1:
            raise RuntimeError("Expected one dashboard skip link style")
    else:
        if '</head>' not in html:
            raise RuntimeError("Dashboard skip link style insertion marker not found")
        html = html.replace('</head>', style + '</head>', 1)
    return html


def patch_navigation(path: Path = DASHBOARD) -> None:
    if not path.is_file():
        raise RuntimeError(f"Dashboard not found: {path}")
    html = path.read_text(encoding="utf-8")

    # Convert every generated dashboard nav control into a normal hash link.
    # This keeps tab navigation functional even if the enhancement JavaScript
    # fails to execute in the browser.
    pattern = re.compile(r'<button(?P<attrs>[^>]*)\bdata-view="(?P<view>[^"]+)"(?P<tail>[^>]*)>(?P<label>.*?)</button>', re.S)

    def repl(match: re.Match[str]) -> str:
        attrs = (match.group("attrs") + match.group("tail")).strip()
        attrs = re.sub(r'\s*onclick="[^"]*"', '', attrs)
        attrs = re.sub(r'\s*aria-current="[^"]*"', '', attrs)
        current = ' aria-current="page"' if re.search(r'\bclass="[^"]*\bactive\b[^"]*"', attrs) else ''
        return f'<a {attrs} data-view="{match.group("view")}" href="#view-{match.group("view")}"{current}>{match.group("label")}</a>'

    html, count = pattern.subn(repl, html)
    if count < 1 and 'genesis-no-js-navigation' not in html:
        raise RuntimeError("No dashboard navigation controls found for fallback conversion")

    # Progressive enhancement must bind to either anchors or legacy buttons.
    html = html.replace("document.querySelectorAll('.nav button')", "document.querySelectorAll('.nav [data-view]')")

    # Legacy generated pages switch panels immediately on any click. Let the
    # anchors commit navigation first, then update both panel and current link.
    html = html.replace(
        "document.querySelectorAll('.nav [data-view]').forEach(b=>b.onclick=()=>switchView(b.dataset.view));",
        "",
    )

    # Verify every nav target exists in the generated page.
    links = re.findall(r'<a[^>]*data-view="([^"]+)"[^>]*href="#view-([^"]+)"', html)
    if not links:
        raise RuntimeError("No hash navigation links generated")
    views: list[str] = []
    for view, target in links:
        if view != target or f'id="view-{target}"' not in html:
            raise RuntimeError(f"Broken dashboard navigation target: {view} -> {target}")
        if not re.fullmatch(r"[A-Za-z0-9_-]+", view):
            raise RuntimeError(f"Unsafe dashboard navigation view: {view}")
        views.append(view)

    html = _patch_skip_links(html, views)

    if "genesis-no-js-navigation" not in html:
        if "</style>" not in html:
            raise RuntimeError("Dashboard style marker not found")
        html = html.replace("</style>", FALLBACK_CSS + "\n</style>", 1)

    # Hash navigation must also move the visual selected state. The generated
    # page starts with Overview carrying class="active"; without this override,
    # fallback navigation can show another view while Overview still looks
    # selected. A per-view selector makes the current :target authoritative.
    if TARGET_AWARE_MARKER not in html:
        if "</style>" not in html:
            raise RuntimeError("Dashboard style marker not found")
        html = html.replace("</style>", _target_aware_css(views) + "\n</style>", 1)

    # Expose the current navigation item to assistive technology. The first
    # generated active link gets an initial aria-current value above. A click
    # may open a new tab or be canceled, so only committed hash navigation
    # updates the current item. Refresh the generated script on older artifacts.
    if ARIA_CURRENT_MARKER in html:
        script_pattern = rf"<script>\s*/\* {ARIA_CURRENT_MARKER} \*/.*?</script>"
        html, replacements = re.subn(script_pattern, lambda _: _aria_current_script(), html, flags=re.S)
        if replacements != 1:
            raise RuntimeError("Expected exactly one dashboard accessibility script")
    else:
        if "</body>" not in html:
            raise RuntimeError("Dashboard body marker not found")
        html = html.replace("</body>", _aria_current_script() + "\n</body>", 1)

    path.write_text(html, encoding="utf-8")


if __name__ == "__main__":
    patch_navigation()
