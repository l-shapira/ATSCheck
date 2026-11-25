"""Occupation fit: which occupations a resume or posting reads like, measured against real job-ad demand.

Each occupation is a vector over skills: the share of its job ads that ask for the skill, times the skill's inverse
document frequency across all ads (a skill every ad asks for, like Communication, says little about which occupation
it is). A text is the vector of the skills it names (idf-weighted), and fit is the cosine between the two. Data: the
UNESCO-UNEVOC Global Skills Tracker US rows (taxonomy source unesco_gst).

Measured accuracy on BLS Occupational Outlook Handbook descriptions with a known ISCO occupation: 11 of 12 had the
right occupation in the top 3 (9 at rank 1); a second, held-out set of 12: 10 of 12 in the top 3 (6 at rank 1).
"""
import math
import sqlite3
from dataclasses import dataclass
from functools import lru_cache

from . import taxonomy as tx

SOURCE = "unesco_gst"


@dataclass
class Fit:
    occupation: str
    group: str
    score: float
    skills: list        # (skill label, contribution) that drive the fit, largest first


@lru_cache(maxsize=1)
def _model():
    from .taxonomy.match import _DB
    con = sqlite3.connect(_DB[0])
    ads = {o: (n, g) for o, g, n in con.execute("SELECT occupation, grp, ads FROM occupation_ads WHERE source = ?",
                                                (SOURCE,))}
    share = {}
    total = {}
    for cid, occ, n in con.execute("SELECT concept_id, occupation, importance FROM occupation_link WHERE source = ?",
                                   (SOURCE,)):
        n = int(n)
        share.setdefault(occ, {})[cid] = n / (ads.get(occ, (1,))[0] or 1)
        total[cid] = total.get(cid, 0) + n
    con.close()
    n_ads = sum(v[0] for v in ads.values()) or 1
    idf = {c: math.log(n_ads / max(t, 1)) for c, t in total.items()}
    norm = {o: math.sqrt(sum((s * idf[c]) ** 2 for c, s in sk.items())) or 1 for o, sk in share.items()}
    return ads, share, idf, norm


def available() -> bool:
    return tx.available() and bool(_model()[0])


def skills_in(text: str) -> dict:
    """{concept id: wording in the text} for the job-ad skills the text names."""
    out = {}
    for m in tx.concepts_in(text):
        for c in m.ids:
            if c.startswith(SOURCE + ":") and not c.startswith(SOURCE + ":cat:"):
                out.setdefault(c, m.surface)
    return out


def fit(text: str, top: int = 5) -> list:
    ads, share, idf, norm = _model()
    found = [c for c in skills_in(text) if c in idf]
    qn = math.sqrt(sum(idf[c] ** 2 for c in found)) or 1
    out = []
    for occ, sk in share.items():
        parts = [(tx.label_of(c), sk[c] * idf[c] * idf[c] / (norm[occ] * qn)) for c in found if c in sk]
        score = sum(p for _, p in parts)
        out.append(Fit(occ, ads.get(occ, (0, ""))[1], score, sorted(parts, key=lambda p: -p[1])[:8]))
    return sorted(out, key=lambda f: -f.score)[:top]


def render(fits: list, n_skills: int) -> str:
    L = [f"Occupation fit ({n_skills} job-ad skills found; cosine against US job-ad demand, ISCO-08 occupations):"]
    for i, f in enumerate(fits, 1):
        L.append(f"  {i}. {f.occupation}  ({f.group})  fit {f.score:.3f}")
        L.append("       driven by: " + ", ".join(s for s, _ in f.skills))
    return "\n".join(L)
