"""OCR interface with PaddleOCR implementation and fake version for tests."""

import io
from dataclasses import dataclass
from typing import Any, Protocol

from PIL import Image


@dataclass(frozen=True)
class OcrResult:
    text: str
    words: list[dict[str, Any]]


class OcrEngine(Protocol):
    def extract(self, png_bytes: bytes) -> OcrResult: ...


class FakeOcrEngine:
    def __init__(self, canned_text: str = "") -> None:
        self._canned_text = canned_text

    def extract(self, png_bytes: bytes) -> OcrResult:
        return OcrResult(text=self._canned_text, words=[])


class VisionOcrEngine:
    """Defer OCR to the vision model, which receives the page image directly."""

    def extract(self, png_bytes: bytes) -> OcrResult:
        return OcrResult(text="", words=[])


class PaddleOcrEngine:
    """Lazy-loading PaddleOCR engine (optional dependency)."""

    def __init__(self) -> None:
        self._ocr: Any = None

    def _get_engine(self) -> Any:
        if self._ocr is None:
            from paddleocr import PaddleOCR

            self._ocr = PaddleOCR(use_angle_cls=True, lang="en")
        return self._ocr

    def extract(self, png_bytes: bytes) -> OcrResult:
        import numpy as np

        img = Image.open(io.BytesIO(png_bytes)).convert("RGB")
        arr = np.array(img)
        engine = self._get_engine()
        result = engine.ocr(arr, cls=True)
        lines: list[str] = []
        words: list[dict[str, Any]] = []
        for page_res in result or []:
            for entry in page_res or []:
                if not entry or len(entry) < 2:
                    continue
                box, (text, conf) = entry[0], entry[1]
                lines.append(str(text))
                xs = [pt[0] for pt in box]
                ys = [pt[1] for pt in box]
                words.append(
                    {
                        "text": str(text),
                        "x0": float(min(xs)),
                        "top": float(min(ys)),
                        "x1": float(max(xs)),
                        "bottom": float(max(ys)),
                        "confidence": float(conf),
                    }
                )
        return OcrResult(text="\n".join(lines), words=words)
