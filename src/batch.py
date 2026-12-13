from pathlib import Path
from io import BytesIO
from hashlib import sha256
from time import sleep

import pymupdf
from PIL import Image
from src.duplicates import file_fingerprint, duplicate_reason

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 10
MAX_PIXELS = 25_000_000


def prepare_document(name, data):
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Empty file or file exceeds 10 MB.")

    suffix = Path(name).suffix.lower()

    if suffix == ".pdf":
        with pymupdf.open(stream=data, filetype="pdf") as pdf:
            if pdf.needs_pass:
                raise ValueError("Password-protected PDF.")
            if not 1 <= len(pdf) <= MAX_PAGES:
                raise ValueError("PDF must contain 1-10 pages.")
        return "application/pdf"

    formats = {
        ".jpg": ("JPEG", "image/jpeg"),
        ".jpeg": ("JPEG", "image/jpeg"),
        ".png": ("PNG", "image/png")
    }
    if suffix not in formats:
        raise ValueError("Only JPG, JPEG, PNG and PDF are supported.")

    expected, mime = formats[suffix]
    with Image.open(BytesIO(data)) as image:
        if image.format != expected:
            raise ValueError("Image format does not match file extension.")
        if image.width * image.height > MAX_PIXELS:
            raise ValueError("Image exceeds 25 megapixels.")
        image.verify()
    return mime


def image_content_fingerprint(data, mime):
    try:
        if mime == "application/pdf":
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                if len(doc) != 1:
                    return None
                page = doc[0]
                images = page.get_image_info(xrefs=True)
                if (
                    len(images) != 1 or page.rotation
                    or page.get_text().strip() or page.get_drawings()
                    or page.first_annot or page.first_widget
                ):
                    return None
                info = images[0]
                if not info["xref"]:
                    return None
                if any(abs(a-b) > 1 for a,b in zip(info["bbox"], page.rect)):
                    return None
                # Skip transformed or masked images conservatively.
                a,b,c,d,e,f = info["transform"]
                if a <= 0 or d <= 0 or abs(b) > 0.01 or abs(c) > 0.01:
                    return None
                embedded = doc.extract_image(info["xref"])
                if embedded.get("smask"):
                    return None
                data = embedded["image"]

        with Image.open(BytesIO(data)) as image:
            if image.width * image.height > MAX_PIXELS:
                return None
            rgba = image.convert("RGBA")
            background = Image.new("RGBA", rgba.size, "white")
            background.alpha_composite(rgba)
            rgb = background.convert("RGB")
            dimensions = f"{rgb.width}x{rgb.height}:".encode()
            return sha256(dimensions + rgb.tobytes()).hexdigest()
    except Exception:
        return None


def _api_status(exc):
    # The SDK exposes an HTTP status code on APIError subclasses.
    # Never expose raw API messages, keys, request bodies or receipt text.
    if type(exc).__name__ not in {"APIError", "ServerError", "ClientError"}:
        return None
    try:
        return int(getattr(exc, "code", None))
    except (TypeError, ValueError):
        return None


def _extract_with_retry(extractor, data, mime):
    # One additional application-level attempt; the SDK may itself retry.
    try:
        return extractor(data, mime)
    except Exception as exc:
        if _api_status(exc) not in {408, 429, 500, 502, 503, 504}:
            raise
        sleep(2)
        return extractor(data, mime)


def _processing_error(exc):
    code = _api_status(exc)
    if code in {500, 502, 503, 504}:
        return f"AI service error (HTTP {code}). Please retry this document later."
    if code == 429:
        return "AI service rate limit or quota (HTTP 429). Check quota or retry later."
    if code == 408:
        return "AI request timed out (HTTP 408). Please retry this document."
    if code is not None:
        return f"AI request failed (HTTP {code}). Check API configuration or document support."
    return f"Processing failed: {type(exc).__name__}"


def process_batch(files, extractor=None):
    if extractor is None:
        from src.receipt_extractor import extract_receipt
        extractor = extract_receipt

    results = []
    seen = {}

    for name, data in files:
        record = {
            "source": name,
            "file_hash": "",
            "image_hash": None,
            "receipt": None,
            "duplicates": [],
            "error": None
        }

        try:
            mime = prepare_document(name, data)
        except Exception as exc:
            record["error"] = str(exc) if isinstance(exc, ValueError) else f"Document rejected: {type(exc).__name__}"
            results.append(record)
            continue

        fingerprint = file_fingerprint(data)
        record["file_hash"] = fingerprint
        record["image_hash"] = image_content_fingerprint(data, mime)

        try:
            if fingerprint in seen:
                record["receipt"] = seen[fingerprint].model_copy(deep=True)
            else:
                record["receipt"] = _extract_with_retry(extractor, data, mime)

            for previous in results:
                if previous["receipt"] is None:
                    continue

                reason = duplicate_reason(
                    record["receipt"], previous["receipt"],
                    fingerprint, previous["file_hash"]
                )

                if (
                    not reason and record["image_hash"]
                    and record["image_hash"] == previous["image_hash"]
                ):
                    reason = "Possible duplicate: identical image pixels."

                if reason:
                    record["duplicates"].append(f"{previous['source']}: {reason}")

            seen.setdefault(fingerprint, record["receipt"])

        except Exception as exc:
            record["receipt"] = None
            record["error"] = _processing_error(exc)

        results.append(record)

    return results
