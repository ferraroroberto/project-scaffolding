"""The vendored nav's standalone page-head dependency is shipped and stated.

The nav's top glass is one half of the translucent top-bar recipe the owner
validated on the installed iPhone app; the page head is the other half:
`apple-mobile-web-app-status-bar-style: black-translucent` plus
`viewport-fit=auto`, with `theme-color` following the page colour.

No desktop engine reproduces the installed app, so the guard is textual: the
markup skeleton an adopter pastes, the CSS it copies and the README contract
all name the pair, and the gallery page that plays the app's head carries it.
The same skeleton is also held to the tab shape every new app copies: icon and
label only, and no Settings tab.
"""

from __future__ import annotations

from pathlib import Path

VENDORED = Path(__file__).resolve().parent.parent / "app" / "webapp" / "static" / "_vendored"
NAV = VENDORED / "shell" / "nav"

_STATUS_BAR_META = (
    '<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">'
)
_WRONG_STATUS_BAR_META = '<meta name="apple-mobile-web-app-status-bar-style" content="default">'


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _viewport_metas(html: str) -> list[str]:
    return [line for line in html.splitlines() if '<meta name="viewport"' in line]


def test_skeleton_ships_the_standalone_head() -> None:
    skeleton = _read(NAV / "nav-tabs.html")
    assert _STATUS_BAR_META in skeleton
    assert _WRONG_STATUS_BAR_META not in skeleton
    viewports = _viewport_metas(skeleton)
    assert viewports and all("viewport-fit=auto" in v for v in viewports), viewports


def test_gallery_head_carries_the_standalone_head() -> None:
    demo = _read(VENDORED / "demo" / "demo.html")
    head = demo.split("</head>", 1)[0]
    assert _STATUS_BAR_META in head
    assert _WRONG_STATUS_BAR_META not in head
    viewports = _viewport_metas(head)
    assert len(viewports) == 1 and "viewport-fit=auto" in viewports[0], viewports


def test_css_and_readme_state_the_dependency() -> None:
    css = _read(NAV / "nav-tabs.css")
    assert "`black-translucent` status-bar" in css

    readme = _read(NAV / "README.md")
    for needle in (
        "apple-mobile-web-app-status-bar-style",
        'content="black-translucent"',
        "viewport-fit=auto",
        "scroll-lock.js",
    ):
        assert needle in readme, f"README.md does not mention {needle}"
    assert _WRONG_STATUS_BAR_META not in readme


def test_skeleton_ships_no_emoji_span() -> None:
    """The markup skeleton demonstrates icon + label only, and no Settings tab."""
    skeleton = _read(NAV / "nav-tabs.html")
    assert "tab-emoji" not in skeleton
    # Settings is the page-header gear, never a tab: a new
    # app copies this skeleton, so a Settings tab here becomes one in every app.
    assert 'data-tab="settings"' not in skeleton
    assert 'id="tabSettings"' not in skeleton
    assert '<span class="tab-label">Settings</span>' not in skeleton
