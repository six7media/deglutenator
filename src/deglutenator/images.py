"""Makes an uploaded photo safe and small enough to send. Nothing is written to disk."""

import base64
import io
import warnings

from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 12 * 1024 * 1024
MAX_PIXELS = 60_000_000
MAX_SIDE = 2048


class BadPhoto(Exception):
    pass


def to_data_url(raw: bytes) -> str:
    """Re-encode the photo as a JPEG, which also drops its location and other hidden details."""
    if not raw:
        raise BadPhoto("Choose a photo first.")
    if len(raw) > MAX_BYTES:
        raise BadPhoto("That photo is over 12 MB. Try a smaller one.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw), formats=("JPEG", "PNG", "WEBP")) as opened:
                if opened.width * opened.height > MAX_PIXELS:
                    raise BadPhoto("That photo is too large. Try a smaller one.")
                photo = ImageOps.exif_transpose(opened).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Warning) as error:
        raise BadPhoto("That file isn't a photo I can read. Use a JPEG, PNG or WebP.") from error
    photo.thumbnail((MAX_SIDE, MAX_SIDE))
    out = io.BytesIO()
    photo.save(out, "JPEG", quality=88)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()
