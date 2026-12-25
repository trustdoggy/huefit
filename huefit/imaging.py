"""Image preparation for HueFit (privacy-friendly re-encoding, size limits)."""

from __future__ import annotations

import io

from PIL import Image, ImageOps

MAX_UPLOAD_BYTES = 12 * 1024 * 1024  # what we accept from the browser
MAX_CLOTHSY_BYTES = 4 * 1024 * 1024  # Clothsy hard limit
MAX_SIDE = 1600  # recommended long side


class ImageError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def prepare_photo(data: bytes) -> bytes:
    """Validate a shopper photo and return a clean JPEG (EXIF stripped, <=4 MB).

    Raises ImageError(UNSUPPORTED_IMAGE / IMAGE_TOO_LARGE) when unusable.
    """
    if not data:
        raise ImageError("EMPTY_FILE", "No image was received.")
    try:
        img = Image.open(io.BytesIO(data))
        fmt = (img.format or "").upper()
        if fmt not in ("JPEG", "PNG", "WEBP"):
            raise ImageError("UNSUPPORTED_IMAGE", "Please use a JPEG or PNG photo.")
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "LA", "P"):
            # flatten transparency onto white so PNGs with alpha stay clean
            rgba = img.convert("RGBA")
            bg = Image.new("RGB", rgba.size, (255, 255, 255))
            bg.paste(rgba, mask=rgba.split()[-1])
            img = bg
        else:
            img = img.convert("RGB")
    except ImageError:
        raise
    except Exception as exc:  # noqa: BLE001 - PIL raises many types
        raise ImageError("UNSUPPORTED_IMAGE", "This file could not be read as an image.") from exc

    long_side = max(img.size)
    if long_side > MAX_SIDE:
        ratio = MAX_SIDE / long_side
        img = img.resize(
            (max(1, round(img.width * ratio)), max(1, round(img.height * ratio))),
            Image.LANCZOS,
        )

    buf = io.BytesIO()
    # Re-encoding from raw pixels drops EXIF / GPS metadata entirely.
    img.save(buf, format="JPEG", quality=88, optimize=True)
    out = buf.getvalue()

    if len(out) > MAX_CLOTHSY_BYTES:
        # Step quality/size down once more if a very complex image is still too big
        inner = Image.open(io.BytesIO(out))
        inner.thumbnail((1200, 1200), Image.LANCZOS)
        buf = io.BytesIO()
        inner.save(buf, format="JPEG", quality=76, optimize=True)
        out = buf.getvalue()
    if len(out) > MAX_CLOTHSY_BYTES:
        raise ImageError("IMAGE_TOO_LARGE", "The photo is too large. Please use a smaller image.")
    return out


def open_image(data: bytes) -> Image.Image:
    return Image.open(io.BytesIO(data)).convert("RGB")
