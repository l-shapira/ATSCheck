"""Owner-approved additions: terms that no public source carries yet (found by `taxonomy unknown`), and broader
links the public sources lack. Every entry is a human decision with its evidence recorded beside it.

taxonomy_sources/approved/approved.json:
    [{"term": "SOC 2", "type": "cert", "aliases": ["SOC2"], "broader": ["regulatory compliance"],
      "evidence": "Wikidata Q136309472 (instance of certification)"}]
"broader" names are looked up in the built taxonomy; a name that resolves to nothing is reported, not invented.
"""
import json
import sqlite3
from pathlib import Path

from ..db import DB_PATH
from ..text import norm

NAME = "approved"
LICENSE = "Owner decisions (local)"
URL = "taxonomy_sources/approved/approved.json"
TYPES = {"tool", "tool_category", "skill", "knowledge", "cert", "license", "title"}


def load(raw: Path, w) -> str:
    f = raw / "approved.json"
    if not f.exists():
        raw.mkdir(parents=True, exist_ok=True)
        f.write_text("[]\n", encoding="utf-8")
    entries = json.loads(f.read_text(encoding="utf-8"))
    con = sqlite3.connect(DB_PATH)
    unresolved = []
    for e in entries:
        t = e.get("type", "skill")
        if t not in TYPES:
            raise ValueError(f"approved.json: '{e['term']}' has type '{t}', expected one of {sorted(TYPES)}")
        cid = w.concept(norm(e["term"]), e["term"], t, descr=e.get("evidence", ""), aliases=e.get("aliases", []))
        for b in e.get("broader", []):
            parents = [r[0] for r in con.execute(
                "SELECT a.concept_id FROM alias a WHERE a.norm = ? AND a.source != 'approved'", (norm(b),))]
            if not parents:
                unresolved.append(f"{e['term']} -> {b}")
            for p in parents:
                w.parent(cid, p)
    con.close()
    if unresolved:
        print("[approved] broader names not found in the taxonomy (left unlinked): " + "; ".join(unresolved))
    return f"{len(entries)} owner-approved terms"
