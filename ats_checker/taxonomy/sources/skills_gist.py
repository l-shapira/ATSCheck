"""Skills list published as a GitHub gist: 33,040 named skills and certifications ("Product Strategy", "Digital
Transformation", "Key Performance Indicators (KPIs)", "Service Design") with a type per name (Specialized Skill,
Common Skill, Certification). It fills the general business and product vocabulary the other sources lack (O*NET is
tools plus broad skill areas, ESCO writes skills as verb phrases, Stack Exchange is technical). Names only: no
aliases and no hierarchy.

The file is downloaded once:
    https://gist.github.com/ThatGuySam/8a6e7bd152793ac12b7f60420d1017c8  ->  taxonomy_sources/skills_gist/skills.json
"""
import json
import re
from pathlib import Path

NAME = "skills_gist"
LICENSE = "As stated in the file: Wikipedia extracts under CC BY-SA 3.0"
URL = "https://gist.github.com/ThatGuySam/8a6e7bd152793ac12b7f60420d1017c8"
_TYPE = {"Certification": "cert"}
_PAREN = re.compile(r"\s*\(([^()]+)\)")
_ACR = re.compile(r"[A-Z][A-Za-z0-9&-]*[A-Z0-9][A-Za-z0-9&-]*")


def _split(name: str):
    """(name without disambiguators, disambiguated?). A parenthetical that is an acronym ("(KPIs)") or spells out an
    acronym in the name ("PAM (Process Automation Manager)") is another name for the skill and stays; anything else
    tells two senses apart ("Scrum (Software Development)", "Shiny (R Package)") and is dropped."""
    acrs = {a.upper().rstrip("S") for a in _ACR.findall(_PAREN.sub(" ", name))}
    dis = False

    def keep(m):
        nonlocal dis
        inner = m.group(1).strip()
        initials = "".join(w[0] for w in re.findall(r"[A-Za-z][\w'-]*", inner)
                           if w.lower() not in ("of", "and", "the", "for", "in", "to")).upper()
        if _ACR.fullmatch(inner.replace(" ", "")) and " " not in inner or initials in acrs:
            return m.group(0)
        dis = True
        return ""
    return _PAREN.sub(keep, name).strip(), dis


def _reads_from(inner: str, name: str) -> bool:
    """inner's letters appear in order in the name, starting at the start of one of its words ("CeM" in Certified
    eMarketer, "HazCom" in Hazard Communication): then it is the entry's own short name."""
    a = re.sub(r"[^a-z0-9]", "", inner.lower())
    words = re.findall(r"[a-z0-9]+", name.lower())
    for i, wd in enumerate(words):
        if a and wd[0] == a[0]:
            it = iter("".join(words[i:]))
            if all(ch in it for ch in a):
                return True
    return False


def plan(names) -> dict:
    """{name: (label, disambiguated?, [names of broader entries])}.

    A kept parenthetical that is exactly another entry's own name, is not an all-capitals acronym, and cannot be read
    out of this entry's words names a category the entry belongs to ("New Relic (SaaS)" -> Software As A Service
    (SaaS); "Kernel Scheduled Entities (FreeBSD)" -> FreeBSD). It is dropped from the label, so it is not an alias,
    and the other entry becomes the broader concept: a resume naming New Relic satisfies a posting asking for SaaS."""
    from ..text import norm, _ACR as ALL_CAPS
    split = {n: _split(n) for n in names}
    base = {n: _PAREN.sub(" ", lab).strip() for n, (lab, _d) in split.items()}
    owner = {}
    for n, (lab, _d) in split.items():
        owner.setdefault(norm(base[n]), set()).add(n)
        for m in _PAREN.finditer(lab):       # its own short name only ("SaaS" of Software As A Service)
            if ALL_CAPS.fullmatch(m.group(1).strip()) or _reads_from(m.group(1), base[n]):
                owner.setdefault(norm(m.group(1)), set()).add(n)
    out = {}
    for n, (lab, dis) in split.items():
        cats = []

        def drop(m):
            inner = m.group(1).strip()
            others = {o for o in owner.get(norm(inner), set()) - {n} if norm(base[o]) != norm(base[n])}
            if ALL_CAPS.fullmatch(inner) or not others or _reads_from(inner, base[n]):
                return m.group(0)
            cats.extend(sorted(others))
            return ""
        out[n] = (re.sub(r"\s{2,}", " ", _PAREN.sub(drop, lab)).strip(), dis, cats)
    return out


def load(raw: Path, w) -> str:
    f = raw / "skills.json"
    if not f.exists():
        from ..build import SourceUnavailable
        raise SourceUnavailable(f"download {URL} (raw skills.json) and save it as {f}")
    data = json.loads(f.read_text(encoding="utf-8"))["data"]
    p = plan([x["name"] for x in data])
    ids = {}
    for x in data:
        label, dis, cats = p[x["name"]]
        # Names are written in Title Case, so a capital says nothing ("Leadership"); a name that needed a
        # disambiguator has another sense and keeps its capital as the signal ("Swift", "Shiny").
        ids[x["name"]] = w.concept(x["id"], label, _TYPE.get(x["type"]["name"], "skill"), title_case=not dis,
                                   descr=x["name"] if dis or cats else "")
    for x in data:
        for c in p[x["name"]][2]:
            w.parent(ids[x["name"]], ids[c])
    return f"skills gist, {len(data)} names"
