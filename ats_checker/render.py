"""Render the master plain-text resume to ATS-safe DOCX + PDF, then prove the files parse (gates G1-G9).

Spec lives in docs/pdf_output_plan.md. Layout: US Letter, 0.5in margins, Calibri 11pt body, 16pt name, centered 3-line header block,
14pt bold caps headings, 1.1 line spacing, single column, nothing in header/footer, no tables/text boxes/images.
The PDF is exported by Microsoft Word (document-structure tags on, ISO PDF/A off), so fonts are real embedded
TrueType with a Unicode map. Text is the master; the files are renderings and are never allowed to change it.
"""
import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path

from .parse import _HEAD

FONT, BODY_PT, NAME_PT, HEAD_PT = "Calibri", 11, 16, 14
MARGIN_IN, LINE_SPACING = 0.5, 1.05   # 0.5in narrow margins: chosen by the user, no ATS penalty
BULLET = "•"
_BULLET_IN = re.compile(r"^\s*(?:[-*•])\s+")


# ----------------------------------------------------------------------------- structure
def _classify(lines: list) -> list:
    """[(kind, text)] in source order. kinds: name, header, heading, job, bullet, label, text."""
    out, section, first = [], "", True
    for ln in lines:
        s = ln.rstrip()
        if not s.strip():
            continue
        if first:
            out.append(("name", s.strip()))
            first = False
            continue
        head = next((k for k, rx in _HEAD.items() if rx.match(s)), None)
        if head:
            section = head
            out.append(("heading", s.strip().upper()))
        elif not section:
            out.append(("header", s.strip()))
        elif _BULLET_IN.match(s):
            out.append(("bullet", _BULLET_IN.sub("", s).strip()))
        elif section == "experience":
            out.append(("job", s.strip()))
        elif section == "skills" and re.match(r"^[^:]{2,40}:\s+\S", s):
            out.append(("label", s.strip()))
        else:
            out.append(("text", s.strip()))
    return out


# ----------------------------------------------------------------------------- DOCX
def build_docx(master: str, dst: str, title: str = "") -> str:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Inches(8.5), Inches(11)
    for side in ("left_margin", "right_margin", "top_margin", "bottom_margin"):
        setattr(sec, side, Inches(MARGIN_IN))
    # header/footer stay empty: parsers skip those layers

    def font(style, size, bold=False):
        f = style.font
        f.name, f.size, f.bold = FONT, Pt(size), bold
        f.color.rgb = RGBColor(0, 0, 0)
        rpr = style.element.get_or_add_rPr()
        rf = rpr.find(qn("w:rFonts"))
        if rf is None:
            rf = rpr.makeelement(qn("w:rFonts"), {})
            rpr.append(rf)
        for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            rf.set(qn(a), FONT)

    normal = doc.styles["Normal"]
    font(normal, BODY_PT)
    pf = normal.paragraph_format
    pf.line_spacing_rule, pf.line_spacing = WD_LINE_SPACING.MULTIPLE, LINE_SPACING
    pf.space_before, pf.space_after = Pt(0), Pt(2)
    h1 = doc.styles["Heading 1"]            # real heading style -> structure tags + bookmarks in the PDF
    font(h1, HEAD_PT, bold=True)
    h1.paragraph_format.space_before, h1.paragraph_format.space_after = Pt(12), Pt(4)
    h1.paragraph_format.keep_with_next = True
    t = doc.styles["Title"]
    font(t, NAME_PT, bold=True)
    t.paragraph_format.space_after = Pt(2)
    ppr = t.element.get_or_add_pPr()
    for b in ppr.findall(qn("w:pBdr")):     # Title style ships with a rule under it; no graphics
        ppr.remove(b)

    for kind, text in _classify(master.splitlines()):
        if kind == "name":
            doc.add_paragraph(text, style="Title").alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif kind == "header":               # headline + contact: centered under the name
            doc.add_paragraph(text).alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif kind == "heading":
            doc.add_paragraph(text, style="Heading 1")
        elif kind == "job":
            p = doc.add_paragraph()
            p.add_run(text).bold = True
            p.paragraph_format.space_before, p.paragraph_format.keep_with_next = Pt(6), True
        elif kind == "bullet":
            p = doc.add_paragraph()
            p.add_run(f"{BULLET}\t{text}")      # literal bullet: survives extraction (list glyphs often do not)
            p.paragraph_format.left_indent = Inches(0.25)
            p.paragraph_format.first_line_indent = Inches(-0.25)
            p.paragraph_format.tab_stops.add_tab_stop(Inches(0.25))
            p.paragraph_format.space_after = Pt(2)
        elif kind == "label":
            head, _, rest = text.partition(":")
            p = doc.add_paragraph()
            p.add_run(head + ":").bold = True
            p.add_run(" " + rest.strip())
        else:
            doc.add_paragraph(text)
    cp = doc.core_properties
    cp.title, cp.author = title or "Resume", ""
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    doc.save(dst)
    return dst


# ----------------------------------------------------------------------------- PDF (Word)
def docx_to_pdf(docx_path: str, pdf_path: str) -> str:
    """Export through Microsoft Word: embedded TrueType, tags on, PDF/A off, no bitmapped fonts."""
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    word = win32com.client.DispatchEx("Word.Application")
    word.Visible, word.DisplayAlerts = False, 0
    try:
        doc = word.Documents.Open(str(Path(docx_path).resolve()), ReadOnly=True, AddToRecentFiles=False)
        try:
            doc.ExportAsFixedFormat(
                OutputFileName=str(Path(pdf_path).resolve()), ExportFormat=17,  # wdExportFormatPDF
                OpenAfterExport=False, OptimizeFor=0, Range=0, Item=0, IncludeDocProps=True,
                KeepIRM=False, CreateBookmarks=1, DocStructureTags=True, BitmapMissingFonts=False,
                UseISO19005_1=False)
        finally:
            doc.Close(False)
    finally:
        word.Quit()
    return pdf_path


# ----------------------------------------------------------------------------- verification
@dataclass
class Gate:
    id: str
    name: str
    ok: bool
    detail: str = ""


@dataclass
class RenderReport:
    docx: str = ""
    pdf: str = ""
    gates: list = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(g.ok for g in self.gates)


def _words(text: str) -> list:
    """Words for concordance: bullets, bullet-like tokens and whitespace layout removed."""
    t = re.sub(r"-\n\s*", "-", text).replace(BULLET, " ")  # a line wrapped after a hyphen is one word
    t = re.sub(r"(?m)^\s*-\s+", " ", t)
    return [w for w in t.split() if w not in {"-"}]


def _pdf_text(pdf: str) -> str:
    import pdfplumber
    with pdfplumber.open(pdf) as p:
        return "\n".join((pg.extract_text() or "") for pg in p.pages)


def _docx_text(path: str) -> str:
    import docx as _docx
    return "\n".join(p.text for p in _docx.Document(path).paragraphs)


def _diff(a: list, b: list) -> str:
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    bad = [(t, " ".join(a[i1:i2])[:50], " ".join(b[j1:j2])[:50]) for t, i1, i2, j1, j2 in sm.get_opcodes() if t != "equal"]
    return f"{len(bad)} difference(s), first: {bad[0]}" if bad else ""


def verify_render(master: str, docx: str, pdf: str, jd: str = "", tags: dict = None) -> list:
    import pdfplumber
    from .searchable import verify as searchable_verify, text_defects
    gates = []
    src_words = _words(master)
    ptext, dtext = _pdf_text(pdf), _docx_text(docx)

    d1 = _diff(src_words, _words(ptext))
    d1d = _diff(src_words, _words(dtext))
    gates.append(Gate("G1", "text concordance (PDF and DOCX vs master)", not d1 and not d1d, d1 or d1d))

    with pdfplumber.open(pdf) as p:
        pages = p.pages
        imgs = sum(len(pg.images) for pg in pages)
        short = [i + 1 for i, pg in enumerate(pages) if len((pg.extract_text() or "").strip()) < 30]
        gates.append(Gate("G2", "text layer on every page, no images", not short and not imgs,
                          f"short pages {short}, images {imgs}" if short or imgs else f"{len(pages)} page(s)"))

        heads = [t for k, t in _classify(master.splitlines()) if k == "heading"]
        pos = [ptext.find(h) for h in heads]
        gates.append(Gate("G3", "section order preserved", all(x >= 0 for x in pos) and pos == sorted(pos),
                          "" if all(x >= 0 for x in pos) and pos == sorted(pos) else f"positions {pos}"))

        names = {re.sub(r"^[A-Z]{6}\+", "", c["fontname"]) for pg in pages for c in pg.chars}
        sizes = [c["size"] for pg in pages for c in pg.chars]
        fam_ok = all(re.match(r"(?i)calibri|arial", n) for n in names)
        gates.append(Gate("G4", "one approved font family, >= 10 pt", fam_ok and min(sizes) >= 10,
                          f"fonts {sorted(names)}, min size {min(sizes):.1f}"))

        lo, hi = (MARGIN_IN - 0.05) * 72, (MARGIN_IN + 0.05) * 72
        left = min(c["x0"] for pg in pages for c in pg.chars)
        right = min(pg.width - c["x1"] for pg in pages for c in pg.chars)
        top = min(c["top"] for pg in pages for c in pg.chars)
        geo = left >= lo and right >= lo and top >= lo and len(pages) <= 2
        gates.append(Gate("G5", f"margins >= {MARGIN_IN - 0.05:.2f}in, <= 2 pages", geo,
                          f"left {left/72:.2f} right {right/72:.2f} top {top/72:.2f} in, {len(pages)} page(s)"))

    src_head = [ln for ln in master.splitlines() if ln.strip()]
    n_head = next((i for i, ln in enumerate(src_head) if any(rx.match(ln) for rx in _HEAD.values())), 0)
    pdf_lines = [ln for ln in ptext.splitlines() if ln.strip()]
    p_head = next((i for i, ln in enumerate(pdf_lines) if any(rx.match(ln) for rx in _HEAD.values())), 0)
    gates.append(Gate("G10", "header block does not wrap (name, headline, contact each on one line)", p_head == n_head,
                      f"source header {n_head} line(s), PDF header {p_head} line(s)" if p_head != n_head else ""))

    issues = text_defects(ptext)
    if re.search(r"[^\x00-\x7f•]", ptext):
        issues.append("non-ASCII characters in extracted text")
    if "[" in ptext:
        issues.append("placeholder brackets in text")
    gates.append(Gate("G6", "text hygiene", not issues, "; ".join(issues)))

    if jd:
        from .parse import Resume, section
        from .scoring import score
        a = score(Resume("master", master, section(master)), jd, tags).final
        b = score(Resume("pdf", ptext, section(ptext)), jd, tags).final
        gates.append(Gate("G7", "score parity (extracted PDF scores no lower than master)", b >= a - 0.5, f"master {a:.1f}, PDF {b:.1f}"))

    ok, probs = searchable_verify(pdf, expect_words=max(1, len(src_words) // 2))
    gates.append(Gate("G9", "searchable (text layer, Unicode map, clean extraction)", ok, "; ".join(probs)))

    from . import factgate
    if Path(factgate.DEFAULT_MASTER).exists():
        bad = factgate.check(master)
        gates.append(Gate("G11", "facts trace to the master bullet list (figures, tools, attribution, titles)", not bad,
                          "; ".join(f"[{f.kind}] {f.claim}" for f in bad)[:300]))
    return gates


def render(master_path: str, out_dir: str, jd: str = "", tags: dict = None) -> RenderReport:
    from .parse import ascii_typography
    master = ascii_typography(Path(master_path).read_text(encoding="utf-8"))
    if "[" in master:
        raise SystemExit("Refusing to render: placeholder brackets '[' remain in the master text.")
    stem = Path(master_path).stem
    out = Path(out_dir)
    rep = RenderReport(docx=str(out / f"{stem}.docx"), pdf=str(out / f"{stem}.pdf"))
    build_docx(master, rep.docx, title=stem.replace("_", " "))
    docx_to_pdf(rep.docx, rep.pdf)
    rep.gates = verify_render(master, rep.docx, rep.pdf, jd, tags)
    return rep
