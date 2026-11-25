"""Prioritised, point-estimated recommended fixes derived from a scoring Report.
Estimates are the direct change in FinalScore if the fix fully lands (weights from scoring.WEIGHTS)."""
import re
from dataclasses import dataclass
from .parse import Resume
from .rewrite import suggest
from .scoring import WEIGHTS, jd_requirements
from .similarity import sim_matrix
from .tighten import tighten


@dataclass
class Fix:
    category: str      # integrity | keyword | statement | fluff | format
    action: str
    where: str = ""
    est_points: float = 0.0
    draft: str = ""    # suggested rewrite with placeholders, if any


def _best_bullet(keyword: str, jd: str, bullets: list) -> str:
    reqs = [r for r in jd_requirements(jd) if re.search(re.escape(keyword), r, re.I)]
    if not reqs or not bullets:
        return ""
    mat, _ = sim_matrix(reqs, bullets)
    if not mat:
        return ""
    j = max(range(len(bullets)), key=lambda j: max(row[j] for row in mat))
    return bullets[j]


_DATE_TAIL = re.compile(r",?\s*\b[A-Z][a-z]{2}\s+\d{4}\s*[-\u2013]\s*(?:Present|[A-Z][a-z]{2}\s+\d{4}).*$")


def _current_role(resume: Resume) -> str:
    for ln in resume.sections.get("experience", []):
        if _DATE_TAIL.search(ln):
            return _DATE_TAIL.sub("", ln).strip()
    return ""


def recommend(resume: Resume, rep, jd: str = "") -> list:
    fixes = []
    title, t_score = rep.title
    if title and t_score < 1:
        n = len(rep.matched_keywords) + len(rep.missing_keywords) + len(rep.near_keywords) + 1
        cur = _current_role(resume) or "[YOUR CURRENT TITLE, EMPLOYER]"
        fixes.append(Fix("title",
                         "Add the posting's job title as a headline under your name, next to your real current title and "
                         "one proof point. Recruiters search by title and accept a targeted headline. Do NOT rename a "
                         "past job: keep employer titles exact, with a standard equivalent in parentheses if yours is unusual.",
                         "(headline under name)", est_points=100 * WEIGHTS["K"] * (1 - t_score) / n,
                         draft=f"{title} | {cur} | [YEARS EXPERIENCE or HEADLINE RESULT]"))
    for name, sc, bullet, note, *_ in getattr(rep, "themes", []):
        if note:
            fixes.append(Fix("review", f"Theme '{name}': {note}. One model sees a fit the other does not. "
                             "Check that the best bullet shows this capability in its own words, not just shared vocabulary.",
                             bullet, est_points=0.0))
    n_b = len(rep.bullets) or 1
    bullets = resume.bullets()

    for line, ratio, _ in rep.copied:
        fixes.append(Fix("integrity",
                         f"Reword in your own words: {ratio:.0%} of this line matches the job posting verbatim. "
                         "State what YOU did (tool + context + result) instead of echoing the requirement.",
                         line, est_points=0.0))

    n_kw = len(rep.matched_keywords) + len(rep.missing_keywords) + len(rep.near_keywords)
    for kw, (form, posting) in rep.near_keywords.items():
        fixes.append(Fix("keyword",
                         f"Exact-match risk: the posting says {posting} but your resume says '{form}'. A recruiter's keyword "
                         "search matches exact wording only. Use the posting's wording where it is true for you "
                         f"(e.g. '{form} ({posting[0]})').",
                         "Skills section or the bullet that uses it", est_points=100 * WEIGHTS["K"] / max(1, n_kw)))
    for kw in rep.missing_keywords:
        host = _best_bullet(kw, jd, bullets)
        where = host or "Skills section"
        fixes.append(Fix("keyword",
                         f"'{kw}' is required but absent. Add it ONLY if you have used it: name it inside the "
                         "bullet where you used it, with context and a result. If you have not, leave it out.",
                         where, est_points=100 * WEIGHTS["K"] / max(1, n_kw)))

    for a in rep.bullets:
        gain = (100 * WEIGHTS["P"] * (1 - a.P) + 100 * WEIGHTS["E"] * (1 - a.E)) / n_b
        if gain < 0.5 and not a.weak_opener:
            continue
        s = suggest(a)
        why = ", ".join(a.missing) or "weak opener"
        fixes.append(Fix("statement", f"Strengthen this bullet; add: {why}.", a.text, gain, s["draft"]))

    for b in bullets:
        t = tighten(b.rstrip("."))
        if t != b.rstrip("."):
            fixes.append(Fix("clarity", "Join action and result into one cause->effect sentence.", b, 0.0, t))

    from .canon import fluff_in
    for ln in resume.raw.splitlines():
        hit = fluff_in(ln)
        if hit:
            fixes.append(Fix("fluff", f"Delete or replace cliche wording {hit} with a concrete fact.",
                             ln.strip(), est_points=0.0))

    if rep.format_issues:
        per = 100 * WEIGHTS["F"] * (1 - rep.scores["F"]) / len(rep.format_issues)
        fixes += [Fix("format", i, est_points=per) for i in rep.format_issues]

    order = {"integrity": 0}
    fixes.sort(key=lambda f: (order.get(f.category, 1), -f.est_points))
    return fixes


def render_fixes(fixes: list, limit: int = 15) -> str:
    if not fixes:
        return "RECOMMENDED FIXES: none"
    total = sum(f.est_points for f in fixes)
    L = [f"RECOMMENDED FIXES (priority order; potential gain ~{total:.1f} pts if all land)"]
    for i, f in enumerate(fixes[:limit], 1):
        gain = f"+{f.est_points:.1f} pts" if f.est_points else "integrity/quality"
        L.append(f"{i}. [{f.category}] ({gain}) {f.action}")
        if f.where:
            L.append(f"     at: {f.where}")
        if f.draft:
            L.append(f"     draft: {f.draft}")
    if len(fixes) > limit:
        L.append(f"... {len(fixes) - limit} more")
    return "\n".join(L)
