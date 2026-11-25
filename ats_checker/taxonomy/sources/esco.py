"""ESCO (European Commission): ~13.5k skills and knowledge concepts across all occupations, with alternative labels,
the skill hierarchy (broader skill / skill group), and which occupations need each skill (essential vs optional).

Data is consolidated in uncompressed plain JSON under taxonomy_sources/esco/skill-career-keywords.json.
"""
import json
import time
import urllib.parse
import urllib.error
import urllib.request
from pathlib import Path

NAME = "esco"
LICENSE = "ESCO - European Commission, free reuse (Commission Decision 2011/833/EU)"
URL = "https://esco.ec.europa.eu/en/use-esco/use-esco-services-api"
DATA_FILENAME = "skill-career-keywords.json"
_API = "https://ec.europa.eu/esco/api/search"
_PAGE = 100
_MAX_AGE_DAYS = 90
_TYPE = {"knowledge": "knowledge", "skill": "skill", "skill/competence": "skill", "language": "skill"}


def _get(url: str, tries: int = 4) -> dict:
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "ats-checker taxonomy build",
                                                       "Accept": "application/json"})
            return json.loads(urllib.request.urlopen(req, timeout=120).read().decode("utf-8"))
        except OSError:
            if i == tries - 1:
                raise
            time.sleep(5 * (i + 1))


def _trim(r: dict) -> dict:
    links = r.get("_links", {})

    def titles(k):
        return [(x.get("uri") or x.get("href", ""), x.get("title", "")) for x in links.get(k, [])]
    return {
        "uri": r["uri"], "label": (r.get("preferredLabel") or {}).get("en") or r.get("title", ""),
        "alt": (r.get("alternativeLabel") or {}).get("en", []),
        "descr": ((r.get("description") or {}).get("en") or {}).get("literal", ""),
        "type": [t for _u, t in titles("hasSkillType")],
        "broader": titles("broaderSkill") + titles("broaderHierarchyConcept"),
        "essential": [t for _u, t in titles("isEssentialForOccupation")],
        "optional": [t for _u, t in titles("isOptionalForOccupation")],
    }


def _fetch(start: int, size: int, log) -> tuple:
    """(total, results) for items [start, start+size). The API's offset is a page index at the given limit, so the
    range is aligned to size. A range the server cannot serve (HTTP 500 on one bad record) is split in halves down to
    single items; an item that still fails is skipped and logged."""
    q = urllib.parse.urlencode({"type": "skill", "language": "en", "limit": size, "offset": start // size,
                                "full": "true"})
    try:
        d = _get(f"{_API}?{q}", tries=2)
        return d["total"], [_trim(r) for r in d["_embedded"]["results"]]
    except urllib.error.HTTPError as e:
        if e.code < 500:
            raise
        if size == 1:
            log(f"[esco] skipped item {start}: server error {e.code}")
            return None, []
        step = 10 if size > 10 else 1      # start is a multiple of size, so both steps stay aligned
        total, out = None, []
        for sub in range(start, start + size, step):
            t, r = _fetch(sub, step, log)
            total, out = total or t, out + r
        return total, out


def _pages(raw: Path, log=print):
    raw.mkdir(parents=True, exist_ok=True)
    consolidated = raw / DATA_FILENAME
    if consolidated.is_file():
        d = json.loads(consolidated.read_text(encoding="utf-8"))
        results = d.get("results", d) if isinstance(d, dict) else d
        yield from results
        return

    # If the file does not exist, fetch from API and save consolidated DATA_FILENAME directly
    offset, total = 0, None
    all_results = []
    while total is None or offset < total:
        t, results = _fetch(offset, _PAGE, log)
        total = t or total
        all_results.extend(results)
        if not results and total is None:
            break
        offset += _PAGE
        time.sleep(0.3)

    consolidated.write_text(json.dumps({"total": len(all_results), "results": all_results}, indent=1, ensure_ascii=False), encoding="utf-8")
    yield from all_results


def load(raw: Path, w) -> str:
    groups = {}
    n = 0
    for s in _pages(raw):
        n += 1
        t = next((_TYPE[x] for x in s["type"] if x in _TYPE), "skill")
        cid = w.concept(s["uri"].rsplit("/", 1)[-1], s["label"], t, descr=s["descr"], aliases=s["alt"])
        for uri, title in s["broader"]:
            if not title:
                continue
            key = uri.rsplit("/", 1)[-1] if uri else title.lower()
            if key not in groups:
                # skill groups ("S1.2 ...") and broader skills share one id space; a broader skill that is also a
                # skill in its own right gets the same id, because ESCO ids are the URI tails
                groups[key] = w.concept(key, title, "skill")
            w.parent(cid, groups[key])
        for occ in s["essential"]:
            w.occupation(cid, occ, "essential")
        for occ in s["optional"]:
            w.occupation(cid, occ, "optional")
    return f"ESCO API (latest), {n} skills"
