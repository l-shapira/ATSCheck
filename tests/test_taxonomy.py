"""Taxonomy matching on a small fixture database (independent of the downloaded sources), plus checks against the
real build when it exists."""
import sqlite3
import tempfile
from pathlib import Path

import pytest

from ats_checker import taxonomy as tx
from ats_checker.taxonomy.build import Writer, flush
from ats_checker.taxonomy.db import connect, DB_PATH
from ats_checker.taxonomy.text import variants


@pytest.fixture()
def fixture_db():
    d = Path(tempfile.mkdtemp()) / "t.sqlite"
    con = connect(d)
    w = Writer("fx")
    comp = w.concept("regcomp", "regulatory compliance", "skill", aliases=["regulatory frameworks"])
    infosec = w.concept("iscomp", "information security compliance", "skill")
    soc2 = w.concept("soc2", "SOC 2", "cert", aliases=["SOC2", "Service Organization Control 2"])
    w.parent(infosec, comp)
    w.parent(soc2, infosec)
    w.concept("k8s", "Kubernetes", "tool", aliases=["k8s"])
    w.concept("react", "React", "tool")
    w.concept("aws", "Amazon Web Services AWS software", "tool")
    excel = w.concept("excel", "Microsoft Excel", "tool", vendors=frozenset({"microsoft"}))
    w.concept("teams", "Microsoft Teams", "tool", vendors=frozenset({"microsoft"}))
    w.concept("design", "design", "skill")
    w.concept("lead", "Leadership", "skill", title_case=True)
    w.concept("ship", "Shipping Solutions", "tool")
    flush(con, w, "fixture")
    con.close()
    tx.use_db(d)
    yield excel
    tx.use_db(DB_PATH)


def ids(text):
    return [m.ids[0].split(":")[1] for m in tx.concepts_in(text)]


def test_alias_collapse(fixture_db):
    assert ids("Ran k8s and Kubernetes clusters") == ["k8s", "k8s"]
    assert ids("SOC2 audits; SOC 2 Type II") == ["soc2", "soc2"]


def test_direction_rule(fixture_db):
    soc2 = tx.concepts_in("SOC 2")[0].ids
    broad = tx.concepts_in("regulatory frameworks")[0].ids
    how, path = tx.satisfies(soc2, broad)          # resume names the narrower skill: counts
    assert how == "narrower" and path[0] == "SOC 2" and path[-1] == "regulatory compliance"
    assert tx.satisfies(broad, soc2) is None       # resume names only the broad skill: does not count


def test_onet_inline_acronym_and_vendor(fixture_db):
    assert ids("Deployed on AWS") == ["aws"]
    assert ids("Amazon Web Services") == ["aws"]
    assert ids("Built models in Excel") == ["excel"]


def test_case_and_common_word_rules(fixture_db):
    assert ids("we react to incidents") == []           # proper name written lowercase = the English word
    assert ids("Built UIs in React") == ["react"]
    assert ids("Teams across the org") == []             # brand that is an everyday word
    assert ids("strong design skills") == []             # one very common English word is not a skill mention


def test_title_case_sources_and_english_product_names(fixture_db):
    # a source that capitalizes every label as a heading: the capital is not a proper-name signal
    assert ids("strong leadership skills") == ["lead"]
    # a product name made only of English words needs its capitals
    assert ids("we offer shipping solutions") == []
    assert ids("used Shipping Solutions daily") == ["ship"]


def test_posting_acronyms_skip_places_and_headings():
    from ats_checker.scoring import jd_acronyms
    jd = "Role (Remote / NJ / NY). New York, NY. JOB DESCRIPTION. Build AR apps on AWS and GCP."
    got = jd_acronyms(jd)
    assert {"aws", "gcp", "ar"} <= got and not got & {"nj", "ny", "job"}


def test_variants():
    v = variants("Python Tools for Visual Studio (PTVS)")
    assert v["ptvs"] == "acronym" and "python tools for visual studio" in v
    v = variants("Legislative Automative Workflow System LAWS")
    assert v["laws"] == "acronym"
    assert "ai" not in variants("National Instruments NI Vision Builder for Automated Inspection AI")
    assert "deployment" not in variants("Deployment software")


def test_real_build_soc2_gap_is_recorded():
    """SOC 2 should sit under a compliance concept. If no public source links them, record the gap; never hand-patch."""
    if not DB_PATH.exists():
        pytest.skip("taxonomy not built")
    tx.use_db(DB_PATH)
    hits = tx.lookup("SOC 2")
    if not hits:
        pytest.xfail("gap: no public source in the build names SOC 2")
    anc = {a.lower() for *_x, al in hits for a in al}
    if not any("compliance" in a or "regulat" in a for a in anc):
        pytest.xfail(f"gap: SOC 2 found but not under a compliance concept (broader: {sorted(anc)[:5]})")


_OOH = Path(__file__).resolve().parents[1] / "taxonomy_sources" / "ooh" / "xml-compilation.xml"


@pytest.mark.parametrize("ooh_title, isco", [
    ("Registered Nurses", "Nursing and midwifery professionals"),
    ("Accountants and Auditors", "Finance professionals"),
    ("Electricians", "Electrical equipment installers and repairers"),
    ("Lawyers", "Legal professionals"),
    ("Chefs and Head Cooks", "Cooks"),
    ("Carpenters", "Building frame and related trades workers"),
])
def test_real_build_occupation_fit(ooh_title, isco):
    """A BLS Handbook description of an occupation fits its ISCO occupation in the top 3 (US job-ad demand)."""
    from ats_checker import occfit
    if not DB_PATH.exists() or not _OOH.exists():
        pytest.skip("taxonomy or OOH file not present")
    tx.use_db(DB_PATH)
    occfit._model.cache_clear()
    if not occfit.available():
        pytest.skip("unesco_gst not built")
    from lxml import etree, html
    root = etree.parse(str(_OOH), etree.XMLParser(recover=True, huge_tree=True)).getroot()
    o = next(o for o in root.findall("occupation") if (o.findtext("title") or "").strip() == ooh_title)
    text = " ".join(html.fromstring("<div>" + (o.findtext(x + "/section_body") or "") + "</div>").text_content()
                    for x in ("what_they_do", "how_to_become_one"))
    assert isco in [f.occupation for f in occfit.fit(text, top=3)]


def test_parenthetical_category_becomes_broader_not_alias():
    from ats_checker.taxonomy.sources.skills_gist import plan
    p = plan(["Software As A Service (SaaS)", "New Relic (SaaS)", "Xactly (SaaS)", "FreeBSD",
              "Kernel Scheduled Entities (FreeBSD)", "Hazard Communication (HazCom)",
              "Hazard Communication (HazCom) Certification", "Certified eMarketer (CeM)",
              "Certified In Exhibition Management (CEM)", "Infrastructure as Code (IaC)", "RESTEasy (JBoss)"])
    assert p["New Relic (SaaS)"] == ("New Relic", False, ["Software As A Service (SaaS)"])
    assert p["Kernel Scheduled Entities (FreeBSD)"][2] == ["FreeBSD"]
    assert p["Software As A Service (SaaS)"][2] == []                  # its own short name stays an alias
    for own in ("Hazard Communication (HazCom)", "Hazard Communication (HazCom) Certification",
                "Certified eMarketer (CeM)", "Infrastructure as Code (IaC)"):
        assert p[own][2] == [] and "(" in p[own][0]
    assert p["RESTEasy (JBoss)"][2] == []                             # no JBoss entry: left as it was


def test_real_build_saas_products_are_narrower_than_saas():
    if not DB_PATH.exists():
        pytest.skip("taxonomy not built")
    tx.use_db(DB_PATH)
    saas = {c for m in tx.concepts_in("SaaS platforms") for c in m.ids}
    assert not any("Relic" in tx.label_of(c) or "Xactly" in tx.label_of(c) for c in saas)
    relic = {c for m in tx.concepts_in("Monitored services with New Relic") for c in m.ids}
    assert tx.satisfies(relic, saas)[0] == "narrower"
    assert tx.satisfies(saas, relic) is None
