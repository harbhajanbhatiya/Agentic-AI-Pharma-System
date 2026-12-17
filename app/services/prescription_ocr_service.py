import logging
import os
from tempfile import TemporaryDirectory
from app.services.medicine_recognition_service import recognize_medicine
"""Optional pharmacist-only OCR preparation. Recognition output is always unverified."""

import csv
from io import StringIO
from pathlib import Path
import re
import subprocess
from threading import BoundedSemaphore


from PIL import Image, ImageOps, UnidentifiedImageError

from app.config import PRESCRIPTION_OCR_BINARY, PRESCRIPTION_OCR_TIMEOUT

_slot = BoundedSemaphore(1)
LABELLED_FIELD = re.compile(
    r"^(patient(?: name)?|doctor(?: name)?|prescription date|medicine|strength|"
    r"dosage instructions|duration|registration(?: number)?)\s*:\s*(.+)$",
    re.IGNORECASE,
)


def prepare_image(source, directory):
    if os.getenv("PRESCRIPTION_OCR_PREPROCESS", "true").lower() != "true":
        return source, []
    with Image.open(source) as loaded:
        image = ImageOps.exif_transpose(loaded)
        changes = ["exif_orientation"] if loaded.getexif().get(274, 1) != 1 else []
        try:
            import cv2
            import numpy as np
        except ImportError:
            pass
        else:
            image = ImageOps.grayscale(image)
            longest = max(image.size)
            if longest < 1100:
                scale = min(2, 1600 / longest)
                image = image.resize(tuple(max(1, round(edge * scale)) for edge in image.size), Image.Resampling.LANCZOS)
                changes.append("upscale")
            gray = np.asarray(image)
            if np.percentile(gray, 95) - np.percentile(gray, 5) < 55:
                image = Image.fromarray(cv2.createCLAHE(clipLimit=2, tileGridSize=(8, 8)).apply(gray))
                changes.append("local_contrast")
        if not changes:
            return source, []
        destination = Path(directory) / "prepared.png"
        image.save(destination)
        return destination, changes


def parse_recognition(tsv):
    lines = {}
    for row in csv.DictReader(StringIO(tsv), delimiter="\t"):
        if row.get("level") != "5" or not row.get("text", "").strip():
            continue
        try:
            score = float(row["conf"])
        except (ValueError, TypeError, KeyError):
            score = -1.0
        group = tuple(row.get(key) for key in ("page_num", "block_num", "par_num", "line_num"))
        coordinates = [row.get(key) for key in ("left", "top", "width", "height")]
        box = [int(value) for value in coordinates] if all(value and value.isdecimal() for value in coordinates) else None
        lines.setdefault(group, []).append((row["text"].strip(), score if 0 <= score <= 100 else None, box))

    result = []
    for words in lines.values():
        text = " ".join(word for word, _, _ in words)
        confidence = min(score for _, score, _ in words) if all(score is not None for _, score, _ in words) else None
        match = LABELLED_FIELD.match(text)
        result.append({
            "text": text,
            "words": [{"text": word, "confidence": score, "bbox": box} for word, score, box in words],
            "confidence": confidence,
            "uncertain": confidence is None or confidence < 75,
            "label": match[1].casefold() if match else None,
            "value": match[2] if match else None,
        })
    return {"status": "UNVERIFIED", "lines": result[:500], "truncated": len(result) > 500}


def extract_prescription_text(file_path, media_type):
    if not PRESCRIPTION_OCR_BINARY:
        raise RuntimeError("Local prescription OCR is disabled.")
    executable = Path(PRESCRIPTION_OCR_BINARY)
    if not executable.is_absolute() or not executable.is_file() or executable.stem.casefold() != "tesseract":
        raise RuntimeError("Local OCR executable is unavailable.")
    if media_type not in {"image/png", "image/jpeg"}:
        raise ValueError("Local OCR supports PNG and JPEG documents. Review PDFs manually.")
    if file_path.stat().st_size > 5 * 1024 * 1024:
        raise ValueError("The image exceeds the OCR size limit.")
    try:
        with Image.open(file_path) as image:
            if image.format not in {"PNG", "JPEG"} or image.width * image.height > 12_000_000:
                raise ValueError("Unsupported OCR image format or dimensions.")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as error:
        raise ValueError("The prescription image could not be read safely.") from error
    if not _slot.acquire(blocking=False):
        raise RuntimeError("Another OCR extraction is running. Try again shortly.")
    try:
        psm = os.getenv("PRESCRIPTION_OCR_PSM", "3")
        if psm not in {"3", "4", "6", "11"}:
            raise RuntimeError("Invalid OCR layout configuration.")
        with TemporaryDirectory(prefix="pharmagent-ocr-") as directory:
            prepared, changes = prepare_image(file_path.resolve(), directory)
            completed = subprocess.run(
                [str(executable), str(prepared), "stdout", "-l", "eng", "--psm", psm, "tsv"],
                capture_output=True, timeout=PRESCRIPTION_OCR_TIMEOUT, check=True,
            )
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("Local OCR did not finish successfully.") from None
    finally:
        _slot.release()
    if len(completed.stdout) > 256 * 1024:
        raise RuntimeError("The OCR result exceeds the supported size.")
    result = parse_recognition(completed.stdout.decode("utf-8", errors="replace"))
    result["preprocessing"] = changes
    result["original_text"] = "\n".join(line["text"] for line in result["lines"])
    checked = 0
    for line in result["lines"]:
        candidate = line["value"] if line["label"] == "medicine" else None
        if line["label"] is None:
            printed = re.fullmatch(
                r"([\w -]{3,80}\s+\d+(?:\.\d+)?\s*(?:mg|mcg|ml|g|iu)(?:\s+(?:tablet|capsule|syrup))?)",
                line["text"], re.I,
            )
            candidate = printed[1] if printed else None
        if candidate and len(candidate) <= 200:
            line["medicine_suggestion"] = recognize_medicine(candidate)
            checked += 1
            if checked >= 20:
                break
    logging.getLogger(__name__).info(
        "OCR lines=%s catalogue lookups=%s preprocessing=%s", len(result["lines"]), checked, changes
    )
    return result
