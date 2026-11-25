"""Text extraction and sectioning. PDF via pdfplumber (optional); .txt/.md native."""
import re
from dataclasses import dataclass, field
from pathlib import Path

SECTION_ALIASES = {
    "summary": r"summary|profile|objective",
    "experience": r"(?:professional |work |relevant )?experience|employment(?: history)?|work history",
    "projects": r"projects?|selected projects",
    "skills": r"(?:technical |core )?skills|competencies|technologies",
    "education": r"education|academics",
    "certifications": r"certifications?|licenses?",
}
_HEAD = {k: re.compile(rf"^\s*#{{0,6}}\s*(?:{v})\s*:?\s*$", re.I) for k, v in SECTION_ALIASES.items()}
BULLET = re.compile(r"^\s*(?:[-*•▪●◦‣·–]|\d+[.)])\s+")
NONASCII_BULLET = re.compile(r"[▪●◦‣·]")  # U+2022 round bullet is ATS-safe, so not listed
# Typographic characters some ATS parsers and legacy systems mangle; render converts them to ASCII equivalents.
TYPOGRAPHIC = {"—": "-", "–": "-", "“": '"', "”": '"', "‘": "'", "’": "'",
               "…": "...", " ": " ", "​": "", "‌": "", "‍": "", "﻿": ""}
_TYPO = re.compile("[" + "".join(TYPOGRAPHIC) + "]")


def typographic_chars(text: str) -> list:
    """Names of the typographic characters present, e.g. ['em dash', 'curly quote']."""
    names = {"—": "em dash", "–": "en dash", "“": "curly quote", "”": "curly quote",
             "‘": "curly apostrophe", "’": "curly apostrophe", "…": "ellipsis",
             " ": "non-breaking space", "​": "zero-width space", "‌": "zero-width space",
             "‍": "zero-width space", "﻿": "zero-width space"}
    return sorted({names[c] for c in _TYPO.findall(text)})


def ascii_typography(text: str) -> str:
    return _TYPO.sub(lambda m: TYPOGRAPHIC[m.group(0)], text)


def _is_job_header(line: str) -> bool:
    """Title/company/date line, which ends the previous bullet instead of continuing it."""
    return bool(_DATED.search(line[:140])) and len(line.split()) <= 20 and not BULLET.match(line)


_DATED = re.compile(r"\b(?:19|20)\d{2}\b|\bpresent\b|\|", re.I)
_ACTION_START = re.compile(
    r"^\s*(?:built|created|developed|designed|implemented|deployed|automated|migrated|"
    r"launched|delivered|led|managed|improved|increased|reduced|cut|saved|grew|"
    r"optimized|optimised|streamlined|architected|established|introduced|refactored|"
    r"integrated|replaced|restored|resolved|influenced|drove|owned|produced|"
    r"analyzed|analysed|restructured|negotiated|secured|accelerated|enabled)\b", re.I)


def _looks_like_achievement(line: str) -> bool:
    """A sentence-like line, not a job-title/company/date header."""
    return len(line.split()) >= 8 and not _DATED.search(line[:120]) or (len(line.split()) >= 12)


@dataclass
class Resume:
    path: str
    raw: str
    sections: dict = field(default_factory=dict)  # name -> list[str] lines

    @property
    def parse_issues(self) -> list:
        """Low-noise warnings for action-like lines whose bullet treatment may need review.

        These diagnostics never alter sectioning, bullet reconstruction, or scores.
        """
        issues = []
        for name in ("experience", "projects"):
            lines = self.sections.get(name, [])
            has_markers = any(BULLET.match(line) for line in lines)
            if has_markers:
                # An unmarked action opener inside a marked list may be a new bullet,
                # but the parser currently folds it into the previous bullet unless
                # it also looks like a dated job header.
                for i, line in enumerate(lines):
                    if not BULLET.match(line) and _ACTION_START.match(line):
                        has_prior_bullet = any(BULLET.match(prev) for prev in lines[:i])
                        treatment = (
                            "ignored before the first bullet" if not has_prior_bullet else
                            "treated as a job header" if _is_job_header(line) else
                            "joined to the previous bullet"
                        )
                        issues.append({
                            "section": name,
                            "line": line.strip(),
                            "message": f"Unmarked action-style line was {treatment}; check whether it starts a separate bullet.",
                        })
            else:
                # The plain-text fallback intentionally ignores short lines. Flag
                # only action-led candidates, which are more likely to be omitted
                # achievements than role headings or ordinary fragments.
                for line in lines:
                    if _ACTION_START.match(line) and not _looks_like_achievement(line):
                        issues.append({
                            "section": name,
                            "line": line.strip(),
                            "message": "Short action-style line is omitted from extracted bullets; check whether it is an achievement.",
                        })
        return issues

    def bullets(self, names=("experience", "projects")) -> list:
        out = []
        for n in names:
            lines = self.sections.get(n, [])
            marked = []
            for ln in lines:
                if BULLET.match(ln):
                    marked.append(BULLET.sub("", ln).strip())
                elif marked and not _is_job_header(ln):   # wrapped continuation of the previous bullet
                    marked[-1] += " " + ln.strip()
            if not any(BULLET.match(ln) for ln in lines):
                marked = []
            if not marked:  # no bullet markers (plain paragraphs, lost list formatting): use achievement lines
                marked = [ln.strip() for ln in lines if _looks_like_achievement(ln)]
            out += marked
        return out


def format_parse_issues(resume: Resume) -> str:
    """Readable review block for scan front ends; empty when no likely ambiguity was found."""
    issues = resume.parse_issues
    if not issues:
        return ""
    lines = ["PARSING REVIEW (check these lines; scores are unchanged):"]
    lines.extend(f"  [{i['section']}] {i['message']}\n      {i['line']}" for i in issues)
    return "\n".join(lines)


def read_text(path: str) -> str:
    p = Path(path)
    if p.suffix.lower() == ".pdf":
        try:
            import pdfplumber
        except ImportError as e:
            raise SystemExit("PDF support needs: pip install pdfplumber") from e
        with pdfplumber.open(p) as pdf:
            pages = []
            for pg in pdf.pages:
                txt = pg.extract_text() or ""
                if len(txt.strip()) < 30:  # scanned page: OCR the rendered image
                    from .ocr import ocr_pil
                    txt = ocr_pil(pg.to_image(resolution=300).original)
                pages.append(txt)
            return "\n".join(pages)
    if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".tif", ".tiff"):
        from .ocr import ocr_image
        return ocr_image(str(p))
    if p.suffix.lower() == ".docx":
        try:
            import docx
        except ImportError as e:
            raise SystemExit("DOCX support needs: pip install python-docx") from e
        # Word list paragraphs carry their bullet in numbering metadata, not in the text: keep it as "- "
        def _line(par):
            pr = par._p.pPr
            return ("- " if pr is not None and pr.numPr is not None else "") + par.text
        return "\n".join(_line(par) for par in docx.Document(str(p)).paragraphs)
    return p.read_text(encoding="utf-8", errors="replace")


def section(raw: str) -> dict:
    secs, cur = {"header": []}, "header"
    for line in raw.splitlines():
        if not line.strip():
            continue
        hit = next((k for k, rx in _HEAD.items() if rx.match(line)), None)
        if hit:
            cur = hit
            secs.setdefault(cur, [])
        else:
            secs.setdefault(cur, []).append(line.rstrip())
    # Summary is a paragraph: a PDF wraps it into lines that each stop mid-sentence. Rejoin a line that does not end a
    # sentence with the next one (as bullets() rejoins wrapped bullets), so S reads the statements, not fragments.
    if secs.get("summary"):
        joined = []
        for ln in secs["summary"]:
            if joined and not re.search(r"[.!?]\s*$", joined[-1]) and not BULLET.match(ln):
                joined[-1] += " " + ln.strip()
            else:
                joined.append(ln)
        secs["summary"] = joined
    # Skills lines are "Category: term, term, ..." and a PDF wraps a long one; a line that does not open with its own
    # "Category:" label continues the line above, so S reads each category whole, not in fragments.
    if secs.get("skills"):
        joined = []
        for ln in secs["skills"]:
            if joined and not _SKILL_LABEL.match(ln) and not BULLET.match(ln):
                joined[-1] += " " + ln.strip()
            else:
                joined.append(ln)
        secs["skills"] = joined
    return secs


_SKILL_LABEL = re.compile(r"^\s*[A-Z][\w &/+.,()-]{1,45}:\s")


def load(path: str) -> Resume:
    raw = read_text(path)
    return Resume(path=path, raw=raw, sections=section(raw))
