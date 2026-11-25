"""O*NET (US Department of Labor): software products and their categories, knowledge / skills / work styles, and
occupation titles with every alternate and reported title. Released quarterly; the loader picks up the newest release
listed on the O*NET database page."""
import csv
import io
import re
import urllib.request
import zipfile
from collections import Counter
from pathlib import Path

from ..text import norm, _zipf, PROPER_ZIPF

NAME = "onet"
LICENSE = "CC BY 4.0 - O*NET Database, U.S. Department of Labor, Employment and Training Administration"
URL = "https://www.onetcenter.org/database.html"
_UA = {"User-Agent": "ats-checker taxonomy build"}

# Content-model branches loaded as concepts, with the concept type each one becomes.
_BRANCH_TYPE = {"2.E": "tool_category", "2.A": "skill", "2.B": "skill", "2.C": "knowledge", "1.D": "trait"}


def _latest_zip(raw: Path) -> Path:
    raw.mkdir(parents=True, exist_ok=True)
    try:
        page = urllib.request.urlopen(urllib.request.Request(URL, headers=_UA), timeout=60).read().decode("utf-8", "replace")
        found = sorted({(int(a), int(b)) for a, b in re.findall(r"db_(\d+)_(\d+)_text\.zip", page)})
    except OSError:
        found = []
    if found:
        a, b = found[-1]
        z = raw / f"db_{a}_{b}_text.zip"
        if not z.exists():
            url = f"https://www.onetcenter.org/dl_files/database/db_{a}_{b}_text.zip"
            z.write_bytes(urllib.request.urlopen(urllib.request.Request(url, headers=_UA), timeout=300).read())
        return z
    local = sorted(raw.glob("db_*_text.zip"))
    if not local:
        from ..build import SourceUnavailable
        raise SourceUnavailable(f"could not reach {URL} and no db_*_text.zip in {raw}")
    return local[-1]


def _rows(zf: zipfile.ZipFile, name: str):
    member = next(m for m in zf.namelist() if m.endswith("/" + name))
    with zf.open(member) as f:
        yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8"), delimiter="\t")


def load(raw: Path, w) -> str:
    z = _latest_zip(raw)
    version = ".".join(re.findall(r"\d+", z.stem)[:2])
    zf = zipfile.ZipFile(z)

    cm = {}
    for r in _rows(zf, "Content Model Reference.txt"):
        eid = r["Element ID"]
        branch = next((b for b in _BRANCH_TYPE if eid == b or eid.startswith(b + ".")), None)
        if branch and eid != branch:
            cm[eid] = w.concept(f"cm:{eid}", r["Element Name"], _BRANCH_TYPE[branch], descr=r["Description"],
                                 title_case=True)
    groups = set()
    for eid, cid in cm.items():
        parent = eid.rsplit(".", 1)[0]
        if parent in cm:
            w.parent(cid, cm[parent])
            groups.add(cm[parent])
    # A heading that groups other elements ("Ways of Working", "Social Skills") classifies skills; it is not one, so
    # it stays as a broader parent with no wording of its own.
    for key in [k for k in w.aliases if k[1] in groups]:
        del w.aliases[key]

    sw = list(_rows(zf, "Software Skills.txt"))
    names = {r["Workplace Example"] for r in sw}
    # The first word of a product name is a brand when it is a proper name, not an English word: rare (Zipf < 3, e.g.
    # "Splunk Enterprise" -> Splunk, "Atlassian JIRA" -> Atlassian), or a vendor that opens 10+ product names and is
    # not a common word (Zipf < 4: Oracle, SAP, Adobe, IBM; not Microsoft 4.4 or Google). The brand becomes the
    # products' parent, so a posting asking for "Splunk" is satisfied by a resume naming Splunk Enterprise, and the
    # product is also known without its brand word ("Atlassian JIRA" -> JIRA, case-sensitive).
    first = Counter(n.split()[0] for n in names if len(n.split()) > 1 and n.split()[0][:1].isupper())

    def is_brand(b):
        z = _zipf(b)
        return z < PROPER_ZIPF or first[b] >= 10 and z < 4.0

    vendors = frozenset(norm(b) for b in first if is_brand(b) or first[b] >= 10)
    brands = {}
    for r in sw:
        ex = r["Workplace Example"]
        cid = w.concept(f"sw:{ex.lower()}", ex, "tool", hot=r["Hot Technology"] == "Y", vendors=vendors)
        if r["Element ID"] in cm:
            w.parent(cid, cm[r["Element ID"]])
        b = ex.split()[0]
        if len(ex.split()) > 1 and b[:1].isupper() and is_brand(b):
            if b not in brands:
                brands[b] = w.concept(f"brand:{b.lower()}", b, "tool")
                w.aliases[(norm(b), brands[b])] = (norm(b), brands[b], b, w.source, "brand")
            w.parent(cid, brands[b])
        w.occupation(cid, r["O*NET-SOC Code"],
                     "hot" if r["Hot Technology"] == "Y" else "in demand" if r["In Demand"] == "Y" else "")

    occ = {}
    for r in _rows(zf, "Occupation Data.txt"):
        occ[r["O*NET-SOC Code"]] = w.concept(f"occ:{r['O*NET-SOC Code']}", r["Title"], "title", descr=r["Description"])
    for fname, col in (("Job Titles.txt", "Job Title"), ("Sample of Reported Titles.txt", "Reported Job Title")):
        for r in _rows(zf, fname):
            cid = occ.get(r["O*NET-SOC Code"])
            if cid:
                w.alias(cid, r[col], "title")
                if r.get("Short Title") and r["Short Title"] != "n/a":
                    w.alias(cid, r["Short Title"], "title")
    return f"O*NET {version}"
