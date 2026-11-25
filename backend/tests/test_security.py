import io
import zipfile

import pytest

from app.core.config import Settings
from app.core.security import UploadKind, UploadRejected, assert_safe_xlsx, sanitize_cell_text, sniff_upload


def _zip(entries: dict[str, bytes], compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=compression) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return buffer.getvalue()


MINIMAL_XLSX_PARTS = {"[Content_Types].xml": b"<Types/>", "xl/workbook.xml": b"<workbook/>"}


class TestSniffUpload:
    def test_csv_text(self):
        assert sniff_upload("﻿Campaign name,Reach\n".encode(), "export.csv") is UploadKind.CSV

    def test_xlsx_signature(self):
        assert sniff_upload(_zip(MINIMAL_XLSX_PARTS), "export.xlsx") is UploadKind.XLSX

    @pytest.mark.parametrize(
        ("payload", "name"),
        [
            (b"%PDF-1.7 ...", "export.csv"),
            (b"MZ\x90\x00", "export.csv"),
            (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1rest", "export.xlsx"),
            (b"Campaign name\x00,Reach", "export.csv"),
            (b"\xff\xfe\x00\x00bad utf8 \xc3\x28", "export.csv"),
        ],
    )
    def test_rejects_binary_or_invalid_text(self, payload, name):
        with pytest.raises(UploadRejected):
            sniff_upload(payload, name)

    def test_rejects_extension_mismatch(self):
        with pytest.raises(UploadRejected, match=".xlsx"):
            sniff_upload(_zip(MINIMAL_XLSX_PARTS), "export.csv")
        with pytest.raises(UploadRejected, match=".csv"):
            sniff_upload(b"Campaign name,Reach\n", "export.xlsx")

    def test_rejects_empty_and_oversize(self):
        with pytest.raises(UploadRejected, match="empty"):
            sniff_upload(b"", "export.csv")
        with pytest.raises(UploadRejected, match="limit"):
            sniff_upload(b"a" * 11, "export.csv", Settings(max_upload_bytes=10))

    def test_multibyte_character_split_at_window_edge_is_accepted(self):
        payload = b"a" * 4095 + "é".encode() + b"\n"
        assert sniff_upload(payload, "export.csv") is UploadKind.CSV


class TestAssertSafeXlsx:
    def test_accepts_minimal_workbook(self):
        assert_safe_xlsx(_zip(MINIMAL_XLSX_PARTS))

    def test_rejects_macro_workbook(self):
        with pytest.raises(UploadRejected, match="Macro"):
            assert_safe_xlsx(_zip({**MINIMAL_XLSX_PARTS, "xl/vbaProject.bin": b"\x00"}))

    def test_rejects_non_workbook_zip(self):
        with pytest.raises(UploadRejected, match="not an Excel workbook"):
            assert_safe_xlsx(_zip({"readme.txt": b"hello"}))

    def test_rejects_path_traversal(self):
        with pytest.raises(UploadRejected, match="unsafe internal path"):
            assert_safe_xlsx(_zip({**MINIMAL_XLSX_PARTS, "../evil.xml": b"x"}))

    def test_rejects_zip_bomb_ratio(self):
        with pytest.raises(UploadRejected, match="compression ratio"):
            assert_safe_xlsx(_zip({**MINIMAL_XLSX_PARTS, "xl/worksheets/sheet1.xml": b"0" * 5_000_000}))

    def test_rejects_total_expansion(self):
        bomb = _zip({**MINIMAL_XLSX_PARTS, "xl/big.xml": b"x" * 2_000}, compression=zipfile.ZIP_STORED)
        with pytest.raises(UploadRejected, match="expands beyond"):
            assert_safe_xlsx(bomb, Settings(max_xlsx_uncompressed_bytes=1_000))

    def test_rejects_garbage(self):
        with pytest.raises(UploadRejected, match="not a valid"):
            assert_safe_xlsx(b"PK\x03\x04garbage")


def test_sanitize_cell_text_strips_controls_and_bounds_length():
    assert sanitize_cell_text("  Spring\x00 Launch\x1b  ") == "Spring Launch"
    assert len(sanitize_cell_text("x" * 10_000)) == 512
