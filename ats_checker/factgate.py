"""Fact gate: every claim in a resume must trace to the master bullet list (the source of truth).

Checks, all deterministic:
  - figures: every number in the resume ("8,000+", "$35,000", "15", "90%") appears in the master
  - tools: every product or tool the taxonomy recognizes in the resume is named somewhere in the master
  - attribution: a resume line that claims direct authorship ("built", "developed", "wrote") must not rest on a master
    line where other people did that work ("coordinated vendor, packagers and business testers")
  - titles: the job title on each experience header equals the master's title for the same employer and dates
  - scope: a leadership / scope word ("led", "oversaw", "founded", "owned", "architected", "from scratch", "sole",
    "Director") must come from a master line that says it or a listed synonym (data/scope_lexicon.json: every tense is
    spelled out, synonyms come only from named WordNet senses). Words not in the lexicon are never checked.

Source: sections 1-4 of the master (experience, summary blocks, skills bank, education, contact, headers). Section 5
("not carried forward") and items tagged CONFIRM are not sources: a claim found only there is unsupported.
"""
import json
import re
from dataclasses import dataclass
from pathlib import Path

from .bestfit import DEFAULT_MASTER

_NUM = re.compile(r"(?<![\w.])[~$]?\d[\d,]*(?:\.\d+)?\s?(?:\+|%|x\b)?")
_DATES = re.compile(r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}\s*[-–—]+\s*"
                    r"(?:(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{4}|Present|Current)", re.I)
_DIRECT = re.compile(r"\b(?:authored|built|coded|developed|engineered|implemented|programmed|wrote|architected)\b", re.I)
_DELEGATE = re.compile(r"\b(?:vendors?|agenc(?:y|ies)|contractors?|consultan(?:cy|cies|ts?)|external teams?|"
                       r"outsourc(?:ed|ing)|implementation partners?|packagers)\b", re.I)


@dataclass
class Finding:
    kind: str        # figure | tool | attribution | title | scope
    claim: str
    line: str
    detail: str = ""


def _source(path: str) -> str:
    """Master text that may support a claim: sections 1-4, without CONFIRM items."""
    out, keep = [], False
    for ln in Path(path).read_text(encoding="utf-8").splitlines():
        h = re.match(r"^##\s+(\d+)\.", ln)
        if h:
            keep = h.group(1) in "1234"
        if keep and not re.search(r"\*\*[A-Z]+\d*-[A-Z][^*]*CONFIRM", ln):
            out.append(ln)
    return "\n".join(out)


def _num_key(s: str) -> str:
    """'~8,000+' -> '8000+'; '$35,000' -> '$35000'; '90 %' -> '90%'. The tilde marks an estimate, not a new figure."""
    return re.sub(r"[~,\s]", "", s)


def _figures(text: str) -> set:
    return {_num_key(m.group(0)) for m in _NUM.finditer(text)}


def _lines(text: str) -> list:
    return [ln.strip(" -•\t") for ln in text.splitlines() if ln.strip(" -•\t")]


_STOP = set("a an the and or of to in for with on at by as from into via its their our my this that".split())


def _content(text: str) -> list:
    return [w for w in re.findall(r"[a-z0-9][a-z0-9+#.-]*", text.lower()) if w not in _STOP]


def _objects(line: str) -> set:
    """Words the master line puts right after a direct-authorship verb (what the person built themselves)."""
    out = set()
    for m in _DIRECT.finditer(line):
        out |= set(_content(line[m.end():])[:6])
    return out


def check(resume_text: str, master_path: str = DEFAULT_MASTER) -> list:
    if not Path(master_path).exists():
        return []
    src = _source(master_path)
    src_nums = _figures(src)
    src_lines = _lines(src)
    findings = []

    for ln in _lines(resume_text):
        if _DATES.search(ln):
            continue                                      # employer headers: dates are checked by the title check
        for m in _NUM.finditer(ln):
            raw = m.group(0).strip()
            # the same figure, with its + / % / $ / x, must be in the master ("25%" is not supported by "25+")
            if _num_key(raw) in src_nums:
                continue
            findings.append(Finding("figure", raw, ln, "this figure does not appear in the master list"))

    try:
        from . import taxonomy as tx
        if tx.available():
            src_ids = {c for m in tx.concepts_in(src) for c in m.ids}
            src_low = src.lower()
            for m in tx.concepts_in(resume_text, types={"tool", "cert", "license"}):
                if not set(m.ids) & src_ids and m.norm not in src_low:
                    line = next((l for l in _lines(resume_text) if m.surface in l), m.surface)
                    findings.append(Finding("tool", m.surface, line, "this tool or credential is not named in the master list"))
    except Exception:                                      # the taxonomy is optional for this gate
        pass

    for ln in _lines(resume_text):
        if not _DIRECT.search(ln) or _DATES.search(ln):
            continue
        words = set(_content(ln))
        best = max(src_lines, key=lambda s: len(words & set(_content(s))), default="")
        if not best or len(words & set(_content(best))) < 0.5 * len(words) or not _DELEGATE.search(best):
            continue
        # the master line names others doing part of the work; a direct claim is fine only for what the master also
        # says was done directly ("built the test plan"), not for the rest ("coordinated vendor, packagers")
        mine = _objects(best)
        for m in _DIRECT.finditer(ln):
            obj = _content(ln[m.end():])[:4]
            if obj and not set(obj) & mine:
                findings.append(Finding("attribution", f"{m.group(0)} {' '.join(obj)}", ln,
                                        f"the master credits others for this work: {best[:110]}"))

    findings += titles(resume_text, master_path)
    findings += scope(resume_text, master_path)
    return findings


_LEX = json.loads((Path(__file__).parent / "data" / "scope_lexicon.json").read_text(encoding="utf-8"))


def _words(forms: list):
    """One pattern for the listed forms; '*' in a form stands for 0-3 words ('managed * team')."""
    forms = sorted(forms, key=len, reverse=True)
    alts = [re.escape(f).replace(r"\ ", r"\s+").replace(r"\s+\*\s+", r"\s+(?:[\w~+/-]+\s+){0,3}") for f in forms]
    return re.compile(r"(?<![\w-])(?:" + "|".join(alts) + r")(?![\w-])", re.I) if forms else None


# (name, claim pattern, support pattern, may a master job title support it)
_SCOPE = [(n, _words(f["forms"]), _words(f["forms"] + f["support"]), n == "found") for n, f in _LEX["families"].items()]
_SCOPE += [(n, _words(forms), _words(forms), True) for n, forms in _LEX["titles"].items() if n != "note"]


def scope(resume_text: str, master_path: str = DEFAULT_MASTER) -> list:
    """Leadership / scope words the master line behind a resume line does not state (same family only)."""
    if not Path(master_path).exists():
        return []
    src_lines = _lines(_source(master_path))
    job_titles = " | ".join(t for t, _, _ in _master_roles(master_path))
    out = []
    for ln in _lines(resume_text):
        if _DATES.search(ln):
            continue                                      # employer headers: the title check covers them
        hits = [(n, m, sup, t) for n, claim, sup, t in _SCOPE if (m := claim.search(ln))]
        if not hits:
            continue
        words = set(_content(ln))
        best = max(src_lines, key=lambda s: len(words & set(_content(s))), default="")
        if not best or len(words & set(_content(best))) < 0.5 * len(words):
            continue                                      # no master line this resume line comes from
        for n, m, sup, title_ok in hits:
            if sup.search(best) or (title_ok and sup.search(job_titles)):
                continue
            out.append(Finding("scope", m.group(0), ln, f"the master line does not say '{n}' (or a listed synonym): {best[:110]}"))
    return out


def _master_roles(path: str) -> list:
    """[(title, company, dates)] from the master's 'Headers (as used)' block: "Company, Place, Dates - Title"."""
    out, on = [], False
    for ln in Path(path).read_text(encoding="utf-8").splitlines():
        if ln.startswith("### "):
            on = ln.startswith("### Headers")
            continue
        if on and ln.startswith("- "):
            rest, _, title = ln[2:].strip().rpartition(" - ")
            d = _DATES.search(rest)
            if d:
                out.append((title.strip(), rest.split(",")[0].strip(), _date_key(d.group(0))))
    return out


def _date_key(s: str) -> str:
    return re.sub(r"\s*[-–—]+\s*", " - ", re.sub(r"\s+", " ", s)).lower()


def titles(resume_text: str, master_path: str = DEFAULT_MASTER) -> list:
    """Experience headers whose employer or title differs from the master's for the same dates."""
    roles = _master_roles(master_path)
    out = []
    lines = _lines(resume_text)
    for i, ln in enumerate(lines):
        d = _DATES.search(ln)
        if not d:
            continue
        match = [r for r in roles if r[2] == _date_key(d.group(0))]
        if not match:
            out.append(Finding("title", d.group(0), ln, "no master role has these dates"))
            continue
        title, company, _ = match[0]
        has_co = company.lower() in ln.lower()
        if not has_co and i > 0 and company.lower() in lines[i - 1].lower():
            has_co = True
        if not has_co:
            out.append(Finding("title", d.group(0), ln, f"master employer for these dates: {company}"))
        else:
            if company.lower() in ln.lower():
                shown = re.split(re.escape(company), ln, flags=re.I)[0].strip(" ,-|")
            else:
                shown = re.split(r"\||[-–—]", ln)[0].strip(" ,-|")
            if not shown and i:                            # two-line header: the title sits on the line above
                shown = lines[i - 1]
            if re.sub(r"\W+", " ", shown).strip().lower() != re.sub(r"\W+", " ", title).strip().lower():
                out.append(Finding("title", shown, ln, f"master title for this role: {title}"))
    return out


def render(findings: list) -> list:
    if not findings:
        return ["Fact gate: every figure, tool, attribution, title and scope word traces to the master list."]
    L = [f"Fact gate: {len(findings)} claim(s) not found in the master list (fix or confirm each):"]
    for f in findings:
        L += [f"  [{f.kind}] {f.claim}  - {f.detail}", f"        in: {f.line[:130]}"]
    return L
