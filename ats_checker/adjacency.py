"""Keyword adjacency: posting keywords the resume states in other words.

Two layers, run only on keywords that are neither an exact match nor a RapidFuzz typo variant:
  1. stems   - Snowball stems of the keyword's wordings vs resume phrases ("project manager" ~ "project management").
  2. models  - MiniLM cosine between each keyword wording and every 1-4 word resume phrase. A phrase is
               adjacent only if BOTH models clear their own floor (one model alone over-matches short phrases).
Results never count toward K: they are reported for the owner to approve, and an approved wording is added to the
posting keyword list ("term|variant") so that it becomes an exact match on the next run.
"""
import math
import re

_W = re.compile(r"\d{1,3}(?:,\d{3})+\+?|[A-Za-z0-9+#~][A-Za-z0-9+#/.\-~]*[A-Za-z0-9+#]|[A-Za-z0-9+#]")
_EDGE_STOP = set("a an the and or of to in for with on at by as is are be from that this was were it its their "
                 "into across over per via each so than while after before".split())
# Raw-cosine floors for a 1-4 word phrase vs a keyword wording, per model. Set from the pair test in
# tests/test_adjacency.py (true pairs vs unrelated pairs); refit when that test's pairs change.
FLOORS = {"minilm": 0.50}
MAX_N = 4
# Words that differ between a phrase and the wording it shares a word with must average this across the models.
# Measured: filler ("aligned"/"management" 0.45, "client-side"/"servicing" 0.45, "controlled"/"deal" 0.37) fails.
# Above it the models cannot judge single words: "unit"/"project" 0.55 == "principles"/"best practices" 0.55, so
# every shared-word hit is reported as PARTIAL (method starts "partial") for the owner to judge, never as adjacency.
RESIDUAL_FLOOR = 0.46


class AdjacencyError(RuntimeError):
    pass


def _stemmer():
    try:
        from nltk.stem import SnowballStemmer
    except ImportError as e:
        raise AdjacencyError("stem layer needs nltk (pip install nltk)") from e
    return SnowballStemmer("english")


def phrases(lines: list) -> dict:
    """{phrase: source line} for distinct 1-4 word phrases; no phrase starts or ends on a stopword."""
    if not isinstance(lines, (list, tuple)):
        raise AdjacencyError(f"phrases() needs a list of lines, got {type(lines).__name__}")
    out, seen = {}, set()
    for ln in lines:
        if not isinstance(ln, str):
            raise AdjacencyError(f"resume line is {type(ln).__name__}, expected str: {ln!r}")
        toks = _W.findall(ln)
        for i in range(len(toks)):
            for n in range(1, MAX_N + 1):
                g = toks[i:i + n]
                if len(g) < n or g[0].lower() in _EDGE_STOP or g[-1].lower() in _EDGE_STOP:
                    continue
                p = " ".join(g)
                if p.lower() not in seen:
                    seen.add(p.lower())
                    out[p] = ln.strip()
    return out


def _stems_fn():
    st = _stemmer()

    def stems(t):
        return tuple(st.stem(w) for w in re.findall(r"[a-z0-9+#]+", t.lower()))
    return stems


def stem_hits(keywords: dict, cands: dict) -> dict:
    """{keyword: (phrase, 1.0, 'stem', wording, line)} where a wording's stems equal a phrase's stems."""
    stems = _stems_fn()
    index = {}
    for p in cands:  # word order does not matter: "managed stakeholders" == "stakeholder management"
        index.setdefault(tuple(sorted(stems(p))), p)
    hits = {}
    for kw, forms in keywords.items():
        for f in sorted(forms):
            k = tuple(sorted(stems(f)))
            if k and k in index:
                p = index[k]
                hits[kw] = (p, 1.0, "stem", f, cands[p])
                break
    return hits


def _checked(m, queries, docs):
    from .similarity import _one_sim, embed_error_hint
    try:
        mat = _one_sim(m, queries, docs)
    except Exception as e:
        raise AdjacencyError(f"model {m} failed: {embed_error_hint(e)}") from e
    if getattr(mat, "shape", None) != (len(queries), len(docs)):
        raise AdjacencyError(f"model {m} returned shape {getattr(mat, 'shape', None)}, expected {(len(queries), len(docs))}")
    if not all(math.isfinite(float(x)) for x in mat.flat):
        raise AdjacencyError(f"model {m} returned NaN/inf similarities")
    return mat


def _clears(vals):
    return all(vals[m] >= FLOORS[m] for m in vals)


def model_hits(keywords: dict, cands: dict) -> dict:
    """{keyword: (phrase, score, 'minilm b', wording, line)} for the best phrase that every active model puts above
    their floor. When the phrase shares words with the wording ("product management" / "project management"), the
    words that differ must ALSO clear both floors ("product" / "project"), so a shared word alone never makes a match.
    Raises AdjacencyError if a model cannot load or returns bad numbers: there is no silent fallback here."""
    from .similarity import active_models
    models = [m for m in active_models() if m in FLOORS]
    if not models:
        raise AdjacencyError(f"no adjacency floor for active models {active_models()}; expected {list(FLOORS)}")
    # numbers are facts ("250 users" is not "2,500 users"): wordings with digits match exactly or not at all
    keywords = {k: {f for f in fs if not re.search(r"\d", f)} for k, fs in keywords.items()}
    keywords = {k: fs for k, fs in keywords.items() if fs}
    forms = sorted({f for fs in keywords.values() for f in fs})
    plist = list(cands)
    if not forms or not plist:
        return {}
    mats = {m: _checked(m, forms, plist) for m in models}
    row = {f: i for i, f in enumerate(forms)}
    stems = _stems_fn()
    cst = [set(stems(p)) for p in plist]
    hits = {}
    for kw, fs in keywords.items():
        ranked = []
        for f in fs:
            i, fw = row[f], set(stems(f))
            for j, p in enumerate(plist):
                if len(cst[j]) < len(fw) - 1:  # one word cannot stand in for a 3+ word term ("Finance" for DCM)
                    continue
                if cst[j] < fw:  # only repeats some of the keyword's own words: partial match, not adjacency
                    continue
                vals = {m: float(mats[m][i][j]) for m in models}
                if _clears(vals):
                    ranked.append((min(vals[m] - FLOORS[m] for m in models), p, f, vals))
        for _, p, f, vals in sorted(ranked, key=lambda r: -r[0]):
            shared = set(stems(f)) & set(stems(p))
            if shared:
                rf = " ".join(w for w in re.findall(r"[A-Za-z0-9+#]+", f) if stems(w)[0] not in shared)
                rp = " ".join(w for w in re.findall(r"[A-Za-z0-9+#,]+", p) if stems(w) and stems(w)[0] not in shared)
                if not rf or not rp:
                    continue
                res = sum(float(_checked(m, [rf], [rp])[0][0]) for m in models) / len(models)
                if res < RESIDUAL_FLOOR:
                    continue
            how = " / ".join(f"{m} {v:.2f}" for m, v in vals.items())
            if shared:
                how = f"partial: shares '{' '.join(sorted(shared))}', differing words {res:.2f}; " + how
            hits[kw] = (p, sum(vals.values()) / len(vals), how, f, cands[p])
            break
    return hits


def adjacent_keywords(missing: list, surfaces: dict, lines: list) -> dict:
    """missing: posting keywords with no exact/typo match. surfaces: {keyword: set of accepted wordings}.
    lines: resume text lines (bullets, summary, skills).
    Returns {keyword: (resume phrase, score, method, posting wording it matched, resume line)}."""
    if not missing:
        return {}
    bad = [k for k in missing if k not in surfaces]
    if bad:
        raise AdjacencyError(f"keywords with no wording list: {bad}")
    if not any(isinstance(ln, str) and ln.strip() for ln in lines):
        raise AdjacencyError("resume has no text lines to search")
    kws = {k: {f for f in surfaces[k] if f.strip()} or {k} for k in missing}
    cands = phrases(lines)
    hits = stem_hits(kws, cands)
    rest = {k: v for k, v in kws.items() if k not in hits}
    hits.update(model_hits(rest, cands))
    return hits
