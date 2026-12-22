"""The export use case: a stored dataset in, a finished PDF out."""

from __future__ import annotations

import re
from datetime import date
from uuid import UUID

from app.export.finish import finish_pdf
from app.export.pdf import ExportTooLarge, PdfRenderer
from app.export.snapshot import build_snapshot
from app.transformers.normalizer import NormalizedReport

# When the full report is longer than the page limit, retry with fewer rows per table. The measured
# height says how many to keep, so one retry usually fits; each try costs a whole browser run.
MIN_ROWS = 5
MAX_TRIES = 3
FIT_MARGIN = 0.8  # aim below the limit: the cut rows are not the only thing on the page


def export_report_pdf(
    dataset_id: UUID,
    stored: NormalizedReport,
    renderer: PdfRenderer,
    *,
    expires_at: float = 0.0,
    max_rows: int = 150,
    prepared: date | None = None,
) -> tuple[bytes, str]:
    """Return ``(pdf bytes, suggested file name)`` for the full account."""
    rows = max(MIN_ROWS, max_rows)
    for attempt in range(MAX_TRIES):
        snapshot = build_snapshot(dataset_id, stored, expires_at=expires_at, prepared=prepared, max_rows=rows)
        try:
            pdf = renderer.render(snapshot)
        except ExportTooLarge as exc:
            if rows <= MIN_ROWS or attempt == MAX_TRIES - 1:
                raise  # even the shortest version does not fit: say so now, do not try again
            rows = _fewer_rows(rows, exc)
            continue
        title = snapshot.title
        return finish_pdf(pdf, title=title, subject=f"Meta Ads performance, {snapshot.period}"), file_name(snapshot.client, snapshot.period)
    raise AssertionError("unreachable")  # the last try returns or raises


def _fewer_rows(rows: int, too_large: ExportTooLarge) -> int:
    """The next row limit: scaled by how far over the page limit the last try measured."""
    if too_large.limit_px > 0 and too_large.height_px > 0:
        scaled = int(rows * too_large.limit_px / too_large.height_px * FIT_MARGIN)
    else:
        scaled = rows // 3  # height unknown (a stand-in renderer): cut hard
    return max(MIN_ROWS, min(scaled, rows - 1))


def file_name(client: str, period: str) -> str:
    """A safe download name built from the client and period: letters, digits, dashes only."""
    stem = re.sub(r"[^A-Za-z0-9]+", "-", f"{client} {period}").strip("-")[:80] or "report"
    return f"{stem}-Meta-Ads-report.pdf"
