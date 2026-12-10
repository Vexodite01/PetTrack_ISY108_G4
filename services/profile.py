"""Validate and normalize profile photos before placing them in PostgreSQL."""
from io import BytesIO

from PIL import Image, ImageOps, UnidentifiedImageError

from .common import ValidationError

MAX_UPLOAD_BYTES = 768 * 1024
MAX_EDGE = 2048
AVATAR_EDGE = 256
FORMATS = ("JPEG", "PNG", "WEBP")


def normalize_photo(upload):
    if not upload:
        raise ValidationError("Choose a profile picture.")
    data = upload.stream.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValidationError("Choose an image under 768 KB.")
    try:
        with Image.open(BytesIO(data), formats=FORMATS) as image:
            if max(image.size) > MAX_EDGE:
                raise ValidationError("Choose an image up to 2048 × 2048 pixels.")
            if getattr(image, "is_animated", False):
                raise ValidationError("Choose a still JPG, PNG or WebP image.")
            image.verify()
        with Image.open(BytesIO(data), formats=FORMATS) as image:
            image = ImageOps.exif_transpose(image)
            image.thumbnail((AVATAR_EDGE, AVATAR_EDGE))
            rgba = image.convert("RGBA")
            canvas = Image.new("RGB", rgba.size, "white")
            canvas.paste(rgba, mask=rgba.getchannel("A"))
            result = BytesIO()
            canvas.save(result, "JPEG", quality=88)
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, TypeError, Image.DecompressionBombError) as exc:
        raise ValidationError("Choose a valid JPG, PNG or WebP image.") from exc
    return result.getvalue()
