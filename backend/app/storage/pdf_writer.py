"""Minimal zero-dependency pure-Python PDF 1.4 renderer for offline sheets & reports."""

from __future__ import annotations

import textwrap
from collections.abc import Sequence


def _sanitize_pdf_text(text: str) -> str:
    """Normalize text into safe single-line Latin-1/ASCII PDF literal string content."""
    replacements = {
        "\u2014": "--",
        "\u2013": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "*",
        "\u2192": "->",
        "\u2194": "<->",
    }
    cleaned = text
    for src, dst in replacements.items():
        cleaned = cleaned.replace(src, dst)
    ascii_safe = cleaned.encode("ascii", errors="replace").decode("ascii")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _paginate_lines(
    title: str,
    sections: Sequence[tuple[str, Sequence[str]]],
    *,
    max_width: int = 84,
    lines_per_page: int = 44,
) -> list[list[tuple[str, bool]]]:
    """Lay out wrapped document lines into pages of `(text, is_heading)` entries."""
    flat: list[tuple[str, bool]] = [
        (title, True),
        ("=" * min(len(title), max_width), False),
        ("", False),
    ]
    for heading, body_lines in sections:
        if heading.strip():
            flat.append((heading.strip(), True))
        for raw_line in body_lines:
            if not raw_line.strip():
                flat.append(("", False))
                continue
            wrapped = textwrap.wrap(
                raw_line,
                width=max_width,
                break_long_words=True,
                break_on_hyphens=False,
            )
            for segment in wrapped or [""]:
                flat.append((segment, False))
        flat.append(("", False))

    pages: list[list[tuple[str, bool]]] = []
    for idx in range(0, len(flat), lines_per_page):
        pages.append(flat[idx : idx + lines_per_page])
    return pages or [[(title, True)]]


def render_text_as_pdf(
    title: str,
    sections: Sequence[tuple[str, Sequence[str]]],
) -> bytes:
    """Render structured sections into a valid multi-page PDF 1.4 byte stream."""
    pages = _paginate_lines(title, sections)

    # Objects:
    # 1 = Catalog
    # 2 = Pages
    # 3 = Font F1 (Helvetica)
    # 4 = Font F2 (Helvetica-Bold)
    # 5.. = pairs of (PageObj, ContentStreamObj)
    objects: list[bytes] = []
    page_obj_ids: list[int] = []
    first_page_obj_id = 5
    for idx in range(len(pages)):
        page_obj_ids.append(first_page_obj_id + idx * 2)

    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    kids = " ".join(f"{pid} 0 R" for pid in page_obj_ids)
    objects.append(f"<< /Type /Pages /Kids [ {kids} ] /Count {len(pages)} >>".encode("ascii"))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>")

    for idx, page_lines in enumerate(pages):
        page_id = first_page_obj_id + idx * 2
        content_id = page_id + 1
        stream_cmds: list[str] = ["BT", "54 756 Td"]
        for line_idx, (line_text, is_heading) in enumerate(page_lines):
            font_ref = "/F2 12 Tf" if is_heading else "/F1 10 Tf"
            escaped = _sanitize_pdf_text(line_text)
            if line_idx > 0:
                stream_cmds.append("0 -15 Td")
            stream_cmds.append(font_ref)
            stream_cmds.append(f"({escaped}) Tj")
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("ascii")

        page_dict = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        ).encode("ascii")
        content_obj = (
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"\nendstream"
        )
        objects.append(page_dict)
        objects.append(content_obj)

    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj_num, body in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        buf.extend(body)
        buf.extend(b"\nendobj\n")

    xref_offset = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))

    buf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref_offset}\n%%EOF\n"
        ).encode("ascii")
    )
    return bytes(buf)
