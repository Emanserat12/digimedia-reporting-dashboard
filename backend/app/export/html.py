"""Snapshot -> HTML. The template is auto-escaped and the page is self-contained.

Fonts and the logo are inlined as data URIs and the stylesheet is inlined, so the page asks the
network for nothing (the renderer also blocks every request, belt and braces).
"""

from __future__ import annotations

import base64
import random
from functools import lru_cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from app.export.labels import HIGHLIGHT
from app.export.snapshot import CHART_HEIGHT, CHART_LEFT, CHART_WIDTH, Snapshot

PAGE_WIDTH_PX = 430  # a phone column: 100% zoom shows it edge to edge on a phone

_HERE = Path(__file__).parent
_ASSETS = _HERE / "assets"
_TEMPLATES = _HERE / "templates"


@lru_cache(maxsize=1)
def _environment() -> Environment:
    return Environment(
        loader=FileSystemLoader(_TEMPLATES),
        autoescape=select_autoescape(["html"], default=True),
        undefined=StrictUndefined,  # a misspelt field fails loudly instead of printing nothing
        trim_blocks=False,
        lstrip_blocks=False,
    )


@lru_cache(maxsize=None)
def _data_uri(name: str, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode((_ASSETS / name).read_bytes()).decode('ascii')}"


@lru_cache(maxsize=1)
def _css() -> str:
    return (_TEMPLATES / "report.css").read_text(encoding="utf-8")


def masthead_dots(frequency: float | None) -> list[tuple[int, int, float, str, float]]:
    """The dashboard's delivery-field motif, held still: 1 in ``frequency`` dots is a person reached.

    Seeded, so the same report always draws the same field.
    """
    rng = random.Random(7)
    share = 1 / frequency if frequency and frequency > 1 else 0.3
    x0, step = 215, 17
    columns = (PAGE_WIDTH_PX - x0) // step
    dots: list[tuple[int, int, float, str, float]] = []
    for col in range(columns + 1):
        weight = 0.3 + 0.7 * col / columns
        for row in range(9):
            x, y = x0 + col * step, 58 + row * step
            if rng.random() < share:
                dots.append((x, y, 2.1, HIGHLIGHT, round(0.9 * weight, 2)))
            else:
                dots.append((x, y, 1.6, "#FFFFFF", round(0.2 * weight, 2)))
    return dots


def page_css(height_px: int | None, max_page_px: int) -> str:
    """One page as tall as the content, or tall pages of ``max_page_px`` when the content is longer."""
    if height_px is None:
        return ""
    size = min(height_px, max_page_px)
    return f"@page {{ size: {PAGE_WIDTH_PX}px {size}px; margin: 0; }}"


def render_html(snapshot: Snapshot, *, page_height_px: int | None = None, max_page_px: int = 19_000) -> str:
    template = _environment().get_template("report.html")
    return template.render(
        s=snapshot,
        width=PAGE_WIDTH_PX,
        w=CHART_WIDTH,
        h=CHART_HEIGHT,
        left=CHART_LEFT,
        css=_css(),
        page_css=page_css(page_height_px, max_page_px),
        font_uri=_data_uri("instrument-sans-latin-wght-normal.woff2", "font/woff2"),
        logo_uri=_data_uri("logo.png", "image/png"),
        dots=masthead_dots(snapshot.frequency),
    )
