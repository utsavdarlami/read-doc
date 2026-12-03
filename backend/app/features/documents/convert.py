"""Turning an upload into a stored document: PDFs pass through, and PNG, JPEG and WebP images (receipts, scans) become
one-page PDFs, so every document is stored and segmented the same way; docling OCRs their text."""

import io

import pypdfium2
from PIL import Image, ImageOps, UnidentifiedImageError

IMAGE_FORMATS = {"PNG", "JPEG", "WEBP"}
PDF_HEADER_WITHIN = 1024  # where readers look for "%PDF-"
# An image page is never narrower than 72 dpi nor wider than a letter page, so it has a sensible size.
MIN_DPI = 72.0
MAX_PAGE_WIDTH_IN = 8.5
MAX_PIXELS = 64_000_000  # a small file can unpack to gigabytes; phone photos have up to ~50 million pixels


class NotADocument(ValueError):
    """The upload is neither a readable PDF nor a supported image. The message says which."""


def as_pdf(data: bytes) -> tuple[bytes, int]:
    """The upload as PDF bytes, with its page count."""
    if b"%PDF-" not in data[:PDF_HEADER_WITHIN]:
        data = image_to_pdf(data)
    try:
        return data, len(pypdfium2.PdfDocument(data))
    except pypdfium2.PdfiumError as e:
        raise NotADocument(f"not a readable PDF: {e}") from e


def image_to_pdf(data: bytes) -> bytes:
    """A one-page PDF of a PNG, JPEG or WebP. Photos are turned upright and transparency goes white."""
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.format not in IMAGE_FORMATS:
                raise NotADocument(f"not a PDF or a PNG, JPEG or WebP image (got {im.format})")
            if im.width * im.height > MAX_PIXELS:  # known from the header, before anything is unpacked
                raise NotADocument(f"the image is too large ({im.width} × {im.height} pixels)")
            page = _flattened(ImageOps.exif_transpose(im))
            buf = io.BytesIO()
            page.save(buf, "PDF", resolution=max(MIN_DPI, page.width / MAX_PAGE_WIDTH_IN))
            return buf.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as e:
        raise NotADocument("not a readable PDF or image") from e


def _flattened(im: Image.Image) -> Image.Image:
    """`im` as RGB, with any transparency on white."""
    if im.mode in ("RGBA", "LA", "P"):
        im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im.convert("RGBA"))
    return im.convert("RGB")
