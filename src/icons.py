"""Inline Lucide icons.

The SVGs ship in static/icons/ (Lucide, ISC licence). They are read once at
import, stripped of comments and indentation, and inlined into the markup —
no icon font, no CDN, no runtime JS. Every icon is decorative and gets
aria-hidden, so a label belongs on the control that wraps it.
"""
import re
from functools import lru_cache
from pathlib import Path

from markupsafe import Markup

ICON_DIR = Path(__file__).resolve().parent.parent / "static" / "icons"

_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_WS_RE = re.compile(r"\s+")
_SVG_OPEN_RE = re.compile(r"<svg\b[^>]*>", re.S)


@lru_cache(maxsize=64)
def _load(name: str) -> str:
    path = ICON_DIR / f"{name}.svg"
    if not path.is_file():
        return ""
    raw = _COMMENT_RE.sub("", path.read_text(encoding="utf-8"))
    return _WS_RE.sub(" ", raw).strip()


def icon(name: str, size: int = 16, cls: str = "") -> Markup:
    """Return an inline <svg> sized in px, hidden from assistive tech."""
    svg = _load(name)
    if not svg:
        return Markup("")

    attrs = (
        f'width="{size}" height="{size}" aria-hidden="true" focusable="false" '
        f'class="{("icon " + cls).strip()}"'
    )
    svg = _SVG_OPEN_RE.sub(
        lambda m: re.sub(
            r'\s(width|height|class)="[^"]*"', "", m.group(0)
        ).replace("<svg", f"<svg {attrs}", 1),
        svg,
        count=1,
    )
    return Markup(svg)
