"""从 PDF 取出纯文字，并记录每一页在全文中的起始位置，报告里据此标出问题所在页码。"""
from __future__ import annotations

import io

from pypdf import PdfReader


def pdf_text(data: bytes) -> tuple[str, list[int]]:
    reader = PdfReader(io.BytesIO(data))
    parts, offsets, pos = [], [], 0
    for page in reader.pages:
        try:
            text = (page.extract_text() or "").strip()
        except Exception:
            text = ""
        offsets.append(pos)
        parts.append(text)
        pos += len(text) + 2  # 页与页之间用两个换行连接
    return "\n\n".join(parts), offsets
