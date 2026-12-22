"""PDF text layer extraction per page using pdfplumber."""

import io
from dataclasses import dataclass, field
from typing import Any

MIN_NON_SPACE_CHARS = 50
MAX_UNREADABLE_RATIO = 0.20


@dataclass(frozen=True)
class PageText:
    page_number: int
    text: str
    words: list[dict[str, Any]] = field(default_factory=list)
    needs_ocr: bool = False


def needs_ocr_check(text: str) -> bool:
    non_space = [ch for ch in text if not ch.isspace()]
    if len(non_space) < MIN_NON_SPACE_CHARS:
        return True
    unreadable = sum(
        1 for ch in non_space if ch == "\ufffd" or (ord(ch) < 32 and ch not in "\t\n\r")
    )
    return (unreadable / len(non_space)) > MAX_UNREADABLE_RATIO


def extract_pdf_text(data: bytes) -> list[PageText]:
    import pdfplumber

    pages: list[PageText] = []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        for idx, page in enumerate(pdf.pages, start=1):
            raw_text = page.extract_text() or ""
            raw_words = page.extract_words() or []
            words = [
                {
                    "text": w.get("text", ""),
                    "x0": float(w.get("x0", 0)),
                    "top": float(w.get("top", 0)),
                    "x1": float(w.get("x1", 0)),
                    "bottom": float(w.get("bottom", 0)),
                }
                for w in raw_words
            ]
            pages.append(
                PageText(
                    page_number=idx,
                    text=raw_text,
                    words=words,
                    needs_ocr=needs_ocr_check(raw_text),
                )
            )
    return pages
