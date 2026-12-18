"""Photo checks done before a picture goes anywhere."""

from __future__ import annotations

MAX_PHOTO_BYTES = 4 * 1024 * 1024


class BadPhotoError(ValueError):
    pass


def strip_jpeg_metadata(data: bytes) -> bytes:
    """A copy without EXIF (location, device, time), XMP, comments or trailing data.

    Only JPEG is accepted; the app converts other formats before uploading.
    """
    if len(data) > MAX_PHOTO_BYTES:
        raise BadPhotoError("photo is too large")
    if not data.startswith(b"\xff\xd8"):
        raise BadPhotoError("not a JPEG photo")
    kept = bytearray(b"\xff\xd8")
    at = 2
    while at + 4 <= len(data) and data[at] == 0xFF:
        marker = data[at + 1]
        length = int.from_bytes(data[at + 2 : at + 4], "big")
        if length < 2 or at + 2 + length > len(data):
            break
        if marker == 0xDA:  # start of the picture itself
            end = data.find(b"\xff\xd9", at + 2 + length)
            if end < 0:
                break
            return bytes(kept + data[at : end + 2])
        # APP1-APP13, APP15 and comments carry metadata. APP0 and APP14 affect colour.
        if not (0xE1 <= marker <= 0xED or marker in (0xEF, 0xFE)):
            kept += data[at : at + 2 + length]
        at += 2 + length
    raise BadPhotoError("damaged JPEG photo")
