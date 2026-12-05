"""Find taxonomy concepts in text, and decide whether resume concepts satisfy posting concepts.

Matching is a longest-first n-gram lookup of normalized text against every alias in taxonomy.sqlite (the way parser
taxonomies collapse aliases, acronyms and spelling variants to one skill ID). Satisfaction follows the taxonomy's
broader links in one direction only: a resume concept satisfies a posting concept when it is the same concept or a
narrower one (SOC 2 on the resume satisfies "regulatory compliance" in the posting), never the reverse.
"""
import sqlite3
from dataclasses import dataclass, field
from functools import lru_cache

from .db import DB_PATH, ensure_db
from .text import norm, tokens, MAX_TOKENS, PROPER_ZIPF, CASED

# A one-word alias that is also a very common English word ("design", "sales", "data", "experience") is not taken as
# a skill mention: taxonomy extractors disambiguate these from context, and without context the word alone is not
# evidence. A capital letter is no help (sentence starts, headings). Zipf 5.0 = about 100 uses per million words
# (wordfreq). All-capitals acronym forms still match.
COMMON_ZIPF = 5.0
# A one-word alternative label or synonym counts only below this (a proper term, not an English word).
ALT_ZIPF = 4.0
# A one-word brand alias left after dropping the vendor ("Microsoft Teams" -> "Teams") counts only below this.
BRAND_ZIPF = 4.0
SKILL_TYPES = {"tool", "tool_category", "skill", "knowledge", "cert", "license"}
ANCESTOR_DEPTH = 2


@dataclass
class Match:
    norm: str
    surface: str
    ids: tuple
    start: int
    end: int
    types: set = field(default_factory=set)


_DB = [DB_PATH]


def use_db(path) -> None:
    """Point the matcher at another taxonomy file (tests use a small fixture)."""
    _DB[0] = path
    _index.cache_clear()


def available() -> bool:
    if not (_DB[0].exists() and _DB[0].stat().st_size > 0):
        if _DB[0] == DB_PATH:
            resolved = ensure_db(_DB[0])
            if resolved != _DB[0]:
                _DB[0] = resolved
                _index.cache_clear()
    return _DB[0].exists() and _DB[0].stat().st_size > 0


@lru_cache(maxsize=1)
def _index():
    con = sqlite3.connect(_DB[0])
    alias = {}
    ctype = dict(con.execute("SELECT id, type FROM concept"))
    zipf = _zipf()
    for n, cid, kind, surf in con.execute("SELECT norm, concept_id, kind, surface FROM alias"):
        # a one-word product name the taxonomy writes capitalized ("React", "Spark") that is also an English word is
        # the English word when written in lowercase ("react to", "spark interest")
        if kind not in CASED and " " not in n and surf[:1].isupper() and surf.split()[0].lower() == n:
            kind = "proper"
        # likewise a product name made only of English words ("Shipping Solutions", "Front Desk") is the English
        # phrase when written in lowercase
        elif (kind not in CASED and " " in n and ctype.get(cid) == "tool" and surf.split() == surf.title().split()
              and len(surf.split()) == len(n.split()) and all(zipf(x) >= PROPER_ZIPF for x in n.split())):
            kind = "proper"
        alias.setdefault(n, []).append((cid, kind))
    label = dict(con.execute("SELECT id, label FROM concept"))
    hot = {r[0] for r in con.execute("SELECT id FROM concept WHERE hot = 1")}
    parents = {}
    for c, p in con.execute("SELECT child, parent FROM broader"):
        parents.setdefault(c, []).append(p)
    con.close()
    return {k: tuple(v) for k, v in alias.items()}, ctype, label, hot, parents


@lru_cache(maxsize=1)
def _zipf():
    try:
        from wordfreq import zipf_frequency
        return lambda w: zipf_frequency(w, "en")
    except ImportError:
        return lambda w: 0.0


def _sentence_start(text: str, pos: int) -> bool:
    before = text[:pos].rstrip(" \t*-•")
    return not before or before[-1] in "\n.!?:;"


def _one_word_ok(kind: str, surface: str, key: str, zipf) -> bool:
    """A one-word mention: a very common English word is never one (a capital letter is no help - sentence starts,
    headings), except an acronym written in capitals. An alternative label or synonym of one word must also be a
    proper term rather than an English word: taxonomies list broad words as alternatives of narrow skills (ESCO gives
    "equipment" for compiling airport certification manuals), so the word alone does not name that skill."""
    if kind == "acronym":
        return surface.isupper()
    if surface.isupper() and 2 <= len(surface) <= 6:
        return True            # written as an acronym ("AI", "HVAC"): taxonomies store these lowercased
    z = zipf(key)
    if z >= COMMON_ZIPF:
        return False
    return kind not in ("alt", "synonym") or z < ALT_ZIPF


def _case_ok(kind: str, surface: str, key: str, zipf, sentence_start: bool = False) -> bool:
    if kind == "acronym":
        return surface.isupper()
    if kind == "proper":
        z = zipf(key)
        if surface.islower():
            return " " not in key and z < PROPER_ZIPF
        return not (sentence_start and z >= BRAND_ZIPF)   # "Analyze the data." is the verb; "Python is required." stays
    if kind == "brand":
        # A brand that is also an everyday word ("Teams", "Drive", "Connect") is not evidence on its own, and a
        # capital at the start of a sentence or bullet says nothing ("Mentor less experienced staff").
        if len(key.split()) > 1:
            return surface[:1].isupper()
        z = zipf(key)
        return surface[:1].isupper() and z < BRAND_ZIPF and not (sentence_start and z >= PROPER_ZIPF)
    return True


def preload_torch() -> None:
    """Load torch's native libraries before spaCy's. On Windows, spaCy loaded first and torch (sentence-transformers)
    loaded later in the same process crashes it with an access violation; the other order is stable."""
    try:
        import torch  # noqa: F401
    except ImportError:
        pass


@lru_cache(maxsize=1)
def _tagger():
    try:
        preload_torch()
        import spacy
        return spacy.load("en_core_web_sm", disable=["ner", "lemmatizer", "parser"])
    except (ImportError, OSError):
        return None


def _verb_starts(text: str) -> set:
    """Character offsets of words tagged as verbs. Skill names are nouns, so a one-word skill written in lowercase and
    used as a verb ("balance strategic thinking with execution", "embed AI into workflows") is the English verb. An
    -ing form is left alone: it is how many skills are named ("consulting rigor", "programming")."""
    nlp = _tagger()
    return {t.idx for t in nlp(text) if t.pos_ in ("VERB", "AUX") and t.tag_ != "VBG"} if nlp else set()


def concepts_in(text: str, types=SKILL_TYPES) -> list:
    """Non-overlapping concept mentions in text, longest alias first."""
    alias, ctype, *_ = _index()
    zipf = _zipf()
    toks = tokens(text)
    low = [norm(t[0]) for t in toks]
    verbs = None
    out, i = [], 0
    while i < len(toks):
        hit = None
        for n in range(min(MAX_TOKENS, len(toks) - i), 0, -1):
            key = " ".join(low[i:i + n])
            ids = alias.get(key)
            if not ids:
                continue
            surface = text[toks[i][1]:toks[i + n - 1][2]]
            start = _sentence_start(text, toks[i][1])
            ids = tuple(c for c, kind in ids
                        if ctype.get(c) in types and _case_ok(kind, surface, key, zipf, start)
                        and (n > 1 or _one_word_ok(kind, surface, key, zipf)))
            if not ids:
                continue
            if n == 1 and surface.islower():
                if verbs is None:
                    verbs = _verb_starts(text)
                if toks[i][1] in verbs:
                    continue
            hit = Match(key, surface, ids, toks[i][1], toks[i + n - 1][2], {ctype[c] for c in ids})
            break
        if hit:
            out.append(hit)
            i += n
        else:
            i += 1
    return out


def ancestors(cid: str, depth: int = ANCESTOR_DEPTH) -> dict:
    """{ancestor id: path [cid, ..., ancestor]} up to depth levels."""
    parents = _index()[4]
    out, frontier = {}, [[cid]]
    for _ in range(depth):
        nxt = []
        for path in frontier:
            for p in parents.get(path[-1], []):
                if p not in out:
                    out[p] = path + [p]
                    nxt.append(path + [p])
        frontier = nxt
    return out


def satisfies(resume_ids, posting_ids):
    """(how, path) if any resume concept is a posting concept or a narrower one; else None.
    how: 'same' or 'narrower'. path lists concept labels from the resume concept up to the posting concept."""
    label = _index()[2]
    posting = set(posting_ids)
    for r in resume_ids:
        if r in posting:
            return "same", [label.get(r, r)]
    for r in resume_ids:
        for a, path in ancestors(r).items():
            if a in posting:
                return "narrower", [label.get(c, c) for c in path]
    return None


def label_of(cid: str) -> str:
    return _index()[2].get(cid, cid)


def is_hot(cid: str) -> bool:
    return cid in _index()[3]


def lookup(term: str) -> list:
    """[(concept id, label, type, [ancestor labels])] for an exact alias."""
    alias, ctype, label, *_ = _index()
    return [(c, label[c], ctype[c], [label.get(a, a) for a in ancestors(c)]) for c, _k in alias.get(norm(term), ())]
