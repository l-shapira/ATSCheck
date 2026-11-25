"""PDF searchability: classify, OCR image-only PDFs into searchable ones, and verify the result.

Python port of the design in E:\\claude\\litex\\Services\\Ocr (PdfSearchabilityService.cs, PdfOcrService.cs):
  - classify a PDF as native text, OCR text layer, or image only (read-only);
  - for image-only PDFs, keep the original pages untouched and overlay each recognised word as INVISIBLE text
    (text render mode 3) at its position;
  - back that layer with a real embedded TrueType font. A built-in/Standard-14 font carries no /ToUnicode map,
    which silently breaks Ctrl+F and copy/paste in real readers even though a library can still extract the text.
    So the result is verified by checking the font data and the extracted text, not by "no exception thrown";
  - originals are never modified; output goes to a new folder.

Known limitation (same as LitEx): pages with a non-zero /Rotate entry may get misplaced invisible text; they are
reported, not silently accepted.
"""
import io
import os
from dataclasses import dataclass, field
from pathlib import Path

NATIVE, OCR_LAYER, IMAGE_ONLY = "native", "ocr", "image_only"

# Standard Windows fonts only, in LitEx's priority order; the first one present is embedded.
_FONTS = [("Arial", "arial.ttf"), ("Times New Roman", "times.ttf"), ("Calibri", "calibri.ttf"),
          ("Segoe UI", "segoeui.ttf"), ("Verdana", "verdana.ttf"), ("Tahoma", "tahoma.ttf"),
          ("Courier New", "cour.ttf"), ("Georgia", "georgia.ttf"), ("Consolas", "consola.ttf")]
MISSING_FONT_ERROR = ("No standard Windows font was found to encode searchable text (needs one of: "
                      + ", ".join(n for n, _ in _FONTS) + "). Check the Windows font installation.")


@dataclass
class Searchability:
    path: str
    status: str                 # native | ocr | image_only
    pages: int = 0
    error: str = ""


@dataclass
class OcrResult:
    source: str
    output: str = ""
    original: str = ""
    final: str = ""
    ocred: bool = False
    words: int = 0
    warnings: list = field(default_factory=list)
    error: str = ""


def _page_has_visible_text(page) -> tuple:
    """(any text operator, any VISIBLE text operator) from the page content stream, tracking `Tr` render mode."""
    from pypdf.generic import ContentStream
    contents = page.get_contents()
    if contents is None:
        return False, False
    any_text = visible = False
    mode = 0
    for operands, op in ContentStream(contents, page.pdf).operations:
        if op == b"Tr" and operands:
            mode = int(operands[0])
        elif op in (b"Tj", b"TJ", b"'", b'"'):
            any_text = True
            if mode != 3:                 # 3 = invisible (what OCR layers use)
                visible = True
    return any_text, visible


def classify(pdf_path: str) -> Searchability:
    """Read-only. Image-only if there is no text anywhere; OCR layer if every text run is invisible."""
    try:
        from pypdf import PdfReader
        import pdfplumber
        reader = PdfReader(pdf_path)
        any_text = visible = False
        for pg in reader.pages:
            a, v = _page_has_visible_text(pg)
            any_text, visible = any_text or a, visible or v
        if not any_text:                  # text may sit in form XObjects; ask the extractor as well
            with pdfplumber.open(pdf_path) as pdf:
                if any(p.chars for p in pdf.pages):
                    any_text = visible = True
        status = IMAGE_ONLY if not any_text else NATIVE if visible else OCR_LAYER
        return Searchability(pdf_path, status, len(reader.pages))
    except Exception as e:  # corrupt PDF: report per file, never abort a batch
        return Searchability(pdf_path, IMAGE_ONLY, 0, str(e))


def _resolve_font():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    for _name, fname in _FONTS:
        f = fonts_dir / fname
        if f.is_file():
            try:
                pdfmetrics.registerFont(TTFont("AtsOcr", str(f)))
                return "AtsOcr"
            except Exception:
                continue
    return ""


def _words(img):
    """[(text, x1, y1, x2, y2)] in pixels, via Tesseract."""
    import pytesseract
    from .ocr import tesseract_path
    exe = tesseract_path()
    if not exe:
        raise RuntimeError("Tesseract not found; set TESSERACT_CMD in .env")
    pytesseract.pytesseract.tesseract_cmd = exe
    d = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
    out = []
    for i, t in enumerate(d["text"]):
        t = t.strip()
        if t and float(d["conf"][i]) >= 0:
            out.append((t, d["left"][i], d["top"][i], d["left"][i] + d["width"][i], d["top"][i] + d["height"][i]))
    return out


def _overlay(page_w, page_h, words, scale_x, scale_y, font):
    from reportlab.pdfgen import canvas
    from reportlab.pdfbase import pdfmetrics
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=(page_w, page_h))
    for text, x1, y1, x2, y2 in words:
        size = max((y2 - y1) * scale_y, 1.0)
        natural = pdfmetrics.stringWidth(text, font, size) or 1.0
        t = c.beginText()
        t.setTextRenderMode(3)                                    # invisible
        t.setFont(font, size)
        t.setHorizScale(max(20, min(400, 100 * (x2 - x1) * scale_x / natural)))  # selection box matches the scan
        t.setTextOrigin(x1 * scale_x, page_h - y2 * scale_y)      # pixel space is top-left, PDF is bottom-left
        t.textOut(text)
        c.drawText(t)
    c.showPage()
    c.save()
    buf.seek(0)
    return buf


def ocr_to_searchable(src: str, dst: str, dpi: int = 300) -> OcrResult:
    """Write a searchable copy of an image-only PDF to dst; the source file is never touched."""
    from pypdf import PdfReader, PdfWriter
    import pypdfium2 as pdfium
    res = OcrResult(source=src, output=dst)
    font = _resolve_font()
    if not font:
        res.error = MISSING_FONT_ERROR
        return res
    reader, writer = PdfReader(src), PdfWriter()
    doc = pdfium.PdfDocument(src)
    for i, pg in enumerate(reader.pages):
        img = doc[i].render(scale=dpi / 72).to_pil()
        w, h = float(pg.mediabox.width), float(pg.mediabox.height)
        if int(pg.get("/Rotate", 0) or 0) % 360:
            res.warnings.append(f"page {i + 1} has /Rotate: invisible text may be misplaced")
        words = _words(img)
        res.words += len(words)
        from pypdf import PdfReader as _R
        overlay = _R(_overlay(w, h, words, w / img.width, h / img.height, font)).pages[0]
        pg.merge_page(overlay)            # original page content stays byte-for-byte under the text layer
        writer.add_page(pg)
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "wb") as f:
        writer.write(f)
    res.ocred = True
    return res


_STD_ENC = {"/WinAnsiEncoding", "/MacRomanEncoding", "/StandardEncoding", "/MacExpertEncoding"}


def font_maps_to_unicode(f) -> bool:
    """A font is searchable if it has a /ToUnicode map, or is a SIMPLE font (TrueType/Type1) with a standard named
    encoding (glyph names map to Unicode). Composite (Type0/CID) fonts and unencoded simple fonts need /ToUnicode:
    that is the failure LitEx hit with Standard-14 Helvetica."""
    if "/ToUnicode" in f:
        return True
    if f.get("/Subtype") not in ("/TrueType", "/Type1"):
        return False
    enc = f.get("/Encoding")
    if enc is None:
        return False
    enc = enc.get_object() if hasattr(enc, "get_object") else enc
    if isinstance(enc, str):
        return enc in _STD_ENC
    return str(enc.get("/BaseEncoding", "")) in _STD_ENC


def has_tounicode(pdf_path: str) -> bool:
    """True if every font that draws text maps its codes to Unicode (what makes search and copy work)."""
    from pypdf import PdfReader
    seen = False
    for pg in PdfReader(pdf_path).pages:
        fonts = (pg.get("/Resources") or {}).get("/Font") or {}
        for ref in fonts.values():
            seen = True
            if not font_maps_to_unicode(ref.get_object()):
                return False
    return seen


def verify(pdf_path: str, expect_words: int = 1) -> tuple:
    """(ok, problems) for a PDF that must be searchable: classification, font map, and extractable text."""
    import pdfplumber
    problems = []
    s = classify(pdf_path)
    if s.status == IMAGE_ONLY:
        problems.append("no text layer (image only)")
    if s.status != IMAGE_ONLY and not has_tounicode(pdf_path):
        problems.append("a font has no Unicode mapping (/ToUnicode or standard encoding): Ctrl+F / copy may fail in real readers")
    with pdfplumber.open(pdf_path) as pdf:
        text = " ".join((p.extract_text() or "") for p in pdf.pages)
    if len(text.split()) < expect_words:
        problems.append("extracted text is empty or too short")
    problems += text_defects(text)
    return (not problems), problems


_LIGATURES = "ﬀﬁﬂﬃﬄﬅﬆ"


def text_defects(text: str) -> list:
    """Extraction problems that make a PDF unsearchable even though it has a text layer."""
    out = []
    words = text.split()
    if words:
        single = sum(len(w) == 1 and w.isalpha() for w in words)
        if single / len(words) > 0.25:
            out.append("extracted text is spaced out letter by letter (broken font encoding)")
        if sum(c in ("�", "\x00") for c in text) > 0:
            out.append("extracted text contains replacement/NULL characters (font cannot be decoded)")
        if any(c in _LIGATURES for c in text):
            out.append("ligature code points in extracted text: 'fi'/'fl' will not match keywords")
    return out


def make_searchable(path: str, out_dir: str = "") -> OcrResult:
    """Classify; OCR only if image-only; verify the final file. Originals are never modified."""
    cls = classify(path)
    res = OcrResult(source=path, original=cls.status, final=cls.status)
    if cls.error:
        res.error = cls.error
        return res
    if cls.status != IMAGE_ONLY:
        ok, problems = verify(path)
        res.warnings += problems
        return res
    dst = str(Path(out_dir or Path(path).parent / "AtsSearchable") / Path(path).name)
    r = ocr_to_searchable(path, dst)
    r.original = IMAGE_ONLY
    if r.error:
        return r
    ok, problems = verify(dst, expect_words=max(1, r.words // 2))
    r.final = classify(dst).status
    r.warnings += problems
    if r.final == IMAGE_ONLY:
        r.error = "OCR finished but found no recognizable text; the output is still not searchable."
    elif not ok:
        r.error = "; ".join(problems)
    return r
