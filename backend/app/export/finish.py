"""Final touches on the printed file: who made it, and how it opens.

Kept apart from the renderer so it can be tested on any PDF, and so a different renderer
(a fallback library) would still produce the same file properties.
"""

from __future__ import annotations

import io

from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, BooleanObject, DictionaryObject, FloatObject, NameObject, NumberObject, TextStringObject

AUTHOR = "DigiMediaGrow"
PRODUCER = "DigiMediaGrow reporting dashboard"


def finish_pdf(pdf: bytes, *, title: str, subject: str) -> bytes:
    """Set the properties and make the file open at 100% zoom, at the top of the first page.

    The open view is a plain destination (``/OpenAction [page /XYZ left top 1]``), a position and a
    zoom, not an action that runs anything. The links and bookmarks Chromium wrote are kept as is.
    """
    reader = PdfReader(io.BytesIO(pdf))
    writer = PdfWriter(clone_from=reader)

    writer.add_metadata(
        {
            "/Title": title,
            "/Author": AUTHOR,
            "/Subject": subject,
            "/Creator": PRODUCER,
            "/Producer": PRODUCER,
            "/Keywords": "",
        }
    )

    first = writer.pages[0]
    top = float(first.mediabox.top)
    root = writer._root_object  # pypdf offers no public setter for a zoom-carrying OpenAction
    root[NameObject("/OpenAction")] = ArrayObject(
        [first.indirect_reference, NameObject("/XYZ"), NumberObject(0), FloatObject(top), NumberObject(1)]
    )
    root[NameObject("/Lang")] = TextStringObject("en")
    prefs = DictionaryObject({NameObject("/DisplayDocTitle"): BooleanObject(True)})
    root[NameObject("/ViewerPreferences")] = prefs

    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
