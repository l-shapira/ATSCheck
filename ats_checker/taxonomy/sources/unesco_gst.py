"""UNESCO-UNEVOC Global Skills Tracker: skill demand counted from online job ads. The US rows give 18,079 skill names
in current use (Agentic AI, Retrieval Augmented Generation, Project Delivery, Influencing Without Authority), each
with a category (Business, Information Technology, ...) and, per ISCO-08 occupation, how many ads asked for it.

Skills become concepts under their category (a category groups skills and has no wording of its own). The ad counts
are stored as occupation links (importance = number of ads in that occupation naming the skill) plus each
occupation's total ads, which occfit.py uses to match a resume or posting to occupations.

Files, from the Global Skills Tracker data extraction (semicolon-separated, see readme.txt):
    taxonomy_sources/unesco_gst/us.csv          the United States rows of skills_insight.csv
    taxonomy_sources/unesco_gst/skills_occ.csv  skills_occ_pervasiveness.csv
"""
import csv
from collections import defaultdict
from pathlib import Path

from .skills_gist import plan

NAME = "unesco_gst"
LICENSE = "UNESCO-UNEVOC Global Skills Tracker data extraction"
URL = "https://connect.unevoc.unesco.org/home/Global+Skills+Tracker"
COUNTRY = "United States"


def load(raw: Path, w) -> str:
    skills_f, occ_f = raw / "us.csv", raw / "skills_occ.csv"
    skills_gz = raw / "us.csv.gz"
    if not occ_f.exists() or (not skills_f.exists() and not skills_gz.exists()):
        from ..build import SourceUnavailable
        raise SourceUnavailable(f"save the {COUNTRY} rows of skills_insight.csv as {skills_f} or {skills_gz} and "
                                f"skills_occ_pervasiveness.csv as {occ_f}")
    meta, demand = {}, defaultdict(int)
    if skills_f.exists():
        f_in = open(skills_f, encoding="utf-8", newline="")
    else:
        import gzip
        f_in = gzip.open(skills_gz, "rt", encoding="utf-8", newline="")
    with f_in as f:
        for r in csv.reader(f, delimiter=";"):
            if len(r) < 13 or r[0] != COUNTRY:
                continue
            # columns: country, occupation_group, occupation, macro_industry, isic_1, skill_type, skill_category,
            # skill, oja_current_year, oja_previous_year, ai_skill, digital_skill, green_skill
            meta[r[7]] = (r[5], r[6])
            demand[(r[7], r[2].strip())] += int(r[8] or 0)     # rows are split by industry; an ad has one industry
    cats = {}
    ids = {}
    p = plan(meta)
    for name, (typ, cat) in meta.items():
        label, dis, broader = p[name]
        ids[name] = w.concept(name.lower(), label, "cert" if typ == "Certification" else "skill",
                              title_case=not dis, descr=name if dis or broader else "")
        if cat not in cats:
            cats[cat] = w.concept(f"cat:{cat.lower()}", cat, "skill")
        w.parent(ids[name], cats[cat])
    for name in meta:
        for b in p[name][2]:
            w.parent(ids[name], ids[b])
    groups = set(cats.values())
    for key in [k for k in w.aliases if k[1] in groups]:
        del w.aliases[key]
    for (name, occ), n in demand.items():
        if n:
            w.occupation(ids[name], occ, str(n))
    n_occ = 0
    with open(occ_f, encoding="utf-8", newline="") as f:
        for r in csv.reader(f, delimiter=";"):
            if r[0] == COUNTRY and r[3] == "Current Year":
                w.occupation_ads(r[2].strip(), r[1], int(r[4]))
                n_occ += 1
    return f"Global Skills Tracker {COUNTRY}, current year: {len(meta)} skills, {n_occ} occupations"
