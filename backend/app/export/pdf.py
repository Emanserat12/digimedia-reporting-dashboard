"""HTML -> PDF with a locked-down headless Chromium.

Why a browser: it is the only renderer that reproduces the dashboard's look exactly, with
selectable text, in-page links and bookmarks, from markup we already control.

Hardening (the page is our own escaped markup, but the data inside it came from a client file):
  * JavaScript is switched off in the browsing context, so nothing in the page can run;
  * every network request is aborted, and the context is offline;
  * one browser per export, closed in ``finally``, so nothing is shared between two reports;
  * a time limit, and a bounded number of exports at once (a Chromium is hundreds of MB);
  * the page is loaded with ``set_content``, never from a file or URL.

Chromium's own sandbox needs kernel features some hosts (Cloud Run's gVisor) do not offer. Where
it must be off, ``DASH_CHROMIUM_SANDBOX=false`` says so explicitly; the container is then the
boundary (non-root, no secrets, no network use by the page). See SECURITY.md.
"""

from __future__ import annotations

import io
import logging
import math
import threading
from dataclasses import dataclass
from typing import Protocol

from pypdf import PdfReader

from app.export.html import PAGE_WIDTH_PX, render_html
from app.export.snapshot import Snapshot

log = logging.getLogger(__name__)


class ExportError(RuntimeError):
    """Base class. The message is safe to show to the signed-in user."""


class ExportUnavailable(ExportError):
    """Chromium is not installed or would not start."""


class ExportBusy(ExportError):
    """Too many exports are running; try again shortly."""


class ExportTooLarge(ExportError):
    """The report would be longer than the limit; the caller may retry with fewer rows."""

    def __init__(self, height_px: int, limit_px: int = 0) -> None:
        super().__init__("This report is too large to export as a PDF.")
        self.height_px = height_px  # how tall the page measured
        self.limit_px = limit_px  # the tallest it may be (0 = not known)


class PdfRenderer(Protocol):
    """Anything that can print a snapshot. Tests use a fake; production uses Chromium."""

    def render(self, snapshot: Snapshot) -> bytes: ...


@dataclass(frozen=True)
class ChromiumOptions:
    executable_path: str = ""  # empty = the browser Playwright installed
    sandbox: bool = True
    timeout_seconds: float = 45.0
    max_concurrent: int = 1
    max_page_px: int = 19_000  # below the PDF page-size ceiling (14,400 pt = 19,200 px at 96 dpi)
    max_pages: int = 12


def locked_page(browser, timeout_ms: int):  # noqa: ANN001, ANN201 - Playwright types, imported lazily
    """A page that cannot run script or reach anything: the only way this module opens one."""
    context = browser.new_context(
        java_script_enabled=False,
        offline=True,
        service_workers="block",
        accept_downloads=False,
        viewport={"width": PAGE_WIDTH_PX, "height": 900},
    )
    context.route("**/*", lambda route: route.abort())
    page = context.new_page()
    page.set_default_timeout(timeout_ms)
    page.emulate_media(media="print")
    return page


class ChromiumPdfRenderer:
    def __init__(self, options: ChromiumOptions | None = None) -> None:
        self.options = options or ChromiumOptions()
        self._slots = threading.BoundedSemaphore(self.options.max_concurrent)

    def render(self, snapshot: Snapshot) -> bytes:
        # Turn a second request away at once (the API answers 503 + Retry-After) instead of parking
        # one of the server's few worker threads on it for seconds.
        if not self._slots.acquire(blocking=False):
            raise ExportBusy("Another report is being prepared. Try again in a moment.")
        try:
            return self._render(snapshot)
        finally:
            self._slots.release()

    # ------------------------------------------------------------------ internals

    def _render(self, snapshot: Snapshot) -> bytes:
        # Imported here so the app (and its tests) start without Playwright's driver loaded.
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright

        opts = self.options
        timeout_ms = int(opts.timeout_seconds * 1000)
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(
                    executable_path=opts.executable_path or None,
                    chromium_sandbox=opts.sandbox,
                    timeout=timeout_ms,
                    args=["--disable-gpu", "--disable-extensions", "--disable-dev-shm-usage", "--mute-audio"],
                )
                try:
                    return self._print(locked_page(browser, timeout_ms), snapshot)
                finally:
                    browser.close()
        except ExportError:
            raise
        except PlaywrightError as exc:
            log.error("Chromium failed: %s", str(exc).splitlines()[0] if str(exc) else type(exc).__name__)
            raise ExportUnavailable("The PDF could not be prepared on this server.") from exc

    def _print(self, page, snapshot: Snapshot) -> bytes:  # noqa: ANN001 - Playwright's Page, imported lazily
        opts = self.options
        page.set_content(render_html(snapshot), wait_until="load")
        page.evaluate("document.fonts.ready")  # the brand font is in the page; wait until it is laid out
        height = math.ceil(page.evaluate("document.documentElement.scrollHeight"))
        if height > opts.max_page_px * opts.max_pages:
            raise ExportTooLarge(height, opts.max_page_px * opts.max_pages)

        size = min(height, opts.max_page_px)
        expected = math.ceil(height / size)
        pdf = b""
        # Content that is exactly as tall as the page can spill one line onto a second page by a
        # rounding hair: give a single page a few pixels of room until it fits on one.
        for extra in (0, 2, 8, 24):
            tall = height + extra if expected == 1 else size
            page.set_content(render_html(snapshot, page_height_px=tall, max_page_px=opts.max_page_px), wait_until="load")
            page.evaluate("document.fonts.ready")
            pdf = page.pdf(
                width=f"{PAGE_WIDTH_PX}px",
                height=f"{tall}px",
                print_background=True,
                prefer_css_page_size=True,
                tagged=True,
                outline=True,
                margin={"top": "0", "right": "0", "bottom": "0", "left": "0"},
            )
            if expected > 1 or len(PdfReader(io.BytesIO(pdf)).pages) == 1:
                return pdf
        return pdf
