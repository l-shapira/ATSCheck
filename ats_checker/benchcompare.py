"""Compare our keyword verdicts with an external ATS checker's (Novoresume's free checker, used as a yardstick).

The external tool's missing-keyword list is saved by hand, one keyword per line, to
    postings/benchmarks/<tool>/<posting stem>.txt
and compared with what `score` decides for the same resume and posting. Every disagreement is listed for review.
Novoresume tells users to use the posting's exact wording rather than synonyms, so it most likely matches words:
a keyword it calls missing that we credit through the taxonomy (alias or narrower skill) is an expected difference.
"""
from dataclasses import dataclass, field
from pathlib import Path

from .scoring import score
from .taxonomy.text import norm


@dataclass
class Comparison:
    tool: str
    both_missing: list = field(default_factory=list)
    they_missing_we_exact: list = field(default_factory=list)     # we found the posting's own wording
    they_missing_we_concept: list = field(default_factory=list)   # we credit an alias / narrower skill
    they_missing_we_unknown: list = field(default_factory=list)   # not one of our posting keywords at all
    we_missing_only: list = field(default_factory=list)


def compare(resume, jd: str, external_missing: list, tool: str = "novoresume") -> Comparison:
    rep = score(resume, jd)
    ours_missing = {norm(k) for k in rep.missing_keywords} | {norm(k) for k in rep.near_keywords}
    matched = {norm(k) for k in rep.matched_keywords}
    via = {norm(k): v for k, v in rep.via_concept.items()}
    theirs = [t.strip() for t in external_missing if t.strip()]
    c = Comparison(tool)
    for t in theirs:
        n = norm(t)
        if n in ours_missing:
            c.both_missing.append(t)
        elif n in via:
            how, form, path = via[n]
            c.they_missing_we_concept.append((t, form, how, path))
        elif n in matched:
            c.they_missing_we_exact.append(t)
        else:
            c.they_missing_we_unknown.append(t)
    theirs_n = {norm(t) for t in theirs}
    c.we_missing_only = sorted(k for k in rep.missing_keywords if norm(k) not in theirs_n)
    return c


def load_external(jd_path: str, tool: str = "novoresume") -> list:
    p = Path(jd_path).parent / "benchmarks" / tool / (Path(jd_path).stem + ".txt")
    if not p.exists():
        raise FileNotFoundError(f"save {tool}'s missing-keyword list (one per line) to {p}")
    return p.read_text(encoding="utf-8").splitlines()


def render(c: Comparison) -> str:
    L = [f"Keyword verdicts vs {c.tool}",
         f"  agree missing ({len(c.both_missing)}): {', '.join(c.both_missing) or '-'}"]
    L.append(f"  {c.tool} says missing, we credit through the taxonomy ({len(c.they_missing_we_concept)}; expected if "
             f"it matches exact words):")
    L += [f"    {t}  <- resume '{form}' ({'same skill' if how == 'same' else 'narrower: ' + ' > '.join(p)})"
          for t, form, how, p in c.they_missing_we_concept] or ["    -"]
    L.append(f"  {c.tool} says missing, we found the exact wording ({len(c.they_missing_we_exact)}; check the resume "
             f"text it parsed): {', '.join(c.they_missing_we_exact) or '-'}")
    L.append(f"  {c.tool} says missing, not among our posting keywords ({len(c.they_missing_we_unknown)}; our "
             f"extraction misses these - review): {', '.join(c.they_missing_we_unknown) or '-'}")
    L.append(f"  we say missing, {c.tool} does not ({len(c.we_missing_only)}; possible over-extraction - review): "
             f"{', '.join(c.we_missing_only) or '-'}")
    return "\n".join(L)
