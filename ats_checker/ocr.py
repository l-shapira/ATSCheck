"""OCR fallback for scanned resumes. Locates an existing Tesseract install (no PATH change needed)."""
import os
import shutil
from pathlib import Path

_CANDIDATES = [r"E:\Program Files\Tesseract-OCR\tesseract.exe", r"C:\Program Files\Tesseract-OCR\tesseract.exe"]


def tesseract_path() -> str:
    found = os.environ.get("TESSERACT_CMD") or shutil.which("tesseract")
    return found or next((c for c in _CANDIDATES if Path(c).is_file()), "")


def ocr_pil(img) -> str:
    import pytesseract
    exe = tesseract_path()
    if not exe:
        raise SystemExit("Tesseract not found; set TESSERACT_CMD in .env")
    pytesseract.pytesseract.tesseract_cmd = exe
    return pytesseract.image_to_string(img)


def ocr_image(path: str) -> str:
    from PIL import Image
    return ocr_pil(Image.open(path))
