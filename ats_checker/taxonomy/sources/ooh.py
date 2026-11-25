"""BLS Occupational Outlook Handbook: 343 occupations across all fields, with their titles and SOC codes, the named
licenses and certifications in "How to Become One", and the "Important Qualities" each occupation needs.
Public domain.

bls.gov refuses scripted downloads (HTTP 403), so the 13 MB XML compilation is downloaded once in a browser:
    https://www.bls.gov/ooh/xml-compilation.xml  ->  taxonomy_sources/ooh/xml-compilation.xml
"""
import re
from pathlib import Path

NAME = "ooh"
LICENSE = "Public domain - U.S. Bureau of Labor Statistics, Occupational Outlook Handbook"
URL = "https://www.bls.gov/ooh/about/ooh-developer-info.htm"

# A named credential written as "<name> (<ACRONYM>)": "Certified Public Accountant (CPA)", "cardiopulmonary
# resuscitation (CPR)", "commercial driver's license (CDL)". The name is the run of words just before the
# parenthesis whose initials spell the acronym (function words skipped; a plural acronym "CPAs" spells "CPA"), so a
# parenthesis after unrelated words is not taken. Organizations named the same way (OSHA, FINRA, DOT) are left out.
_ACR_PAREN = re.compile(r"\(([A-Z][A-Za-z0-9&-]{1,9})\)")
_WORD = re.compile(r"[A-Za-z][\w'’&-]*")
_FUNC = {"of", "in", "and", "for", "the", "&", "on", "to"}
_ORG = re.compile(r"\b(?:administration|agency|commission|department|authority|board|association|institute|society|"
                  r"council|bureau|service|services|office|corporation|foundation|organization|academy|college|"
                  r"university|federation|alliance|units?)$", re.I)


def _credential(before: str, acr: str):
    """The credential name ending right before "(acr)", or None."""
    letters = re.sub(r"[^A-Za-z0-9]", "", acr)
    plural = letters.endswith("s") and letters[:-1].isupper()
    if plural:
        letters = letters[:-1]
    letters = letters.upper()
    words = _WORD.findall(before)[-12:]
    for k in range(1, len(words) + 1):
        tail = words[-k:]
        if tail[0].lower() in _FUNC:
            continue
        sig = [x for x in tail if x.lower() not in _FUNC]
        if "".join(x[0].upper() for x in sig) == letters:
            name = " ".join(tail)
            if plural and name.endswith("s"):
                name = name[:-1]
            return name.replace("’", "'")
    return None


def _sections(body_html: str) -> dict:
    """{h3 heading: html of that subsection}; text before the first h3 is under ''."""
    parts = re.split(r"<h3[^>]*>(.*?)</h3>", body_html, flags=re.S | re.I)
    out = {"": parts[0]}
    for i in range(1, len(parts) - 1, 2):
        out[re.sub(r"<[^>]+>", "", parts[i]).strip()] = parts[i + 1]
    return out


def _text(fragment: str) -> str:
    from lxml import html
    return " ".join(html.fromstring(f"<div>{fragment}</div>").text_content().split())


def load(raw: Path, w) -> str:
    from ..build import SourceUnavailable
    f = raw / "xml-compilation.xml"
    if not f.exists() or f.stat().st_size < 1_000_000 or b"Access Denied" in f.read_bytes()[:2000]:
        raise SourceUnavailable(f"download https://www.bls.gov/ooh/xml-compilation.xml in a browser and save it as {f}")
    from lxml import etree, html
    root = etree.parse(str(f), etree.XMLParser(recover=True, huge_tree=True)).getroot()
    updated = (root.findtext("last_updated") or "").strip()
    n_occ = n_cred = n_qual = 0
    for o in root.findall("occupation"):
        title = (o.findtext("title") or "").strip()
        if not title:
            continue
        code = (o.findtext("occupation_code") or title).strip()
        socs = [s.text.strip() for s in o.iter("soc_code") if s.text]
        names = {o.findtext(t, "").strip() for t in ("occupation_name_full", "occupation_name_short_plural",
                                                     "occupation_name_short_singular")} - {"", title}
        occ = w.concept(f"occ:{code}", title, "title", descr=(o.findtext("description") or "").strip(),
                        aliases=sorted(names))
        n_occ += 1
        for soc in socs:
            w.occupation(occ, soc, "soc")
        body = o.findtext("how_to_become_one/section_body") or ""
        secs = _sections(body)
        for head, frag in secs.items():
            if re.search(r"licens|certif|registration", head, re.I):
                txt = _text(frag)
                for m in _ACR_PAREN.finditer(txt):
                    acr = m.group(1).rstrip("s") if m.group(1)[:-1].isupper() and m.group(1).endswith("s") else m.group(1)
                    name = _credential(txt[max(0, m.start() - 160):m.start()], m.group(1))
                    if not name or _ORG.search(name):
                        continue
                    t = "license" if re.search(r"licen[cs]e", name, re.I) else "cert"
                    cid = w.concept(f"cred:{acr.lower()}", f"{name} ({acr})", t,
                                    aliases=[name, name.lower()])
                    w.occupation(cid, title, "license/certification")
                    n_cred += 1
            if re.search(r"important qualities", head, re.I):
                doc = html.fromstring(f"<div>{frag}</div>")
                for strong in doc.iter("strong"):
                    q = " ".join(strong.text_content().split()).rstrip(". ")
                    if 2 < len(q) < 60 and q.lower() not in ("skill", "skills", "note"):
                        cid = w.concept(f"quality:{q.lower()}", q, "skill", title_case=True)
                        w.occupation(cid, title, "important quality")
                        n_qual += 1
    return f"OOH (updated {updated}), {n_occ} occupations"
