"""Semantic similarity (S). sentence-transformers if installed, else TF-IDF cosine."""
import math
import re

import numpy as np
from collections import Counter

_W = re.compile(r"[a-z0-9+#]+")
_STOP = set("a an the and or of to in for with on at by as is are be from that this will you we our your "
            "have has using use used able ability experience strong years year work working".split())


def _tok(t):
    return [w for w in _W.findall(t.lower()) if w not in _STOP]


def _tfidf_sim(queries: list, docs: list) -> list:
    corpus = [_tok(x) for x in queries + docs]
    df = Counter(w for d in corpus for w in set(d))
    n = len(corpus)

    def vec(d):
        return {w: (1 + math.log(f)) * math.log((n + 1) / (df[w] + 0.5)) for w, f in Counter(d).items()}

    def cos(a, b):
        dot = sum(v * b.get(k, 0) for k, v in a.items())
        na = math.sqrt(sum(v * v for v in a.values()))
        nb = math.sqrt(sum(v * v for v in b.values()))
        return dot / (na * nb) if na and nb else 0.0

    vs = [vec(t) for t in corpus]
    qv, dv = vs[:len(queries)], vs[len(queries):]
    return [[cos(q, d) for d in dv] for q in qv]


# Embedding models by short name: (HF id, query prompt, document prompt, dtype). Set ATS_EMBED_MODELS to a
# comma list to use one model or to average the cosine matrices of several. Gemma was removed 2026-10-19 by the
# owner: its scores made results worse, not better.
MODELS = {
    "minilm": ("sentence-transformers/all-MiniLM-L6-v2", "", "", "float32"),
    "bge-m3": ("BAAI/bge-m3", "", "", "float32"),
}
_LOADED = {}

# Provisional per-model calibration (floor, ceiling). Floor = score of an unrelated resume (MiniLM ~0.13); ceiling =
# the score of a resume written for the posting, treated as a strong (~0.90) fit. Anchors come from ONE posting and
# FIVE resumes (benchmark of 2026-10-02): refit them when more posting/resume pairs are available.
CALIBRATION = {"minilm": (0.126, 0.633)}


def calibrate(name, x):
    lo, hi = CALIBRATION.get(name, (0.0, 1.0))
    return np.clip((x - lo) / (hi - lo), 0.0, 1.0)


def active_models() -> list:
    import os
    from .env import load_env
    load_env()
    return [m.strip() for m in os.environ.get("ATS_EMBED_MODELS", "minilm").split(",") if m.strip()]


def _model(name: str = ""):
    import os
    import sys
    from pathlib import Path
    name = name or active_models()[0]
    if name not in _LOADED:
        from .env import load_env
        load_env()
        os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
        if getattr(sys, "frozen", False):
            meipass_hf = Path(sys._MEIPASS) / ".hf_cache"
            exe_hf = Path(sys.executable).resolve().parent / ".hf_cache"
            hf_dir = meipass_hf if meipass_hf.is_dir() else exe_hf
        else:
            hf_dir = Path(__file__).resolve().parent.parent / ".hf_cache"
        os.environ.setdefault("HF_HOME", str(hf_dir))
        if hf_dir.is_dir():
            os.environ.setdefault("HF_HUB_OFFLINE", "1")
        import torch
        from sentence_transformers import SentenceTransformer
        hf_id, _q, _d, dtype = MODELS[name]
        _LOADED[name] = SentenceTransformer(hf_id, model_kwargs={"torch_dtype": getattr(torch, dtype)})
    return _LOADED[name]


def embed(texts: list, name: str = ""):
    """L2-normalised float32 embeddings (cosine == inner product)."""
    return _model(name).encode(texts, normalize_embeddings=True, convert_to_numpy=True).astype("float32")


_VEC = {}  # (model, prompted text) -> unit vector; each text is encoded once per process


def _vecs(name, texts):
    import numpy as np
    todo = [t for t in dict.fromkeys(texts) if (name, t) not in _VEC]
    if todo:
        enc = _model(name).encode(todo, normalize_embeddings=True, convert_to_numpy=True)
        for t, v in zip(todo, enc):
            _VEC[(name, t)] = v.astype("float32")
    return np.stack([_VEC[(name, t)] for t in texts])


def _one_sim(name, queries, docs):
    _, qp, dp, _ = MODELS[name]
    return _vecs(name, [qp + t for t in queries]) @ _vecs(name, [dp + t for t in docs]).T


def _st_sim(queries, docs):
    """Late fusion: calibrate each active model's cosine matrix to a common 0-1 scale, then average."""
    mats = [calibrate(n, _one_sim(n, queries, docs)) for n in active_models()]
    return (sum(mats) / len(mats)).tolist()


def model_views(query, doc):
    """{model: calibrated cosine} for one pair, used to flag where the models disagree."""
    return {n: float(calibrate(n, _one_sim(n, [query], [doc])[0][0])) for n in active_models()}


FALLBACK_ERRORS = []  # every embedding failure that forced the TF-IDF fallback (shown by the CLI, never silent)


def embed_error_hint(e: Exception) -> str:
    msg = f"{type(e).__name__}: {e}"
    if "1455" in msg or "paging file" in msg.lower() or isinstance(e, MemoryError):
        msg += ("  [Windows commit limit exhausted: close other Python/Word/Docker processes or enlarge the page file; "
                "free RAM alone is not enough]")
    return msg


def sim_matrix(queries: list, docs: list, strict: bool = False):
    """Returns (matrix, backend). If the embedding models fail, falls back to TF-IDF and says so on stderr every time
    (strict=True raises instead, for callers whose result is meaningless without the models)."""
    import os
    import sys
    if not queries or not docs:
        return [], "none"
    try:
        return _st_sim(queries, docs), "sentence-transformers"
    except Exception as e:
        hint = embed_error_hint(e)
        if strict or os.environ.get("ATS_STRICT_EMBED") == "1":
            raise RuntimeError(f"embedding models {active_models()} failed: {hint}") from e
        FALLBACK_ERRORS.append(hint)
        print(f"WARNING: embedding models {active_models()} failed, S is using the TF-IDF FALLBACK: {hint}",
              file=sys.stderr, flush=True)
        return _tfidf_sim(queries, docs), "tfidf"


DISAGREE = 0.25  # calibrated gap between models that triggers a review flag


def theme_scores(themes: list, bullets: list):
    """Score a posting by theme (heading + its lines) instead of line by line. A theme scores the better of: its
    lines' own best matches (averaged), or the whole theme text vs the single best bullet. Bullets are never pooled:
    several bullets do not add up to one skill.
    themes: [(name, [lines])]. Returns (S, backend, [(name, score, best_bullet)])."""
    if not themes or not bullets:
        return 0.0, "none", []
    out, backend = [], "none"
    for name, lines in themes:
        mat, backend = sim_matrix(lines, bullets)
        scale = 1.0 if backend == "sentence-transformers" else 2.0
        item_best = [max(r) for r in mat if r]
        line_score = sum(item_best) / len(item_best) if item_best else 0.0
        text = " ".join(lines)
        whole, _ = sim_matrix([text], bullets) if text.strip() else ([], backend)
        whole = whole[0] if whole else []
        order = sorted(range(len(bullets)), key=lambda j: -((max(r[j] for r in mat if len(r) > j) if mat else 0.0) + (whole[j] if len(whole) > j else 0.0)))
        max_whole = max(whole) if whole else 0.0
        s = min(1.0, scale * max(line_score, max_whole))
        note = ""
        if backend == "sentence-transformers" and len(active_models()) > 1:
            v = model_views(text, bullets[order[0]])
            if max(v.values()) - min(v.values()) > DISAGREE:
                note = "models disagree (" + ", ".join(f"{k} {x:.2f}" for k, x in v.items()) + ")"
        detail = []
        for i, line in enumerate(lines):
            j = max(range(len(bullets)), key=lambda j: mat[i][j])
            detail.append((line, min(1.0, scale * mat[i][j]), bullets[j]))
        out.append((name, s, bullets[order[0]], note, detail))
    return sum(t[1] for t in out) / len(out), backend, out


def semantic_score(requirements: list, bullets: list):
    """S = mean over requirements of best-matching bullet. Returns (S, backend, per_req)."""
    mat, backend = sim_matrix(requirements, bullets)
    if not mat:
        return 0.0, backend, []
    best = [max(r) for r in mat]
    # TF-IDF cosines run lower than embedding cosines; rescale (documented heuristic)
    scale = 1.0 if backend == "sentence-transformers" else 2.0
    per = [min(1.0, b * scale) for b in best]
    return sum(per) / len(per), backend, per
