"""Ontology-based canonicalization. Canonical forms are used for scoring only;
original text is always preserved for display."""
import json
import re
from functools import lru_cache
from pathlib import Path

_DATA = Path(__file__).parent / "data" / "ontology.json"


@lru_cache(maxsize=1)
def ontology() -> dict:
    return json.loads(_DATA.read_text(encoding="utf-8"))


def fluff_in(text: str) -> list:
    """Cliche words in text. A capitalized occurrence that does not start a sentence or line is part of a name
    ("Leveraged Finance", "Dynamic Workplace"), not the cliche."""
    out = []
    for w in ontology()["ai_fluff"]:
        for m in re.finditer(rf"\b{re.escape(w)}\b", text, re.I):
            before = text[:m.start()].rstrip(" \t*-•")
            if m.group(0)[0].isupper() and before and before[-1] not in "\n.!?:;":
                continue
            out.append(w)
            break
    return sorted(out)


@lru_cache(maxsize=1)
def _alias_map() -> dict:
    m = {}
    for canon, aliases in ontology()["skills"].items():
        m[canon] = canon
        for a in aliases:
            m[a.lower()] = canon
    return m


# Skill names that are also everyday words: only count them when capitalised ("React", not "react to").
_AMBIGUOUS = {"react", "go", "rust", "swift", "spark", "ruby", "excel", "word", "scala", "cursor", "runway"}


def _pattern(term: str) -> re.Pattern:
    if term.lower() in _AMBIGUOUS:
        t = re.escape(term)
        return re.compile(r"(?<![\w+#])(?:" + t.capitalize() + "|" + t.upper() + r")(?![\w+#])")
    # a space in a multi-word term matches any whitespace: a phrase split by a PDF line wrap is still the same
    # phrase to an ATS, which joins wrapped lines
    return re.compile(r"(?<![\w+#])" + re.escape(term).replace(r"\ ", r"\s+") + r"(?![\w+#])", re.I)


@lru_cache(maxsize=1)
def _patterns() -> list:
    # longest terms first so "github actions" wins over "git"
    return sorted(((t, c, _pattern(t)) for t, c in _alias_map().items()),
                  key=lambda x: -len(x[0]))


def skills_in(text: str) -> set:
    """Canonical skills found in text (exact after alias normalization)."""
    found, masked = set(), text
    for _term, canon, pat in _patterns():
        if pat.search(masked):
            found.add(canon)
            masked = pat.sub(" ", masked)
    return found


def skill_surfaces(text: str) -> dict:
    """{canonical skill: {lowercased wording found in text}}. Same longest-first masking as skills_in, but keeps the
    literal wording, because a recruiter's ATS search is an exact string match (Greenhouse talent filtering)."""
    out, masked = {}, text
    for _term, canon, pat in _patterns():
        hits = [m.group(0).lower() for m in pat.finditer(masked)]
        if hits:
            out.setdefault(canon, set()).update(hits)
            masked = pat.sub(" ", masked)
    return out


def term_pattern(term: str):
    return _pattern(term)


def fuzzy_skill(token: str, cutoff: int = 90):
    """Optional RapidFuzz layer for near-miss spellings; None if unavailable."""
    try:
        from rapidfuzz import process, fuzz
    except ImportError:
        return None
    hit = process.extractOne(token.lower(), list(_alias_map()), scorer=fuzz.ratio,
                             score_cutoff=cutoff)
    return _alias_map()[hit[0]] if hit else None


_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_DATE = r"(?:(?P<{p}m>[A-Za-z]{{3,9}})\.?\s+|(?P<{p}n>\d{{1,2}})/)(?P<{p}y>(?:19|20)\d{{2}})"
_RANGE = re.compile(_DATE.format(p="a") + r"\s*(?:-|–|—|to)\s*(?:(?P<present>present|current|now)|" +
                    _DATE.format(p="b") + ")", re.I)


def _ym(m, p):
    y = int(m.group(p + "y"))
    if m.group(p + "n"):
        return y, int(m.group(p + "n"))
    mon = m.group(p + "m")[:3].lower()
    return (y, _MONTHS.index(mon) + 1) if mon in _MONTHS else None


def date_ranges(text: str, today=(2026, 10)):
    """Return [(start(y,m), end(y,m), months)] for each date range found."""
    out = []
    for m in _RANGE.finditer(text):
        s = _ym(m, "a")
        e = today if m.group("present") else _ym(m, "b")
        if s and e:
            out.append((s, e, (e[0] - s[0]) * 12 + e[1] - s[1] + 1))
    return out
