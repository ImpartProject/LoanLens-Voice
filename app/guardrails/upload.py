"""Upload validation: magic bytes, size, page-count, encrypted/active-content PDFs, image bombs, EXIF stripping."""
from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass
from typing import Optional

PDF = b"%PDF-"
PNG = b"\x89PNG\r\n\x1a\n"
JPG = b"\xff\xd8\xff"
WEBP_R, WEBP_W = b"RIFF", b"WEBP"
_ACTIVE = re.compile(rb"/(JavaScript|JS|Launch|EmbeddedFile|OpenAction|RichMedia|XFA)\b")


class UploadRejected(Exception):
    def __init__(self, rule: str, message: str):
        super().__init__(message)
        self.rule, self.message = rule, message


@dataclass
class ValidatedUpload:
    data: bytes
    mime: str
    sha256: str
    filename: str
    pages: int


def sniff(data: bytes) -> Optional[str]:
    if data.startswith(PDF):
        return "application/pdf"
    if data.startswith(PNG):
        return "image/png"
    if data.startswith(JPG):
        return "image/jpeg"
    if data[:4] == WEBP_R and data[8:12] == WEBP_W:
        return "image/webp"
    return None


def safe_name(name: str) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]", "_", (name or "upload").split("/")[-1].split("\\")[-1])[:80]
    return base or "upload"


def validate(data: bytes, filename: str, settings, declared_mime: str = "") -> ValidatedUpload:
    if not data:
        raise UploadRejected("empty_file", "The file is empty.")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise UploadRejected("file_too_large", f"File is larger than {settings.max_upload_mb} MB.")
    mime = sniff(data)
    if not mime:
        raise UploadRejected("unsupported_type", "Only PDF, JPG, PNG or WEBP files are supported.")
    if declared_mime and declared_mime.split(";")[0] not in (mime, "application/octet-stream") and not declared_mime.startswith("image/") == mime.startswith("image/"):
        raise UploadRejected("mime_mismatch", "File type does not match its contents.")
    pages = 1
    if mime == "application/pdf":
        if _ACTIVE.search(data):
            raise UploadRejected("active_content", "PDFs with scripts or embedded files are not accepted.")
        try:
            from pypdf import PdfReader
            r = PdfReader(io.BytesIO(data))
            if r.is_encrypted:
                raise UploadRejected("encrypted_pdf", "Password-protected PDFs are not supported. Please remove the password.")
            pages = len(r.pages)
        except UploadRejected:
            raise
        except Exception:
            raise UploadRejected("corrupt_pdf", "This PDF could not be read.")
        if pages > settings.max_pages:
            raise UploadRejected("too_many_pages", f"Documents longer than {settings.max_pages} pages are not supported.")
    else:
        data = _clean_image(data)
    return ValidatedUpload(data, mime, hashlib.sha256(data).hexdigest(), safe_name(filename), pages)


def _clean_image(data: bytes) -> bytes:
    """Re-encode to drop EXIF/GPS metadata; Pillow's decompression-bomb guard rejects absurd dimensions."""
    try:
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = 40_000_000
        im = Image.open(io.BytesIO(data))
        im.load()
        if max(im.size) > 8000:
            raise UploadRejected("image_too_large", "Image dimensions are too large.")
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        out = io.BytesIO()
        im.save(out, format="JPEG", quality=90)
        return out.getvalue()
    except UploadRejected:
        raise
    except Exception:
        raise UploadRejected("corrupt_image", "This image could not be read.")
