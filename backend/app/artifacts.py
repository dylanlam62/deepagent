"""Build downloadable artifacts (HTML, Word) from draft text for Form 8 / business-case flows."""

from __future__ import annotations

import base64
import html
import re
from io import BytesIO


def _plain_paragraphs(body: str) -> list[str]:
    text = body.replace("\r\n", "\n").strip()
    if not text:
        return []
    chunks = re.split(r"\n{2,}", text)
    return [c.strip() for c in chunks if c.strip()]


def build_form8_html_document(title: str, body_markdownish: str) -> str:
    """Semantic HTML page; body is treated as plain text with paragraph breaks."""
    paras = _plain_paragraphs(body_markdownish)
    inner = ""
    for p in paras:
        inner += f"<p>{html.escape(p)}</p>\n"
    safe_title = html.escape(title)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<title>{safe_title}</title>
<style>
body {{ font-family: system-ui, sans-serif; max-width: 720px; margin: 2rem auto; line-height: 1.5; color: #1a2332; }}
h1 {{ font-size: 1.35rem; border-bottom: 1px solid #dce6f4; padding-bottom: 0.5rem; }}
p {{ margin: 0.75rem 0; white-space: pre-wrap; }}
</style>
</head>
<body>
<h1>{safe_title}</h1>
{inner}
</body>
</html>
"""


def build_form8_docx_bytes(title: str, body_markdownish: str) -> bytes:
    from docx import Document

    doc = Document()
    doc.add_heading(title, level=0)
    for para in _plain_paragraphs(body_markdownish):
        doc.add_paragraph(para)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def base64_payload(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")
