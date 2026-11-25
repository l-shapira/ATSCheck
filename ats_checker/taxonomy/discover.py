"""New-term discovery: posting terms that no taxonomy source knows yet, with Wikidata suggestions for review.

Public taxonomies lag the job market (ESCO's last content update was May 2024; O*NET is quarterly), so a current
posting can name tools, standards or certifications none of them carry. Candidates are the term shapes taxonomies
are made of: acronyms (MCP, RAG), names with digits (SOC 2, ISO 27001, GPT-5), and capitalized multi-word names
that do not start a sentence (Model Context Protocol). Each candidate gets Wikidata's matching items with their
'instance of' / 'subclass of' classes so the owner can judge it. Nothing is added to the taxonomy here: approved
terms go in taxonomy_sources/approved/approved.json and are loaded by `taxonomy build --source approved`.
"""
import json
import re
import time
import urllib.parse
import urllib.request

from .match import concepts_in, _index, _sentence_start
from .text import norm

ALL_TYPES = {"tool", "tool_category", "skill", "knowledge", "cert", "license", "title"}
_UA = {"User-Agent": "ats-checker taxonomy discovery (research use)"}
_ACRO = re.compile(r"\b[A-Z][A-Z0-9&+]{1,9}\b")
_DIGIT_NAME = re.compile(r"\b[A-Z][A-Za-z]*[- ]?\d[\w.]*\b")
_CAP_RUN = re.compile(r"\b[A-Z][a-z0-9]+(?:[- ][A-Z][a-z0-9]+)+\b")
_SKIP = {"AND", "OR", "THE", "USA", "US", "UK", "EOE", "ASAP", "FAQ", "IT", "HR", "VP", "EEO", "PTO", "CEO", "CTO",
         "COO", "CFO", "LLC", "INC", "LTD", "AM", "PM", "EST", "PST", "ET", "PT"}


def candidates(text: str) -> dict:
    """{term: count} for term-shaped strings the taxonomy does not resolve."""
    alias = _index()[0]
    spans = [(m.start, m.end) for m in concepts_in(text, types=ALL_TYPES)]
    out = {}
    for pat in (_ACRO, _DIGIT_NAME, _CAP_RUN):
        for m in pat.finditer(text):
            t = m.group(0).strip()
            after = text[m.end():m.end() + 7].lower()
            if pat is _DIGIT_NAME and (after.startswith("+") or after.lstrip().startswith(("year", "month", "%"))):
                continue          # "Typically 6+ years", not a versioned name
            if (len(t) < 2 or t.upper() in _SKIP or norm(t) in alias
                    or any(a <= m.start() and m.end() <= b for a, b in spans)
                    or pat is _CAP_RUN and _sentence_start(text, m.start())):
                continue
            out[t] = out.get(t, 0) + 1
    return out


def _get(url: str):
    req = urllib.request.Request(url, headers=_UA)
    return json.loads(urllib.request.urlopen(req, timeout=60).read().decode("utf-8"))


def wikidata(term: str, limit: int = 3) -> list:
    """[(qid, label, description, [classes])] for Wikidata items whose label or alias is the term."""
    q = urllib.parse.urlencode({"action": "wbsearchentities", "search": term, "language": "en", "format": "json",
                                "limit": 10})
    items = [x for x in _get(f"https://www.wikidata.org/w/api.php?{q}").get("search", [])
             if norm(x.get("label", "")) == norm(term) or any(norm(a) == norm(term) for a in x.get("aliases", []))]
    items = items[:limit]
    if not items:
        return []
    values = " ".join(f"wd:{x['id']}" for x in items)
    sparql = ("SELECT ?s ?oLabel WHERE { VALUES ?s {" + values + "} ?s wdt:P31|wdt:P279 ?o . "
              "SERVICE wikibase:label { bd:serviceParam wikibase:language \"en\". } }")
    classes = {}
    try:
        res = _get("https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": sparql, "format": "json"}))
        for b in res["results"]["bindings"]:
            classes.setdefault(b["s"]["value"].rsplit("/", 1)[-1], []).append(b["oLabel"]["value"])
    except OSError:
        pass
    time.sleep(0.5)
    return [(x["id"], x.get("label", ""), x.get("description", ""), classes.get(x["id"], [])) for x in items]
