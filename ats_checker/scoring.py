"""Composite deterministic score: Final = 100*(.25K + .25S + .20P + .20E + .10F)."""
import re
from functools import lru_cache
from dataclasses import dataclass, field
from .atomize import atomize
from .canon import skills_in, ontology, skill_surfaces, term_pattern
from .copycheck import copied_lines
from .parse import Resume, NONASCII_BULLET, typographic_chars
from .pso import analyze
from .similarity import theme_scores

WEIGHTS = {"K": .25, "S": .25, "P": .20, "E": .20, "F": .10}
TARGETS = {"K": .95, "S": .90, "P": .90, "E": .85, "F": .95}
_ACRO = re.compile(r"\b[A-Z][A-Z0-9+#/]{1,}\b")
_REQ_LINE = re.compile(r"^\s*(?:[-*•▪●◦‣·–]|\d+[.)])\s+(.*\S)")
HEADLINE_MAX = 120  # guidance: one-line headline, ~60-120 characters (vendor advice, not a measured limit)
_ACRO_SKIP = {"AND", "OR", "THE", "USA", "EOE", "US", "UK", "ASAP", "FAQ", "IT"}
# An all-capitals word that is a very common English word ("JOB", "OK") is a heading or field value (same Zipf 5.0
# line as the taxonomy matcher's COMMON_ZIPF).
COMMON_ZIPF_EN = 5.0
# A two-letter code in a location ("New York, NY", "Remote / NJ / NY / CA") is a state or province (ISO 3166-2 via
# pycountry), not a skill; the same letters elsewhere ("AR glasses") still count.
_PLACE_CTX = r"(?:[A-Z][a-z]+,\s*{c}\b|\b{c}\s*/|/\s*{c}\b)"


@lru_cache(maxsize=1)
def _region_codes() -> frozenset:
    try:
        import pycountry
    except ImportError:
        return frozenset()
    return frozenset(s.code.split("-")[1] for cc in ("US", "CA") for s in pycountry.subdivisions.get(country_code=cc))


def _place_only(jd: str, code: str) -> bool:
    """True when a state or province code appears in the posting only as part of a location."""
    return code in _region_codes() and not [
        m for m in re.finditer(rf"\b{code}\b", jd)
        if not re.search(_PLACE_CTX.format(c=code), jd[max(0, m.start() - 30):m.end() + 3])]


def jd_acronyms(jd: str) -> set:
    """All-capitals terms in the posting that may name a skill the taxonomy does not hold yet. Left out: a common
    English word written in capitals ("JOB", "OK"), a term the taxonomy knows only as a job title ("CEO"), and a
    state or province code used as a location."""
    from . import taxonomy as tx
    out = set()
    for a in set(_ACRO.findall(jd)) - _ACRO_SKIP:
        if "/" not in a and _zipf_en(a) >= COMMON_ZIPF_EN:
            continue
        if _place_only(jd, a):
            continue
        if tx.available() and (hits := tx.lookup(a)) and all(h[2] == "title" for h in hits):
            continue
        out.add(a.lower())
    return out


def _zipf_en(word: str) -> float:
    try:
        from wordfreq import zipf_frequency
    except ImportError:
        return 0.0
    return zipf_frequency(word.lower(), "en")


@dataclass
class Report:
    scores: dict
    final: float
    backend: str
    missing_keywords: list
    matched_keywords: list
    bullets: list = field(default_factory=list)
    copied: list = field(default_factory=list)
    format_issues: list = field(default_factory=list)
    fluff: list = field(default_factory=list)
    review_flags: list = field(default_factory=list)
    below_target: list = field(default_factory=list)
    themes: list = field(default_factory=list)
    prose_s: float = 0.0       # prose-to-prose similarity S (reference only when a concept map is used)
    concepts: list = field(default_factory=list)       # [TagResult]
    concept_themes: list = field(default_factory=list)  # [(theme, score, covered, counted)]
    near_keywords: dict = field(default_factory=dict)  # {keyword: (wording in resume, [wording in posting])}
    adjacent: dict = field(default_factory=dict)  # {keyword: (resume phrase, score, method)}: owner approves, never in K
    title: tuple = ("", 0.0)  # (target title from the posting, headline alignment 0/0.5/1)
    via_concept: dict = field(default_factory=dict)  # {keyword: (same|narrower, resume wording, path)}: counted in K
    tiers: dict = field(default_factory=dict)  # {keyword: stated|structural|preferred|mentioned}: display only, not in K
    matched_surfaces: dict = field(default_factory=dict)  # {keyword: approved wording actually found in resume}


# Headings that open the actual role description; everything before is employer marketing.
_ROLE_START = re.compile(
    r"^\s*(?:you are|the role|about the role|the work|what you(?:'|’)ll do|what you will do|your role|"
    r"responsibilities|key responsibilities|job description|position summary|role overview|"
    r"qualifications|requirements)\b[^\n]*$", re.I | re.M)


# A heading that opens employer, pay, benefits or legal text: skipped until the next role heading. Team sections
# ("About the team") stay: they describe the work.
_SKIP_HEAD = re.compile(
    r"^\s*(?:about (?!the role\b|this role\b|the position\b|the job\b|you\b|the team\b|our team\b)|who we are|"
    r"our (?:story|mission|values|culture|commitment|benefits)\b|life at\b|why (?:join|work)\b|what we offer|"
    r"what(?:'|’)?s in it for you|perks|(?:additional |financial )?benefits|compensation|total rewards|"
    r"(?:base |annual )?(?:pay|salary)\b|pay transparency|equity\b|time off|how [\w ]+ supports|(?:remote|hybrid)[- ]first|"
    r"equal (?:employment )?opportunity|eeo\b|diversity|inclusion|accommodation|what (?:is|’s|'s) not required|not required|"
    r"how (?:it works|to apply)\b|(?:the )?(?:application|hiring|interview|recruiting) process\b|next steps\b)",
    re.I)
# A lead-in that hands off to a list of the role's tasks ("Experts in our network contribute to:", "You will:"): the
# list is role text even under an "About ..." heading.
_TASK_LEAD = re.compile(r"\b(?:contribute to|you will|you(?:'|’)ll|you(?:'|’)ll be|responsible for|work on|duties include)\s*:\s*\**\s*$",
                        re.I)
# A line that is pay, legal or process text wherever it sits (postings often put it in unheaded paragraphs).
_BOILER = re.compile(
    r"(?:\b(?:pay|salary|wage|compensation) (?:range|transparency)|[$£€]\s?\d[\d,]*(?:\.\d+)?\s?[-–—]|\b(?:USD|CAD|GBP|EUR)\b"
    r"|equal (?:employment )?opportunity|reasonable accommodation|e-verify|background check|visa sponsorship|"
    r"regardless of (?:race|age|sex)|\bprotected (?:veteran|characteristic)|\b401\(?k\)?|medical, dental|"
    r"privacy (?:notice|policy)|^\s*#\w+-\w+)", re.I)
# A line that says what the role does NOT need ("You do not need deep coding experience").
_NEG_LINE = re.compile(r"^\s*(?:[-*•]\s*)?(?:you (?:do not|don(?:'|’)t) need|this is not|it(?:'|’)?s not|not a )\b", re.I)


def jd_body(jd: str) -> str:
    """The role description only: drop the employer pitch that precedes it (keep everything if there is no marker),
    then employer / pay / benefits / legal / application-process sections, boilerplate lines and "you do not need"
    lines anywhere after. A task-list lead-in ("contribute to:") reopens role text inside a skipped section."""
    m = _ROLE_START.search(jd)
    lines = (jd[m.start():] if m else jd).splitlines()
    out, skip = [], False
    for i, ln in enumerate(lines):
        st = ln.strip()
        nxt = next((x.strip() for x in lines[i + 1:] if x.strip()), "")
        short = 0 < len(st.split()) <= 8 and not re.search(r"[.?!,;]$", st)
        if short and _SKIP_HEAD.match(st.lstrip("#*- ")):
            skip = True
            continue
        if short and (_ROLE_START.match(st) or (_is_heading(st, nxt) and _REQ_HEAD.search(st))) or _TASK_LEAD.search(st):
            skip = False
        if skip or _BOILER.search(st) or _NEG_LINE.match(st):
            continue
        out.append(ln)
    return "\n".join(out)


# Lines that are not requirements and must not be scored against a resume:
#  - list lead-ins ("Familiarity across some of the following is expected:"): the items below them are the requirement
#  - contrast / negation lines ("This is not a role about managing AI adoption")
_NOT_REQ = re.compile(r"(?:\bthe following\b[^.]*:?\s*$|:\s*$|^\s*(?:this is not|it(?:'|\u2019)?s not|you are not|not a )\b)", re.I)


def _is_heading(line: str, nxt: str) -> bool:
    w = line.split()
    return (0 < len(w) <= 6 and not re.search(r"[.?!,;]$", line) and not _REQ_LINE.match(line)
            and bool(nxt) and len(nxt.split()) > len(w))


def jd_themes(jd: str) -> list:
    """Group the posting's lines under the short heading that precedes them -> [(heading, [lines])].
    Falls back to one theme holding every requirement line when the posting has no headings."""
    lines = [ln.strip() for ln in jd.splitlines() if ln.strip()]
    themes, cur, colon = [], None, False
    for i, ln in enumerate(lines):
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        bare = ln.strip("*# ")
        # under a colon heading whose items are fragments ("What we're looking for:" / "Professional experience in
        # ... MLOps"), a short unmarked line ("Strong communication skills") is one more item, not a new heading.
        # After sentence items ("You Are:" / "A builder who ships fast."), a short line is a heading as usual.
        marked = bare.endswith(":") or ln.startswith(("#", "**"))
        item = colon and not marked and cur and cur[1] and not re.search(r"[.!?]$", lines[i - 1])
        if _is_heading(ln, nxt) and not item:
            cur, colon = (bare.rstrip(":"), []), bare.endswith(":")
            themes.append(cur)
        elif cur is not None:
            m = _REQ_LINE.match(ln)
            body = m.group(1) if m else ln
            cur[1].extend(s.strip() for s in re.split(r"(?<=[.!?])\s+", body)
                          if len(s.split()) >= 3 and not _NOT_REQ.search(s.strip()))
    themes = [t for t in themes if t[1]]
    return themes or [("Requirements", jd_requirements(jd))]


# "Familiarity across SOME of the following": everything after it is an any-of pool, not a must-have list.
_ANY_OF = re.compile(r"\b(?:some|any|one or more) of the following\b", re.I)


_TOOL_FAMILIARITY = re.compile(r"\b(?:comfortable working with|familiarity (?:across|with)|experience with)\b[^.]{0,60}\b(?:tools?|platforms?)\b", re.I)


# Importance read from the posting's own wording and structure (never from market demand):
#   stated      the posting says it is required ("must", "required", "essential") or it is in the job title
#   structural  it sits under a requirements/qualifications heading, or the posting repeats it
#   preferred   it appears only under a preferred / nice-to-have heading or in a "preferred" / "a plus" sentence
#   mentioned   anything else
_STATED = re.compile(r"\b(?:must|required|requirement|essential|mandatory)\b", re.I)
_PREF_SENT = re.compile(r"\b(?:preferred|nice[- ]to[- ]have|a plus|bonus|desired|ideally)\b", re.I)
_PREF_HEAD = re.compile(r"\b(?:preferred|nice[- ]to[- ]have|bonus|desired|ideal|plus)\b", re.I)
_REQ_HEAD = re.compile(r"\b(?:require|qualification|must|minimum|basic|what you(?:'|’)?ll need|what you bring|"
                       r"what we(?:'|’)?re looking for|who you are|you have|experience|skills)\w*", re.I)


def keyword_tiers(jd: str, keywords) -> dict:
    title = jd_title(jd).lower()
    lines = [ln.strip() for ln in jd.splitlines() if ln.strip()]
    sections, head = [], ""
    for i, ln in enumerate(lines):
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if _is_heading(ln, nxt):
            # a short item line ("Experience with Terraform") can look like a heading; its words still count
            # under the section it sits in
            sections.append((head, ln))
            words = [w for w in re.findall(r"[A-Za-z][\w'’-]*", ln) if len(w) >= 4]
            if (ln.endswith(":") or all(w[0].isupper() for w in words)
                    or re.match(r"(?:required|preferred|minimum|basic|desired)\b", ln, re.I)):
                head = ln
            continue
        for sent in re.split(r"(?<=[.!?;])\s+", ln):
            sections.append((head, sent))
    out = {}
    for k in keywords:
        pat = term_pattern(k)
        hits = [(h, s) for h, s in sections if pat.search(s)]
        if (title and pat.search(title)) or any(_STATED.search(s) for _, s in hits):
            out[k] = "stated"
        elif hits and all(_PREF_HEAD.search(h) or _PREF_SENT.search(s) for h, s in hits):
            out[k] = "preferred"
        elif len(hits) >= 2 or any(_REQ_HEAD.search(h) and not _PREF_HEAD.search(h) for h, _ in hits):
            out[k] = "structural"
        else:
            out[k] = "mentioned"
    return out


_TITLE_LINE = re.compile(r"^\s*(?:role|job title|title|position)\s*:\s*(.+)$", re.I | re.M)


def jd_title(jd: str) -> str:
    """The posting's job title from a 'Role:' / 'Title:' line, without company or team qualifiers."""
    m = _TITLE_LINE.search(jd)
    if not m:
        return ""
    t = re.split(r"\s+[-\u2013\u2014|]\s+", m.group(1).strip())[0]
    return t.split(",")[0].strip()


def title_alignment(resume: Resume, title: str) -> float:
    """1.0 if the target title sits in the headline block (top of the resume), 0.5 if most of its words do."""
    if not title:
        return 0.0
    head = " ".join([ln for ln in resume.raw.splitlines() if ln.strip()][:8]).lower()
    t = title.lower()
    if t in head:
        return 1.0
    try:
        from rapidfuzz import fuzz
        if fuzz.partial_ratio(t, head) >= 90:
            return 1.0
    except ImportError:
        pass
    words = [w for w in re.findall(r"[a-z]{3,}", t)]
    hit = sum(w in head for w in words) / len(words) if words else 0.0
    return 0.5 if hit >= 0.75 else 0.0


def jd_requirements(jd: str) -> list:
    reqs = [m.group(1) for ln in jd.splitlines() if (m := _REQ_LINE.match(ln))]
    if not reqs:
        reqs = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n", jd) if len(s.split()) >= 5]
    return reqs


def jd_concepts(jd: str) -> dict:
    """{posting wording (normalized): concept ids} for public-taxonomy concepts the posting names (O*NET, ESCO,
    Stack Exchange, NICE, ...); {} when the taxonomy has not been built. Wordings the hand ontology already knows are
    left to it, so one posting term never counts twice."""
    from . import taxonomy as tx
    if not tx.available():
        return {}
    from .canon import _alias_map
    known = _alias_map()
    out = {}
    for m in tx.concepts_in(jd):
        if m.norm not in known and not _place_only(jd, m.surface):
            out.setdefault(m.norm, set()).update(m.ids)
    return out


def jd_keywords(jd: str) -> set:
    kw = set(skills_in(jd))
    kw |= jd_acronyms(jd)
    kw |= set(jd_concepts(jd))
    return kw


def concept_credit(want: set, matched: set, jd: str, resume_text: str, kw_spec: list) -> dict:
    """Posting keywords the resume satisfies through the taxonomy rather than the posting's exact wording:
    {keyword: (how, resume wording, path)}. how is 'same' (an alias of the same concept: k8s / Kubernetes) or
    'narrower' (the resume names a narrower concept: SOC 2 for regulatory compliance; never the reverse)."""
    from . import taxonomy as tx
    if not tx.available():
        return {}
    ids = {k: set(v) for k, v in jd_concepts(jd).items()}
    for spec in kw_spec:
        k = spec.split("|")[0]
        for v in spec.split("|"):
            ids.setdefault(k, set()).update(c for c, *_ in tx.lookup(v))
    found = tx.concepts_in(resume_text)
    out = {}
    for k in sorted(want - matched):
        if not ids.get(k):
            continue
        for m in found:
            hit = tx.satisfies(m.ids, ids[k])
            if hit:
                out[k] = (hit[0], m.surface, hit[1])
                break
    return out


def fuzzy_variant(keyword: str, words: set):
    """RapidFuzz near-miss (typo/spelling variant) of a single-token keyword in the resume."""
    if " " in keyword or len(keyword) < 5:
        return None
    try:
        from rapidfuzz import process, fuzz
    except ImportError:
        return None
    hit = process.extractOne(keyword.lower(), list(words), scorer=fuzz.ratio, score_cutoff=90)
    return hit[0] if hit else None


def format_score(r: Resume):
    issues, pen = [], 0.0
    if NONASCII_BULLET.search(r.raw):
        issues.append("decorative bullet characters; use a round bullet or '-' (ATS-safe)"); pen += .15
    if r.raw.count("\t") > 3:
        issues.append("tabs suggest table/column layout"); pen += .2
    typo = typographic_chars(r.raw)
    if typo:
        issues.append(f"typographic characters ({', '.join(typo)}) that some ATS mis-parse; render converts them to "
                      "plain ASCII"); pen += .05
    if re.search(r"\|.*\|.*\|", r.raw):
        issues.append("pipe-delimited table-like text"); pen += .15
    if not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", r.raw):
        issues.append("no machine-readable email found"); pen += .1
    for ln in r.sections.get("header", [])[1:]:      # line 0 is the name; contact lines carry an email/phone
        if len(ln.strip()) > HEADLINE_MAX and not re.search(r"@|\d{3}[-) .]\d{3}", ln):
            issues.append(f"headline is {len(ln.strip())} characters (max {HEADLINE_MAX}) and wraps to a second "
                          "line; keep the headline on one line")
            pen += .05
    for s in ("experience", "education", "skills"):
        if s not in r.sections:
            issues.append(f"missing standard section heading: {s}"); pen += .15
    if re.search(r"[\U0001F300-\U0001FAFF☀-➿]", r.raw):
        issues.append("emoji/dingbat characters"); pen += .2
    if any(re.search(r"\b\d{1,2}/\d{1,2}/\d{2}\b", ln) for ln in r.raw.splitlines()):
        issues.append("ambiguous dates; use MM/YYYY or MMM YYYY"); pen += .1
    return max(0.0, 1 - pen), issues


def score(resume: Resume, jd: str = "", tags: dict = None, adjacency: bool = False) -> Report:
    from .jd_parser import strip_posting_meta
    jd = strip_posting_meta(jd)
    jd_full = jd
    title = jd_title(jd)
    jd = jd_body(jd)
    atoms = [a for b in resume.bullets() for a in atomize(b)]
    ans = [analyze(a) for a in atoms]
    P = sum(a.P for a in ans) / len(ans) if ans else 0.0
    E = sum(a.E for a in ans) / len(ans) if ans else 0.0
    F, issues = format_score(resume)

    want = jd_keywords(jd) if jd else set()
    # Posting-specific keyword list (tags file "keywords"): replaces auto-extraction, which only knows ontology skills
    # and acronyms and so misses business postings (adoption, KPIs, cost-to-serve). Each entry: "term" or
    # "term|variant|variant" (any listed wording counts as an exact match).
    kw_spec = [k.lower() for k in (tags or {}).get("keywords", [])]
    if jd and kw_spec:
        want = {k.split("|")[0] for k in kw_spec}
    words = {w.lower() for w in re.findall(r"[A-Za-z0-9+#/]+", resume.raw)}
    # Exact wording only. A recruiter's keyword search must match the posting's own words exactly (Greenhouse talent
    # filtering: "the keyword ... must exactly match the keyword in the application"), so an alias (k8s for kubernetes)
    # or a typo variant does NOT count toward K. It is reported as a near-miss with the wording to use instead.
    surf = {}
    for canon, forms in skill_surfaces(jd).items():
        surf.setdefault(canon.lower(), set()).update(forms)
    for a in jd_acronyms(jd):
        surf.setdefault(a, set()).add(a)
    if kw_spec:
        surf = {k.split("|")[0]: set(k.split("|")) for k in kw_spec}
    for k in want:
        surf.setdefault(k, {k})
    matched = sorted(k for k in want if any(term_pattern(s).search(resume.raw) for s in surf[k]))
    matched_surfaces = {}
    for k in matched:
        for form in sorted(surf[k], key=lambda s: (s.lower() != k.lower(), len(s))):
            match = term_pattern(form).search(resume.raw)
            if match:
                matched_surfaces[k] = match.group(0)
                break
    in_resume = skill_surfaces(resume.raw)
    # Owner-defined equivalences (ontology "implies"): running a local LLM means using a GPU, so the posting's "gpu" is
    # credited when the resume names an LLM. Reported in the matched list so the credit is visible.
    for kw, implied_by in ontology().get("implies", {}).items():
        if kw in want and kw not in matched and any(s in in_resume for s in implied_by):
            matched = sorted(matched + [kw])
    # Taxonomy credit: parser-based ATS map both documents to skill IDs, so an alias or a narrower concept counts
    # (reported separately, because a recruiter's exact-wording search would still miss it)
    via_concept = {k: ("same", sorted(in_resume[k])[0], [k]) for k in want - set(matched) if k in in_resume}
    if jd:
        via_concept.update(concept_credit(want, set(matched) | set(via_concept), jd, resume.raw, kw_spec))
    matched = sorted(set(matched) | set(via_concept))
    near = {}
    for k in sorted(want - set(matched)):
        form = (sorted(in_resume[k])[0] if k in in_resume else k if k in words else fuzzy_variant(k, words))
        if form:
            near[k] = (form, sorted(surf[k]))
    # any-of pool: the posting asks for SOME of a list, so require half of it (ceil(n/2)), not all
    m_any = _ANY_OF.search(jd)
    pool = jd_keywords(jd[m_any.start():]) if m_any and not kw_spec else set()
    pool_hit = len(pool & set(matched))
    need = -(-len(pool) // 2)
    required = want - pool
    missing = sorted(((required - set(matched)) | (pool - set(matched) if pool_hit < need else set())) - set(near))
    # Adjacency (stems, then MiniLM): missing keywords the resume states in other words. Report only; the
    # owner approves a wording by adding it to the posting keyword list. Off inside the bestfit search (cost).
    adjacent = {}
    if adjacency and missing:
        from .adjacency import adjacent_keywords
        lines = resume.bullets() + [ln for sec in ("summary", "skills") for ln in resume.sections.get(sec, [])]
        adjacent = adjacent_keywords(missing, surf, lines)
        missing = [k for k in missing if k not in adjacent]
    t_score = title_alignment(resume, title) if jd else 0.0
    # the posting's own title counts as one more keyword (recruiters search by title)
    got = len(required & set(matched)) + min(pool_hit, need) + (t_score if title else 0)
    K = got / (len(required) + need + (1 if title else 0)) if want else 0.0

    S, backend, themes = 0.0, "none", []
    prose_s, concept_themes, concept_tags = 0.0, [], []
    # S reads the whole document: bullets plus the summary and skills lines (P and E still judge bullets only)
    evidence = atoms + [ln.strip() for sec in ("summary", "skills") for ln in resume.sections.get(sec, [])
                        if len(ln.split()) >= 4]
    if jd and evidence:
        S, backend, themes = theme_scores(jd_themes(jd), evidence)
        # Breadth requirements ("comfortable working with AI tools across ...") are satisfied by COVERAGE of the named
        # tools, not by one sentence resembling the requirement. A list can never embed close to a sentence, so for
        # tool-familiarity themes use the same exact-wording coverage K already measures (any-of pool: ceil(n/2)).
        if pool and need:
            cov = min(1.0, pool_hit / need)
            shown = ", ".join(sorted(pool & set(matched)))[:100]
            for i, t in enumerate(themes):
                text = t[0] + " " + " ".join(ln for ln, _, _ in t[4])
                if _TOOL_FAMILIARITY.search(text) and cov > t[1]:
                    detail = [(ln, max(sc, cov), f"skills coverage {pool_hit}/{len(pool)}: {shown}") for ln, sc, _ in t[4]]
                    themes[i] = (t[0], cov, f"skills coverage {pool_hit}/{len(pool)}", "", detail)
            S = sum(t[1] for t in themes) / len(themes)
        if tags and tags.get("themes"):
            from .concepts import score_concepts
            prose_s = S
            cov = min(1.0, pool_hit / need) if pool and need else 0.0
            note = f"{pool_hit} of {len(pool)} listed tools named in the resume (posting asks for some): " + ", ".join(sorted(pool & set(matched)))[:90]
            S, concept_themes, concept_tags = score_concepts(resume, tags, cov, note)
            backend = "concept-map"

    scores = {"K": K, "S": S, "P": P, "E": E, "F": F}
    if jd:
        final = 100 * sum(WEIGHTS[k] * v for k, v in scores.items())
        keys = list(scores)
    else:  # no JD: score only JD-independent components, renormalised
        keys = ["P", "E", "F"]
        final = 100 * sum(WEIGHTS[k] * scores[k] for k in keys) / sum(WEIGHTS[k] for k in keys)

    rep = Report(scores, final, backend, missing, matched, ans, [], issues)
    if jd:
        rep.copied = copied_lines(resume.bullets() + resume.sections.get("summary", []), jd)
    from .canon import fluff_in
    rep.fluff = fluff_in(resume.raw)
    rep.themes = themes
    rep.prose_s, rep.concept_themes, rep.concepts = prose_s, concept_themes, concept_tags
    rep.near_keywords = near
    rep.adjacent = adjacent
    rep.via_concept = via_concept
    rep.matched_surfaces = matched_surfaces
    if jd:
        rep.tiers = keyword_tiers(jd_full, set(matched) | set(missing))
    rep.title = (title, t_score)
    rep.below_target = [k for k in keys if scores[k] < TARGETS[k]]
    for a in ans:
        if a.vague:
            rep.review_flags.append((a.text, f"vague quantifier {a.vague}: needs a real number"))
        elif not a.outcome:
            rep.review_flags.append((a.text, "no measurable outcome"))
    return rep
