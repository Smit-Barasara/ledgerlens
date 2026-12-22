"""Render PDF or image uploads to PNG bytes, longest side at most 2000 px."""

import io

from PIL import Image, ImageOps

MAX_LONG_SIDE_PX = 2000


def _resize_to_png(img: Image.Image, max_side: int = MAX_LONG_SIDE_PX) -> bytes:
    img = ImageOps.exif_transpose(img).convert("RGB")
    width, height = img.size
    longest = max(width, height)
    if longest > max_side:
        scale = max_side / longest
        img = img.resize(
            (max(1, int(width * scale)), max(1, int(height * scale))), Image.Resampling.LANCZOS
        )
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def render_pages_to_png(
    data: bytes, mime_type: str, max_side: int = MAX_LONG_SIDE_PX
) -> list[bytes]:
    if mime_type == "application/pdf":
        import pypdfium2 as pdfium

        pdf = pdfium.PdfDocument(data)
        try:
            rendered: list[bytes] = []
            for idx in range(len(pdf)):
                page = pdf[idx]
                w_pt, h_pt = page.get_size()
                longest_pt = max(w_pt, h_pt, 1.0)
                scale = min(max_side / longest_pt, 3.0)
                bitmap = page.render(scale=scale)
                pil_img = bitmap.to_pil()
                rendered.append(_resize_to_png(pil_img, max_side=max_side))
            return rendered
        finally:
            pdf.close()

    with Image.open(io.BytesIO(data)) as img:
        return [_resize_to_png(img, max_side=max_side)]
