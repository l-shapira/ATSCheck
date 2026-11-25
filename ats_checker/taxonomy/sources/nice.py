"""NIST NICE Workforce Framework for Cybersecurity (SP 800-181): knowledge and skill statements grouped into
competency areas, and the work roles that need them. Statements are sentences ("Knowledge of encryption algorithms");
the phrase after "Knowledge of" / "Skill in" is the alias."""
import json
import re
import urllib.request
from pathlib import Path

NAME = "nice"
LICENSE = "Public domain - NIST SP 800-181 (U.S. Government work)"
URL = "https://www.nist.gov/itl/applied-cybersecurity/nice/nice-framework-resource-center/nice-framework-current-versions"
_UA = {"User-Agent": "ats-checker taxonomy build"}
_PREFIX = re.compile(r"^(?:knowledge of|skill in|skill to)\s+", re.I)


def _components(raw: Path) -> Path:
    raw.mkdir(parents=True, exist_ok=True)
    try:
        page = urllib.request.urlopen(urllib.request.Request(URL, headers=_UA), timeout=60).read().decode("utf-8", "replace")
        links = re.findall(r"https://csrc\.nist\.gov/[^\"']+?_nf_components\.json", page)
    except OSError:
        links = []
    if links:
        url = sorted(links, key=lambda u: [int(x) for x in re.findall(r"v(\d+)-(\d+)-(\d+)", u)[0]])[-1]
        f = raw / url.rsplit("/", 1)[-1]
        if not f.exists():
            f.write_bytes(urllib.request.urlopen(urllib.request.Request(url, headers=_UA), timeout=120).read())
        return f
    local = sorted(raw.glob("*_nf_components.json"))
    if not local:
        from ..build import SourceUnavailable
        raise SourceUnavailable(f"no NICE components JSON found at {URL} or in {raw}")
    return local[-1]


def load(raw: Path, w) -> str:
    f = _components(raw)
    d = json.loads(f.read_text(encoding="utf-8"))
    ids = {}
    for e in d["elements"]:
        t, eid = e["element_type"], e["element_identifier"]
        if t in ("knowledge", "skill"):
            phrase = _PREFIX.sub("", e["text"]).rstrip(". ")
            ids[eid] = w.concept(eid, phrase, t, descr=e["text"])
        elif t == "competency_area":
            ids[eid] = w.concept(eid, e["title"], "skill", descr=e["text"])
        elif t == "work_role":
            ids[eid] = w.concept(eid, e["title"], "title", descr=e["text"])
    kind = {e["element_identifier"]: e["element_type"] for e in d["elements"]}
    for r in d["relationships"]:
        s, t = r["source_element_identifier"], r["dest_element_identifier"]
        if s not in ids or t not in ids:
            continue
        if kind[s] == "competency_area" and kind[t] in ("knowledge", "skill"):
            w.parent(ids[t], ids[s])
        elif kind[s] == "work_role" and kind[t] in ("knowledge", "skill"):
            w.occupation(ids[t], w.concepts[ids[s]][1], "work role")
    version = re.search(r"v(\d+)-(\d+)-(\d+)", f.name)
    return "NICE Framework " + (".".join(version.groups()) if version else f.stem)
