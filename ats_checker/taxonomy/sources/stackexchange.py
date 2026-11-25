"""Stack Exchange: tags and community-approved tag synonyms from technical and professional Q&A sites.

What it adds is current technical vocabulary and its spelling variants ("k8s" -> kubernetes, "ruby-on-rails" ->
ruby on rails). Tags are lowercase and many are English words with a programming sense ("string", "email", "list"),
so only tags that name something are kept: multi-word tags, and one-word tags that are not English words
(Zipf < 3: kubernetes, terraform, pyspark). One-word English tags still serve as synonym targets.

Uses the public API (https://api.stackexchange.com). Without a key the quota is 300 requests a day per IP; set
SE_API_KEY (free app registration at stackapps.com) for 10,000. Pages are cached under taxonomy_sources/stackexchange/
and a run that hits the quota keeps what it has and resumes from the cache next time.
"""
import gzip
import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

from ..text import _zipf, PROPER_ZIPF

# a phrase synonym needs one word below this to name something on its own (same line as the matcher's ALT_ZIPF)
ALT_ZIPF = 4.0

NAME = "stackexchange"
LICENSE = "CC BY-SA 4.0 - Stack Exchange, Inc. and contributors"
URL = "https://api.stackexchange.com/docs"
_API = "https://api.stackexchange.com/2.3"
# Technical and professional sites. Stack Overflow first: it holds most of the technical vocabulary.
# Only sites whose tags name skills, tools and methods. Sites about life topics (Money, Law, Workplace, Academia)
# tag subjects ("pension plan", "new york city", "graduate school"), not skills, so they are left out.
SITES = ["stackoverflow", "serverfault", "superuser", "security", "dba", "datascience", "devops",
         "softwareengineering", "networkengineering", "pm", "ux", "salesforce", "sharepoint", "gis", "stats",
         "quant", "electronics", "engineering", "cs", "ai"]
MIN_COUNT = {"stackoverflow": 200}
MIN_COUNT_DEFAULT = 30
_MAX_AGE_DAYS = 90


class _Quota(Exception):
    pass


class _PageCap(Exception):
    """Without a key the API serves only the first 25 pages (2,500 items) of a listing."""


def _get(path: str, params: dict) -> dict:
    p = dict(params, pagesize=100)
    if os.environ.get("SE_API_KEY"):
        p["key"] = os.environ["SE_API_KEY"]
    req = urllib.request.Request(f"{_API}{path}?{urllib.parse.urlencode(p)}",
                                 headers={"Accept-Encoding": "gzip", "User-Agent": "ats-checker taxonomy build"})
    try:
        raw = urllib.request.urlopen(req, timeout=60).read()
    except urllib.error.HTTPError as e:
        body = e.read()
        try:
            body = gzip.decompress(body)
        except OSError:
            pass
        if b"throttle" in body or b"quota" in body:
            raise _Quota(body.decode("utf-8", "replace")[:200])
        if b"page above 25" in body:
            raise _PageCap()
        raise
    d = json.loads(gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw)
    if d.get("backoff"):
        time.sleep(d["backoff"])
    if d.get("quota_remaining", 1) <= 1:
        raise _Quota("daily quota used")
    return d


def _paged(raw: Path, name: str, path: str, params: dict, stop=lambda item: False) -> list:
    """All pages of one listing, cached page by page. Returns what was fetched before any quota stop."""
    f = raw / f"{name}.json"
    fresh = time.time() - _MAX_AGE_DAYS * 86400
    state = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {"items": [], "page": 0, "done": False}
    if state["done"] and f.stat().st_mtime > fresh:
        return state["items"]
    if state["done"]:
        state = {"items": [], "page": 0, "done": False}
    try:
        while not state["done"]:
            d = _get(path, dict(params, page=state["page"] + 1))
            state["items"] += d["items"]
            state["page"] += 1
            state["done"] = not d.get("has_more") or any(stop(i) for i in d["items"])
            time.sleep(0.2)
    except _PageCap:
        state["done"], state["capped"] = True, True
    finally:
        raw.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(state), encoding="utf-8")
    return state["items"]


def _keep(tag: str) -> bool:
    words = tag.replace("-", " ").split()
    return len(words) > 1 or _zipf(words[0]) < PROPER_ZIPF


def _names_target(from_tag: str, to_tag: str) -> bool:
    """A phrase synonym made only of English words that shares no word with its target ("using-tools" ->
    "pm-software") is a site's way of filing questions, not another name for the skill. It still names the target
    when it spells the target out ("solid-state-drive" -> "ssd", "power-shell" -> "powershell")."""
    words = [x for x in from_tag.split("-") if x]
    tw = [x for x in to_tag.split("-") if x]
    joined, tjoined = "".join(words), "".join(tw)
    return (len(words) == 1 or set(words) & set(tw) or any(_zipf(x) < ALT_ZIPF for x in words)
            or "".join(x[0] for x in words) in tjoined or joined[:3] == tjoined[:3])


def _surface(tag: str) -> str:
    return tag.replace("-", " ")


def load(raw: Path, w) -> str:
    done, partial = [], []
    for site in SITES:
        floor = MIN_COUNT.get(site, MIN_COUNT_DEFAULT)
        try:
            tags = _paged(raw, f"{site}_tags", "/tags", {"site": site, "order": "desc", "sort": "popular"},
                          stop=lambda t, floor=floor: t["count"] < floor)
            syns = _paged(raw, f"{site}_synonyms", "/tags/synonyms",
                          {"site": site, "order": "desc", "sort": "applied"})
        except _Quota:
            partial.append(site)
            break
        ids = {}
        for t in tags:
            if t["count"] >= floor and _keep(t["name"]):
                ids[t["name"]] = w.concept(f"{site}:{t['name']}", _surface(t["name"]), "skill")
                w.alias(ids[t["name"]], t["name"])
        for s in syns:
            target = ids.get(s["to_tag"])
            # a synonym that is an English word ("assignment", "scope", "minimum") is a sense of the word on that
            # site, not the word's meaning in a posting
            initials = "".join(x[0] for x in s["to_tag"].split("-") if x)
            if target and (_keep(s["from_tag"]) or s["from_tag"] == initials) and _names_target(s["from_tag"], s["to_tag"]):
                w.alias(target, _surface(s["from_tag"]), "synonym")
                w.alias(target, s["from_tag"], "synonym")
        done.append(site)
    if not done:
        from ..build import SourceUnavailable
        raise SourceUnavailable("Stack Exchange API quota used; rerun tomorrow or set SE_API_KEY")
    note = f"; quota stop at {partial[0]} - rerun to continue" if partial else ""
    return f"Stack Exchange API, {len(done)} sites{note}"
