"""Best-fit assembly: pick bullets from the master bullet list that maximize the whole-resume score for a posting.

The objective is the same FinalScore `scan` reports (scoring.score on the assembled text), so selection optimizes
exactly what is measured. Constraints: one variant per group, a minimum number of bullets per role, and a
2-page line budget (estimated, then proved by rendering when --render is used).
"""
import math
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .parse import load
from .scoring import score

_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MASTER = os.environ.get("ATS_MASTER_FILE", str(_ROOT / "sample_master" / "MASTER_Bullet_List.md"))

_ROLE = re.compile(r"^##\s+(\d+)\.\s+(.+)$")
_SUB = re.compile(r"^###\s+(.+)$")
_ITEM = re.compile(r"^-\s+\*\*([A-Z]+\d*-[A-Z]|S\d+)\s*(?:\[([^\]]*)\])?\*\*\s+(.*)$")
_SKILL = re.compile(r"^-\s+\*\*([^*]+?):\*\*\s+(.*)$")
_NOTE = re.compile(r"\s*\[([^\]]*)\]\s*$")
_FACT = re.compile(r"[~$]?\d[\d,.]*\d\+?%?|[~$]?\d+[+%]")   # distinctive figures: 30+, 8,000+, ~100, 38.6-41.6%
_EDU = re.compile(r"University|College|Bachelor|Master|\bB\.[AS]\.|\bM\.[AS]\.", re.I)

# Line-height model in points (render.py: Calibri 11 body at 1.05 spacing, 16pt name, 14pt headings, 0.5in margins).
_LINE_PT = 11 * 1.22 * 1.05
_PAGE_PT = 10 * 72                    # 11in page minus 0.5in top and bottom margins
CPL_TEXT, CPL_BULLET = 118, 114       # characters per line, measured on the CoreWeave v9 PDF
DEFAULT_MIN_FILL = 0.94                # P and E are per-bullet averages, so the raw score prefers a short resume;
                                      # the page must be filled to this share of the budget before score decides
DEFAULT_MAX_LINES = 100.0             # 2 pages: v9 estimates 98.9 and fits; v9 + 3 lines (~102) rendered 3 pages


@dataclass
class Item:
    id: str
    group: str
    section: str        # "summary" or role number "1", "2", "3"
    tags: str
    text: str
    order: int


@dataclass
class Master:
    name: str = ""
    contact: str = ""
    roles: dict = field(default_factory=dict)     # role number -> header line
    items: list = field(default_factory=list)     # eligible Items
    excluded: list = field(default_factory=list)  # (id, reason)
    skills: list = field(default_factory=list)
    education: list = field(default_factory=list)
    certs: list = field(default_factory=list)


def _clean(text: str) -> str:
    return re.sub(r"\s*[\u2014\u2013]\s*", ", ", text).strip()


def parse_master(path: str = None) -> Master:
    if path is None:
        path = DEFAULT_MASTER
    if not os.path.exists(path):
        raise FileNotFoundError(f"Master resume bullets file not found: {path}. Please provide a path to a master bullets file (.md).")
    m = Master()
    role, sub, order, headers = None, "", 0, []
    with open(path, encoding="utf-8") as f:
        lines = f.read().splitlines()
    for ln in lines:
        r = _ROLE.match(ln)
        if r:
            role, sub = (r.group(1) if r.group(1) in "123" else None), ""
            continue
        s = _SUB.match(ln)
        if s:
            sub = s.group(1).strip()
            continue
        if not ln.startswith("- "):
            continue
        it = _ITEM.match(ln)
        if it and (role or it.group(1).startswith("S")):
            iid, tags, text = it.group(1), it.group(2) or "", it.group(3)
            order += 1
            note = _NOTE.search(text)
            if note:
                text = text[:note.start()]
            reason = ""
            if "CONFIRM" in tags or (note and note.group(1).upper().startswith("CONFIRM")):
                reason = "needs confirmation"
            elif "SPLIT" in tags:
                reason = "split variant (the combined variant covers it)"
            elif "use only for" in sub.lower():
                reason = f"group restricted: {sub}"
            elif not re.search(r"\d", text):
                reason = "no number (fails the PSO-with-numbers rule)"
            if reason:
                m.excluded.append((iid, reason))
                continue
            group = iid.split("-")[0] if "-" in iid else iid
            m.items.append(Item(iid, group, "summary" if iid.startswith("S") else role, tags, _clean(text), order))
            continue
        body = ln[2:].strip()
        if sub.startswith("Skills bank"):
            sk = _SKILL.match(ln)
            if sk:
                m.skills.append(f"{sk.group(1).strip()}: {sk.group(2).strip()}")
        elif sub.startswith("Education"):
            (m.education if _EDU.search(body) else m.certs).append(body)
        elif sub.startswith("Contact"):
            if not m.name:
                m.name = body
            else:
                m.contact = body
        elif sub.startswith("Headers"):
            headers.append(body)
    for i, h in enumerate(headers, 1):     # "Company, Place, Dates - Title" -> "Title, Company, Place, Dates"
        rest, _, title = h.rpartition(" - ")
        m.roles[str(i)] = f"{title}, {rest}" if rest else h
    return m


@dataclass
class Selection:
    ids: tuple          # chosen item ids, any order

    def key(self):
        return tuple(sorted(self.ids))


def _split_terms(body: str) -> list:
    """Split a skills line at top-level commas (commas inside parentheses stay with their term)."""
    out, depth, cur = [], 0, ""
    for ch in body:
        depth += (ch == "(") - (ch == ")")
        if ch == "," and depth == 0:
            out.append(cur.strip()); cur = ""
        else:
            cur += ch
    return [t for t in out + [cur.strip()] if t]


def select_skills(lines: list, jd: str, tags: dict = None, log: list = None) -> list:
    """Keep the master skills-bank terms the posting asks for, so the skills section is chosen, not dumped.
    A term is kept when it contains an approved posting keyword (tags "keywords", any listed wording; else the
    auto-extracted keywords), or when the term or one of its parenthetical items appears in the posting text.
    A line whose category names a keyword keeps all its terms. Lines are ordered by keyword hits; every decision is
    logged as (category, term, kept, reason)."""
    from .scoring import jd_keywords
    variants = [v.strip() for k in (tags or {}).get("keywords", []) for v in k.split("|") if v.strip()]
    if not variants:
        variants = sorted(jd_keywords(jd))
    pats = [(v, re.compile(rf"(?<![\w-]){re.escape(v)}(?![\w-])", re.I)) for v in variants]
    jd_low = jd.lower()
    log = log if log is not None else []

    def in_jd(text):
        t = text.strip().lower()
        return len(t) >= 3 and re.search(rf"(?<![\w-]){re.escape(t)}(?![\w-])", jd_low)

    ranked = []
    for n, ln in enumerate(lines):
        cat, _, body = ln.partition(":")
        cat_hit = next((v for v, p in pats if p.search(cat)), None)
        kept, hits = [], 0
        for term in _split_terms(body):
            kw = next((v for v, p in pats if p.search(term)), None)
            base = re.sub(r"\(.*?\)", "", term)
            parts = [base] + [x for g in re.findall(r"\((.*?)\)", term) for x in g.split(",")]
            jd_part = next((x.strip() for x in parts if in_jd(x)), None)
            if kw:
                reason = f"keyword '{kw}'"
            elif jd_part:
                reason = f"posting text '{jd_part}'"
            elif cat_hit:
                reason = f"category matches keyword '{cat_hit}'"
            else:
                reason = "no posting match"
            ok = reason != "no posting match"
            hits += bool(kw or jd_part)
            if ok:
                kept.append(term)
            log.append((cat.strip(), term, ok, reason))
        if kept:
            ranked.append((-hits, n, f"{cat.strip()}: {', '.join(kept)}"))
    return [ln for _, _, ln in sorted(ranked)]


class BestFit:
    def __init__(self, master: Master, jd: str, headline: str, skills: list = None, max_lines: float = None,
                 min_per_role: int = 2, max_summary: int = 4, require=(), exclude=(), tags: dict = None,
                 min_fill: float = DEFAULT_MIN_FILL):
        self.m, self.jd, self.headline, self.tags = master, jd, headline, tags
        self.skill_log = []   # (category, term, kept, reason)
        self.skills = skills or select_skills(master.skills, jd, tags, self.skill_log)
        self.min_per_role, self.max_summary = min_per_role, max_summary
        self.require = set(require)
        self.pool = [i for i in master.items if i.id not in set(exclude)]
        self.by_id = {i.id: i for i in self.pool}
        missing = self.require - set(self.by_id)
        if missing:
            raise SystemExit(f"--require ids not eligible in the master: {sorted(missing)}")
        self.budget = max_lines or DEFAULT_MAX_LINES
        self.min_lines = self.budget * min_fill
        self._cache = {}
        self.log = []    # (action, detail, score)

    # ------------------------------------------------------------------ text
    def assemble(self, ids) -> str:
        chosen = sorted((self.by_id[i] for i in ids), key=lambda i: i.order)
        summ = " ".join(i.text for i in chosen if i.section == "summary")
        L = [self.m.name, self.headline, self.m.contact, "", "SUMMARY", summ, "", "EXPERIENCE"]
        for r, head in self.m.roles.items():
            bl = [i for i in chosen if i.section == r]
            if bl:
                L += [head] + ["- " + i.text for i in bl] + [""]
        L += ["SKILLS"] + list(self.skills) + ["", "EDUCATION"] + self.m.education + ["", "CERTIFICATIONS"] + self.m.certs
        return "\n".join(L) + "\n"

    def lines(self, ids) -> float:
        return est_lines(self.assemble(ids))

    # ------------------------------------------------------------------ objective
    def evaluate(self, ids):
        k = tuple(sorted(ids))
        if k not in self._cache:
            fd, p = tempfile.mkstemp(suffix=".txt")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(self.assemble(ids))
            try:
                rep = score(load(p), self.jd, self.tags)
            finally:
                os.remove(p)
            self._cache[k] = (rep.final, dict(rep.scores))
        return self._cache[k]

    # ------------------------------------------------------------------ constraints
    def _ok(self, ids) -> bool:
        groups = [self.by_id[i].group for i in ids]
        if len(groups) != len(set(groups)):
            return False
        summ = [self.by_id[i] for i in ids if self.by_id[i].section == "summary"]
        if len(summ) > self.max_summary:
            return False
        seen = set()
        for it in summ:                       # summary blocks may not restate the same figure (30+ years, 8,000+ users)
            facts = set(_FACT.findall(it.text))
            if facts & seen:
                return False
            seen |= facts
        return self.lines(ids) <= self.budget

    def _count(self, ids, section):
        return sum(self.by_id[i].section == section for i in ids)

    def _floors(self, ids) -> bool:
        if self._count(ids, "summary") < 1:
            return False
        return all(self._count(ids, r) >= self.min_per_role for r in self.m.roles)

    def _removable(self, ids, iid):
        it = self.by_id[iid]
        if iid in self.require:
            return False
        floor = 1 if it.section == "summary" else self.min_per_role
        return self._count(ids, it.section) > floor

    # ------------------------------------------------------------------ search
    def _kw_count(self, iid) -> int:
        """Posting keywords (tags 'keywords', any listed wording; else auto-extracted) a master item names."""
        if not hasattr(self, "_kw_pats"):
            from .scoring import jd_keywords
            spec = [k for k in (self.tags or {}).get("keywords", [])] or sorted(jd_keywords(self.jd))
            self._kw_pats = [[re.compile(rf"(?<![\w-]){re.escape(v.strip())}(?![\w-])", re.I) for v in k.split("|") if v.strip()]
                             for k in spec]
        return sum(any(p.search(self.by_id[iid].text) for p in pats) for pats in self._kw_pats)

    def _closeness(self, iid) -> float:
        """Best semantic similarity of a master item to any posting requirement line."""
        if not hasattr(self, "_req_lines"):
            from .scoring import jd_body, jd_themes
            self._req_lines = [ln for _, lines in jd_themes(jd_body(self.jd)) for ln in lines] or [self.jd]
            self._close = {}
        if iid not in self._close:
            from .similarity import sim_matrix
            m, _ = sim_matrix(self._req_lines, [self.by_id[iid].text])
            self._close[iid] = max((row[0] for row in m), default=0.0)
        return self._close[iid]

    def _tie_key(self, new, cur, scores) -> tuple:
        """Owner's tie-break for moves with the same FinalScore: most keyword + evidence points (the K and E terms of
        FinalScore), then most posting keywords in the incoming items, then the incoming items closest in meaning."""
        from .scoring import WEIGHTS
        incoming = sorted(set(new) - set(cur))
        return (round(WEIGHTS["K"] * scores["K"] + WEIGHTS["E"] * scores["E"], 9),
                sum(self._kw_count(i) for i in incoming),
                max((self._closeness(i) for i in incoming), default=0.0))

    def _best(self, moves, cur):
        best = None
        for action, new in moves:
            if not self._ok(new):
                continue
            f, s = self.evaluate(new)
            if best is None or f > best[0] + 1e-9:
                best = (f, action, new, s)
            elif abs(f - best[0]) <= 1e-9 and self._tie_key(new, cur, s) > self._tie_key(best[2], cur, best[3]):
                best = (f, action, new, s)
        return best[:3] if best else None

    def run(self) -> tuple:
        ids = set(self.require)
        # summary last: a summary scored on an empty page is judged against the posting alone, not against the bullets
        # it will introduce (it picked a security summary over an AI one that scored higher once bullets were in)
        sections = list(self.m.roles) + ["summary"]
        # seed: fill each section to its floor, best score first (even if the score dips: roles cannot be empty)
        for sec in sections:
            floor = 1 if sec == "summary" else self.min_per_role
            while self._count(ids, sec) < floor:
                moves = [(f"seed {i.id}", ids | {i.id}) for i in self.pool if i.section == sec and i.id not in ids]
                b = self._best(moves, ids)
                if not b:
                    raise SystemExit(f"cannot seed section {sec} within the line budget")
                ids = set(b[2])
                self.log.append((b[1], f"{self.lines(ids):.1f} lines", b[0]))
        # fill: add the best-scoring item that fits until the page reaches min_lines (score alone would stop short)
        while self.lines(ids) < self.min_lines:
            moves = [(f"fill {i.id}", ids | {i.id}) for i in self.pool if i.id not in ids]
            b = self._best(moves, ids)
            if not b:
                break
            ids = set(b[2])
            self.log.append((b[1], f"{self.lines(ids):.1f} lines", b[0]))
        floor = min(self.min_lines, self.lines(ids))
        cur, _ = self.evaluate(ids)
        # local search: best add / swap / remove until nothing improves the whole-resume score. Swaps may cross
        # roles (each role keeps its floor); when the incoming item does not fit, the cheapest other item goes too.
        while True:
            cost = {x: self.evaluate(ids - {x})[0] for x in ids if self._removable(ids, x)}
            cheap = sorted(cost, key=lambda x: -cost[x])          # least score lost first
            moves = [(f"add {i.id}", ids | {i.id}) for i in self.pool if i.id not in ids]
            moves += [(f"remove {x}", ids - {x}) for x in cost]
            for out in sorted(ids - self.require):
                for i in self.pool:
                    if i.id in ids:
                        continue
                    new = (ids - {out}) | {i.id}
                    if not self._floors(new):
                        continue
                    if self.lines(new) > self.budget:
                        extra = next((x for x in cheap if x != out and self._floors(new - {x})), None)
                        if extra is None:
                            continue
                        moves.append((f"swap {out} + {extra} -> {i.id}", new - {extra}))
                    else:
                        moves.append((f"swap {out} -> {i.id}", new))
            b = self._best([(a, n) for a, n in moves if self.lines(n) >= floor], ids)
            if not b or b[0] <= cur + 1e-6:
                break
            cur, ids = b[0], set(b[2])
            self.log.append((b[1], f"{self.lines(ids):.1f} lines", cur))
        return ids, cur

    def unparsed(self, ids, rendered_path: str) -> list:
        """Chosen bullets the parser does not read back intact from the rendered file (e.g. a wrapped line that
        starts or ends with a date is taken for a job header, splitting the bullet; real ATS parsers do the same)."""
        squash = lambda t: re.sub(r"\s+", "", t)
        got = {squash(b) for b in load(rendered_path).bullets()}
        return [i for i in sorted(ids) if self.by_id[i].section != "summary" and squash(self.by_id[i].text) not in got]

    def ban(self, bad: list, reason: str):
        hit = set(bad) & self.require
        if hit:
            raise SystemExit(f"required ids fail the render parse check: {sorted(hit)}")
        self.pool = [i for i in self.pool if i.id not in set(bad)]
        self.m.excluded += [(i, reason) for i in bad]
        self.log += [(f"render parse: ban {i}", reason, float("nan")) for i in bad]

    def shrink(self, ids) -> tuple:
        """Drop the item whose removal costs the least score (used when the render overflows the page limit)."""
        moves = [(f"render overflow: remove {i}", ids - {i}) for i in sorted(ids) if self._removable(ids, i)]
        best = None
        for action, new in moves:
            f, _ = self.evaluate(new)
            if best is None or f > best[0]:
                best = (f, action, new)
        if not best:
            raise SystemExit("render overflows and nothing is removable")
        self.log.append((best[1], f"{self.lines(best[2]):.1f} lines", best[0]))
        self.budget = min(self.budget, self.lines(best[2]))
        return set(best[2]), best[0]


def est_lines(text: str) -> float:
    """Estimated page height in body-line units for render.py's layout."""
    pts, section, first = 0.0, "", True
    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            continue
        if first:
            pts += 16 * 1.22 + 2
            first = False
        elif s in ("SUMMARY", "EXPERIENCE", "SKILLS", "EDUCATION", "CERTIFICATIONS"):
            section = s
            pts += 14 * 1.22 + 12 + 4
        elif s.startswith("- "):
            pts += math.ceil(len(s) / CPL_BULLET) * _LINE_PT + 2
        elif section == "EXPERIENCE":
            pts += math.ceil(len(s) / CPL_TEXT) * _LINE_PT + 6 + 2
        else:
            pts += math.ceil(len(s) / CPL_TEXT) * _LINE_PT + 2
    return pts / _LINE_PT


def write_log(path, bf: BestFit, ids, final, scores, baseline=None, render_rep=None):
    chosen = sorted((bf.by_id[i] for i in ids), key=lambda i: i.order)
    L = ["# Best-fit selection", "", f"FinalScore **{final:.1f}**  " +
         "  ".join(f"{k}={v:.2f}" for k, v in scores.items()),
         f"Estimated length: {bf.lines(ids):.1f} lines (fill floor {bf.min_lines:.1f}, budget {bf.budget:.1f})", ""]
    if baseline:
        bfinal, bscores = baseline
        L += ["## Against baseline", "", "| | baseline | best-fit | change |", "|---|---|---|---|",
              f"| Final | {bfinal:.1f} | {final:.1f} | {final - bfinal:+.1f} |"]
        for k in scores:
            d = scores[k] - bscores.get(k, 0)
            flag = "  REGRESSION > 0.02" if d < -0.02 else ""
            L.append(f"| {k} | {bscores.get(k, 0):.2f} | {scores[k]:.2f} | {d:+.2f}{flag} |")
        L.append("")
    L += ["## Chosen", ""]
    for sec in ["summary"] + list(bf.m.roles):
        items = [i for i in chosen if i.section == sec]
        if items:
            L.append(f"**{'Summary' if sec == 'summary' else bf.m.roles[sec]}**")
            L += [f"- {i.id} [{i.tags}]" for i in items]
            L.append("")
    L += ["## Steps (whole-resume score after each accepted move)", ""]
    L += [f"{n}. {a} -> {f:.2f} ({d})" for n, (a, d, f) in enumerate(bf.log, 1)]
    if bf.skill_log:
        L += ["", "## Skills (selected from the master skills bank)", ""]
        L += [f"- {'KEEP' if ok else 'drop'} [{cat}] {term}: {why}" for cat, term, ok, why in bf.skill_log]
    L += ["", "## Not eligible", ""] + [f"- {i}: {r}" for i, r in bf.m.excluded]
    if render_rep:
        L += ["", "## Render gates", ""] + [f"- {g.id} {'PASS' if g.ok else 'FAIL'} {g.name} {g.detail}"
                                            for g in render_rep.gates]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
