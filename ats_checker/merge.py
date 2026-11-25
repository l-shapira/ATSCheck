"""Multi-file amalgamation: pick best-fit bullets across resume versions for a target role."""
import re
from .parse import load
from .pso import analyze
from .similarity import sim_matrix
from .scoring import jd_requirements


def _norm(s):
    return re.sub(r"\W+", " ", s.lower()).strip()


def _jaccard(a, b):
    a, b = set(_norm(a).split()), set(_norm(b).split())
    return len(a & b) / max(1, len(a | b))


def merge(paths: list, jd: str, limit: int = 12) -> str:
    resumes = [load(p) for p in paths]
    reqs = jd_requirements(jd)
    cands, seen = [], set()
    for r in resumes:
        for b in r.bullets():
            if _norm(b) not in seen:
                seen.add(_norm(b)); cands.append((b, r.path))
    if not cands:
        return ""
    mat, _ = sim_matrix(reqs, [c[0] for c in cands])
    rel = [max((row[j] for row in mat), default=0.0) for j in range(len(cands))]
    ranked = sorted(range(len(cands)), key=lambda j: -(0.5 * rel[j] + 0.5 * analyze(cands[j][0]).E))
    dup = {}
    try:  # semantic duplicates across versions; falls back to token overlap alone
        from .evidence import EvidenceIndex
        for i, j, _ in EvidenceIndex([c[0] for c in cands]).near_duplicates(0.88):
            dup.setdefault(j, set()).add(i)
            dup.setdefault(i, set()).add(j)
    except Exception:
        pass
    chosen = []
    for j in ranked:
        if all(_jaccard(cands[j][0], cands[c][0]) < .7 and c not in dup.get(j, ()) for c in chosen):
            chosen.append(j)
        if len(chosen) >= limit:
            break
    base = resumes[0]
    out = [*base.sections.get("header", []), "", "SUMMARY", *base.sections.get("summary", []), "",
           "EXPERIENCE (best-fit bullets; regroup by role and verify dates manually)"]
    out += [f"- {cands[j][0]}   [source: {cands[j][1]}]" for j in chosen]
    for s in ("skills", "education", "certifications"):
        lines = []
        for r in resumes:
            for ln in r.sections.get(s, []):
                if _norm(ln) not in {_norm(x) for x in lines}:
                    lines.append(ln)
        if lines:
            out += ["", s.upper(), *lines]
    return "\n".join(out)
