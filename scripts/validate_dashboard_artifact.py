from __future__ import annotations

import re
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

DASHBOARD = Path("docs/status/index.html")

REQUIRED_IDS = (
    "heroTitle",
    "ai",
    "coverage",
    "autonomy",
    "focus",
    "gapList",
    "targets",
    "taskStats",
    "peerGrid",
    "activity",
    "prs",
    "report",
    "buildMeta",
)


def _inner(html: str, element_id: str) -> str:
    match = re.search(
        rf'<(?P<tag>[A-Za-z0-9]+)\b[^>]*\bid="{re.escape(element_id)}"[^>]*>(.*?)</(?P=tag)>',
        html,
        flags=re.S,
    )
    if not match:
        raise RuntimeError(f"Generated dashboard is missing #{element_id}")
    return re.sub(r"<[^>]+>", "", match.group(2)).strip()


class _DashboardTabs(HTMLParser):
    """Collect live tab panels and their controls from rendered markup."""

    def __init__(self) -> None:
        super().__init__()
        self.panels: set[str] = set()
        self.target_counts: Counter[str] = Counter()
        self.controls: list[tuple[str, str, str]] = []
        self.nav_depth = 0
        self.template_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "template":
            self.template_depth += 1
        if self.template_depth:
            return
        attributes = dict(attrs)
        element_id = attributes.get("id") or ""
        if element_id.startswith("view-"):
            self.target_counts[element_id] += 1
        if "view" in (attributes.get("class") or "").split():
            if not re.fullmatch(r"view-[A-Za-z0-9_-]+", element_id):
                raise RuntimeError("Generated dashboard contains a tab panel without a valid view ID")
            self.panels.add(element_id)
        if tag == "nav":
            self.nav_depth += 1
        if self.nav_depth and "data-view" in attributes:
            if "hidden" not in attributes and "inert" not in attributes:
                self.controls.append((tag, attributes.get("data-view") or "", attributes.get("href") or ""))

    def handle_endtag(self, tag: str) -> None:
        if tag == "template" and self.template_depth:
            self.template_depth -= 1
        elif tag == "nav" and not self.template_depth and self.nav_depth:
            self.nav_depth -= 1


def _validate_tab_navigation(html: str) -> None:
    tabs = _DashboardTabs()
    tabs.feed(html)
    tabs.close()
    if not tabs.panels:
        raise RuntimeError("Generated dashboard has no tab panels")
    for target in sorted(tabs.panels):
        if tabs.target_counts[target] != 1:
            raise RuntimeError(f"Generated dashboard contains a duplicate tab target: #{target}")

    linked: set[str] = set()
    for tag, view, href in tabs.controls:
        if tag != "a" or href != f"#view-{view}" or href[1:] not in tabs.panels:
            raise RuntimeError(f"Generated dashboard contains a broken tab target: {view} -> {href}")
        linked.add(href[1:])
    missing = tabs.panels - linked
    if missing:
        names = ", ".join(f"#{target}" for target in sorted(missing))
        if missing:
            names = ", ".join(f"#{target}" for target in sorted(missing))
            raise RuntimeError(f"Generated dashboard is missing navigation controls for: {names}")
        if len(linked) < 8:
            # Keep the existing minimum as a separate baseline, not a tab allowlist.
            raise RuntimeError("Generated dashboard does not expose at least eight distinct navigable tabs")
        # Ensure chat tab is included in required navigable controls
        if "chat" not in linked:
            raise RuntimeError("Generated dashboard is missing navigation control for chat tab")
    if len(linked) < 8:
        # Keep the existing minimum as a separate baseline, not a tab allowlist.
        raise RuntimeError("Generated dashboard does not expose at least eight distinct navigable tabs")


def validate(path: Path = DASHBOARD) -> None:
    if not path.is_file():
        raise RuntimeError(f"Dashboard not found: {path}")
    html = path.read_text(encoding="utf-8")

    if "Loading Genesis" in _inner(html, "heroTitle"):
        raise RuntimeError("Generated dashboard still publishes a loading placeholder")
    if _inner(html, "ai") in {"", "—", "-"}:
        raise RuntimeError("Generated dashboard has no static AI capability value")
    if "Build pending" in _inner(html, "buildMeta"):
        raise RuntimeError("Generated dashboard has no deployed build identity")

    for element_id in REQUIRED_IDS:
        if not _inner(html, element_id):
            raise RuntimeError(f"Generated dashboard section #{element_id} has no static content")

    _validate_tab_navigation(html)
    if "genesis-no-js-navigation" not in html:
        raise RuntimeError("Generated dashboard lost no-JavaScript navigation fallback")
    if "genesis-dashboard-v3" not in html:
        raise RuntimeError("Generated dashboard lost the v3 reliability shell")


if __name__ == "__main__":
    validate()
