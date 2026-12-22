"""Upload validation: size, magic bytes, encryption, page count, pixel cap, SHA-256."""

import hashlib
import io
from dataclasses import dataclass

from app.core.errors import AppError, ErrorCode

PDF_MAGIC = b"%PDF-"
JPEG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

ALLOWED_MIME_TYPES = frozenset({"application/pdf", "image/jpeg", "image/png"})
MAX_IMAGE_PIXELS = 40_000_000  # ~6300x6300 decompression bomb protection


@dataclass(frozen=True)
class ValidatedUpload:
    mime_type: str
    size_bytes: int
    page_count: int
    sha256: str
    safe_name: str


def detect_mime_from_magic(data: bytes) -> str | None:
    if data.startswith(PDF_MAGIC):
        return "application/pdf"
    if data.startswith(JPEG_MAGIC):
        return "image/jpeg"
    if data.startswith(PNG_MAGIC):
        return "image/png"
    return None


def sanitise_filename(name: str | None) -> str:
    if not name:
        return "document"
    cleaned = name.replace("\\", "/").rsplit("/", 1)[-1].strip()
    cleaned = "".join(ch for ch in cleaned if ch.isprintable())
    return cleaned[:200] or "document"


def _inspect_pdf(data: bytes, max_pages: int) -> int:
    try:
        import pypdfium2 as pdfium
    except ImportError as exc:  # pragma: no cover
        raise AppError(ErrorCode.INTERNAL, "PDF inspection library is unavailable.") from exc

    try:
        pdf = pdfium.PdfDocument(data)
    except Exception as exc:
        msg = str(exc).lower()
        if "password" in msg or "encrypt" in msg:
            raise AppError(
                ErrorCode.FILE_ENCRYPTED, "Password-protected PDFs are not supported."
            ) from exc
        raise AppError(ErrorCode.INVALID_FILE_TYPE, "PDF file is corrupt or unreadable.") from exc

    try:
        page_count = len(pdf)
    finally:
        pdf.close()

    if page_count < 1:
        raise AppError(ErrorCode.INVALID_FILE_TYPE, "PDF contains no pages.")
    if page_count > max_pages:
        raise AppError(
            ErrorCode.TOO_MANY_PAGES,
            f"Document has {page_count} pages; maximum allowed is {max_pages}.",
        )
    return page_count


def _inspect_image(data: bytes) -> int:
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as img:
            width, height = img.size
            if width * height > MAX_IMAGE_PIXELS:
                raise AppError(ErrorCode.INVALID_FILE_TYPE, "Image resolution exceeds limit.")
            img.verify()
    except AppError:
        raise
    except Image.DecompressionBombError as exc:
        raise AppError(ErrorCode.INVALID_FILE_TYPE, "Image exceeds pixel safety limit.") from exc
    except Exception as exc:
        raise AppError(ErrorCode.INVALID_FILE_TYPE, "Image file is corrupt or unreadable.") from exc
    return 1


def validate_upload(
    *,
    data: bytes,
    filename: str | None,
    max_file_mb: int,
    max_pages: int,
) -> ValidatedUpload:
    size_bytes = len(data)
    if size_bytes == 0:
        raise AppError(ErrorCode.INVALID_FILE_TYPE, "Uploaded file is empty.")
    max_bytes = max_file_mb * 1024 * 1024
    if size_bytes > max_bytes:
        raise AppError(
            ErrorCode.FILE_TOO_LARGE,
            f"File exceeds the {max_file_mb} MB limit.",
        )

    mime_type = detect_mime_from_magic(data)
    if mime_type is None or mime_type not in ALLOWED_MIME_TYPES:
        raise AppError(
            ErrorCode.INVALID_FILE_TYPE,
            "Only PDF, JPG, and PNG files are accepted.",
        )

    if mime_type == "application/pdf":
        page_count = _inspect_pdf(data, max_pages=max_pages)
    else:
        page_count = _inspect_image(data)

    return ValidatedUpload(
        mime_type=mime_type,
        size_bytes=size_bytes,
        page_count=page_count,
        sha256=hashlib.sha256(data).hexdigest(),
        safe_name=sanitise_filename(filename),
    )
