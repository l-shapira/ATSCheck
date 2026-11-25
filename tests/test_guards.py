"""Deterministic guards adapted from career-ops: fact gate, title check, keyword importance tiers, fluff names,
typography, ATS vendor, outcome calibration."""
import tempfile
from pathlib import Path

import pytest

from ats_checker.atsvendor import vendor_of
from ats_checker.canon import fluff_in
from ats_checker.parse import ascii_typography, typographic_chars
from ats_checker.scoring import keyword_tiers

MASTER = """# Master

## 1. ACME - Engineer (Jan 2020 - Present)

### A1. Upgrade
- **A1-A [BEST]** Closed an audit finding by leading the CRM upgrade across ~4,000 endpoints: coordinated vendor, packagers and testers, built the test plan, and cut tickets by 20% using Splunk.
- **A1-B [CONFIRM]** Saved $2M by consolidating licenses.

## 4. Summary lines, skills bank, credentials

### Headers (as used)
- Acme Corp, Remote, Jan 2020 - Present - Senior Engineer, Platform

## 5. Not carried forward, and conflicts to resolve
- Grew revenue 300% (no source)
"""

RESUME = """Senior Engineer, Platform, Acme Corp, Remote, Jan 2020 - Present
- Closed an audit finding by leading the CRM upgrade across ~4,000 endpoints, built the test plan, and cut tickets by 20% using Splunk.
"""


@pytest.fixture()
def master(tmp_path):
    p = tmp_path / "master.md"
    p.write_text(MASTER, encoding="utf-8")
    return str(p)


def test_fact_gate_passes_a_faithful_resume(master):
    from ats_checker.factgate import check
    assert check(RESUME, master) == []


@pytest.mark.parametrize("edit, kind", [
    (("by 20%", "by 40%"), "figure"),                                       # changed number
    (("using Splunk", "using Splunk and Kubernetes"), "tool"),              # invented tool (needs the taxonomy)
    (("Closed an audit", "Built the CRM package and closed an audit"), "attribution"),  # vendor work claimed
    (("Senior Engineer, Platform", "Principal Engineer, Platform"), "title"),
    (("by 20%", "by 20%, saving $2M"), "figure"),                           # CONFIRM-only figure is not a source
    (("by 20%", "and grew revenue 300%"), "figure"),                         # section 5 is not a source
])
def test_fact_gate_flags_unsupported_claims(master, edit, kind):
    from ats_checker import taxonomy as tx
    from ats_checker.factgate import check
    if kind == "tool" and not tx.available():
        pytest.skip("taxonomy not built")
    found = check(RESUME.replace(*edit), master)
    assert any(f.kind == kind for f in found), found


SCOPE_MASTER = """# Master

## 1. ACME - Engineer (Jan 2020 - Present)

- **A1-A** Headed the CRM upgrade across 4,000 endpoints, cutting tickets by 20% in 6 months.
- **A1-B** Oversaw a 6-person support team that closed 300 tickets a month.
- **A1-C** Co-founded the internal automation guild of 40 engineers.
- **A1-D** Contributed to the global release of the App Store for 9,000 users.
- **A1-E** Designed the reporting architecture for 12 dashboards.

## 4. Summary lines, skills bank, credentials

### Headers (as used)
- Acme Corp, Remote, Jan 2020 - Present - Senior Engineer, Platform
"""


@pytest.fixture()
def scope_master(tmp_path):
    p = tmp_path / "scope_master.md"
    p.write_text(SCOPE_MASTER, encoding="utf-8")
    return str(p)


@pytest.mark.parametrize("line", [
    "Led the CRM upgrade across 4,000 endpoints, cutting tickets by 20% in 6 months.",          # headed -> led
    "Leading the CRM upgrade across 4,000 endpoints, cutting tickets by 20% in 6 months.",      # tense
    "Spearheaded the CRM upgrade across 4,000 endpoints, cutting tickets by 20% in 6 months.",  # synonym
    "Managed a 6-person support team that closed 300 tickets a month.",                         # oversaw -> managed * team
    "Supervised a 6-person support team that closed 300 tickets a month.",
    "Founded the internal automation guild of 40 engineers.",                                    # co-founded -> founded
    "Architected the reporting layer for 12 dashboards.",                                        # architecture supports it
    "Contributed to the global release of the App Store for 9,000 users.",                      # no scope word: unchecked
])
def test_scope_accepts_tenses_and_listed_synonyms(scope_master, line):
    from ats_checker.factgate import scope
    assert scope(line, scope_master) == []


@pytest.mark.parametrize("line, claim", [
    ("Spearheaded the global release of the App Store for 9,000 users.", "Spearheaded"),       # inflated
    ("Owned the global release of the App Store for 9,000 users.", "Owned"),
    ("Single-handedly delivered the global release of the App Store for 9,000 users.", "Single-handedly"),
    ("Built the App Store from the ground up for 9,000 users.", "from the ground up"),
    ("Director of the global release of the App Store for 9,000 users.", "Director"),
    ("Founded the CRM upgrade across 4,000 endpoints, cutting tickets by 20% in 6 months.", "Founded"),  # lead != found
    ("Led the internal automation guild of 40 engineers.", "Led"),                                       # found != lead
])
def test_scope_flags_unstated_claims(scope_master, line, claim):
    from ats_checker.factgate import scope
    assert [f.claim for f in scope(line, scope_master)] == [claim]


def test_scope_wildcard_needs_a_people_noun(scope_master):
    from ats_checker.factgate import scope
    assert scope("Managed vendor relationships for the App Store release for 9,000 users.", scope_master) == []


def test_keyword_tiers_follow_posting_structure():
    jd = ("Role: Senior Product Manager, AI Platform\nAbout the role\nYou will own the roadmap and run agentic "
          "workflows reviews. You will improve agentic workflows weekly.\nRequirements\n5+ years of product management "
          "experience\nExperience with SQL and Python\nKubernetes experience is required.\nPreferred Qualifications\n"
          "Experience with Terraform\nFamiliarity with Snowflake is a plus\nBenefits\nWe offer yoga classes and a stipend.\n")
    t = keyword_tiers(jd, ["product manager", "kubernetes", "sql", "agentic workflows", "terraform", "snowflake", "yoga"])
    assert t == {"product manager": "stated", "kubernetes": "stated", "sql": "structural",
                 "agentic workflows": "structural", "terraform": "preferred", "snowflake": "preferred",
                 "yoga": "mentioned"}


JD_WITH_BOILERPLATE = """We are a fintech company changing payments.
Responsibilities
- Build dbt models in SQL and Python for the risk team.
About the team
The team runs our transformation analytics platform.
Benefits
- Medical, dental and vision insurance, parental leave for pregnancy and adoption
- Learning and development stipend
Pay Transparency Disclosure
The base pay range for this role is $150,000 - $180,000 USD.
Requirements
- 3+ years of SQL
- You do not need machine learning experience.
We are an equal opportunity employer. Contact us for a reasonable accommodation during the interview.
#LI-Remote
"""


@pytest.mark.parametrize("text, kept", [
    ("dbt models in SQL and Python", True),        # role section
    ("transformation analytics platform", True),   # team sections describe the work
    ("3+ years of SQL", True),                     # role heading after a skipped section reopens the role text
    ("pregnancy", False),                          # benefits section
    ("Learning and development stipend", False),
    ("$150,000", False),                           # pay section
    ("machine learning", False),                   # "you do not need" line
    ("equal opportunity", False),                  # unheaded legal line
    ("#LI-Remote", False),
    ("fintech company", False),                    # pitch before the role
])
def test_jd_body_drops_employer_pay_and_legal_text(text, kept):
    from ats_checker.scoring import jd_body
    assert (text in jd_body(JD_WITH_BOILERPLATE)) is kept


JD_TALENT_NETWORK = """**About Acme's talent network**
Join our expert network to connect with leading AI labs.
**About Acme projects**
Experts in our network contribute to:
- Training and evaluating AI models in machine learning engineering
- Providing domain-specific feedback to advance AI research
**What we're looking for:**
- Professional experience in Python and PyTorch
**How it works:**
- Apply once: Complete your profile by uploading your resume.
**Next steps**
- Get verified: We review your credentials.
**How to apply**
- Send your resume to our recruiting team.
"""


@pytest.mark.parametrize("text, kept", [
    ("Training and evaluating AI models", True),    # task list after a "contribute to:" lead-in, under an About heading
    ("domain-specific feedback", True),
    ("Python and PyTorch", True),                   # requirements heading
    ("leading AI labs", False),                     # About <company> pitch
    ("Complete your profile", False),               # how it works = application steps
    ("We review your credentials", False),          # next steps
    ("recruiting team", False),                     # how to apply
])
def test_jd_body_keeps_task_lists_and_drops_application_steps(text, kept):
    from ats_checker.scoring import jd_body
    assert (text in jd_body(JD_TALENT_NETWORK)) is kept


def test_bestfit_seeds_the_summary_after_the_bullets(tmp_path):
    from ats_checker.bestfit import BestFit, parse_master
    p = tmp_path / "m.md"
    p.write_text(MASTER.replace("### Headers", "### Summary\n- **S1 [x]** Engineer with 20 years in platforms.\n\n### Headers"),
                 encoding="utf-8")
    bf = BestFit(parse_master(str(p)), "Python", "Engineer", min_per_role=1)
    order = []
    bf.evaluate = lambda ids: (order.append(set(ids)) or 0.0, {})
    bf._ok = lambda ids: True
    bf.run()
    summary_ids = {i.id for i in bf.pool if i.section == "summary"}
    first_summary = next(k for k, ids in enumerate(order) if ids & summary_ids)
    assert all(not (ids & summary_ids) for ids in order[:first_summary])
    assert order[first_summary] - summary_ids, "the summary was scored on a page with no bullets"


TIE_MASTER = """# Master

## 1. ACME - Engineer (Jan 2020 - Present)

- **A1-A** Cut report time by 40% with Python.
- **A2-A** Cut report time by 40% with Python and PyTorch.
- **A3-A** Cut report time by 40% for the finance team.
- **A4-A** Cut ticket volume by 40% for the finance team.

## 4. Summary lines, skills bank, credentials

### Headers (as used)
- Acme Corp, Remote, Jan 2020 - Present - Senior Engineer, Platform
"""


@pytest.fixture()
def tie_bf(tmp_path):
    from ats_checker.bestfit import BestFit, parse_master
    p = tmp_path / "tie.md"
    p.write_text(TIE_MASTER, encoding="utf-8")
    bf = BestFit(parse_master(str(p)), "Python and PyTorch", "Engineer", tags={"keywords": ["Python", "PyTorch"]})
    bf._ok = lambda ids: True
    bf._closeness = lambda iid: {"A3-A": 0.9, "A4-A": 0.4}.get(iid, 0.5)
    return bf


def _scores(final, k=0.5, e=0.5):
    return final, {"K": k, "S": .5, "P": 1.0, "E": e, "F": 1.0}


def test_tie_break_most_keyword_and_evidence_points_first(tie_bf):
    table = {"A1-A": _scores(70, k=.6, e=.5), "A2-A": _scores(70, k=.5, e=.5)}   # A2 names more keywords
    tie_bf.evaluate = lambda ids: table[next(iter(ids))]
    assert tie_bf._best([("add A1-A", {"A1-A"}), ("add A2-A", {"A2-A"})], set())[1] == "add A1-A"


def test_tie_break_most_keywords_second(tie_bf):
    tie_bf.evaluate = lambda ids: _scores(70)
    assert tie_bf._best([("add A1-A", {"A1-A"}), ("add A2-A", {"A2-A"})], set())[1] == "add A2-A"


def test_tie_break_closest_in_meaning_last(tie_bf):
    tie_bf.evaluate = lambda ids: _scores(70)
    assert tie_bf._best([("add A4-A", {"A4-A"}), ("add A3-A", {"A3-A"})], set())[1] == "add A3-A"


def test_tie_break_never_overrides_a_higher_score(tie_bf):
    table = {"A3-A": _scores(70.01, k=.1, e=.1), "A2-A": _scores(70, k=.9, e=.9)}
    tie_bf.evaluate = lambda ids: table[next(iter(ids))]
    assert tie_bf._best([("add A2-A", {"A2-A"}), ("add A3-A", {"A3-A"})], set())[1] == "add A3-A"


def test_tie_break_removal_has_no_incoming_items(tie_bf):
    tie_bf.evaluate = lambda ids: _scores(70)
    cur = {"A1-A", "A3-A"}
    assert tie_bf._best([("remove A1-A", {"A3-A"}), ("swap A1-A -> A2-A", {"A2-A", "A3-A"})], cur)[1] == "swap A1-A -> A2-A"


def test_tie_break_counts_posting_keywords_in_the_item(tie_bf):
    assert (tie_bf._kw_count("A1-A"), tie_bf._kw_count("A2-A"), tie_bf._kw_count("A3-A")) == (1, 2, 0)


JD_COLON_LISTS = """Experts in our network contribute to:

Training and evaluating AI models in Machine Learning Engineering

Creating tasks and deliverables based on real-world scenarios

What we're looking for:

Professional experience in machine learning model development, Python & ML frameworks (PyTorch/TensorFlow)

Strong communication skills

Ability to work independently in a remote environment

Nice to have:

Published research in a peer-reviewed venue
"""


def _themes(jd):
    from ats_checker.scoring import jd_themes
    return dict(jd_themes(jd))


def test_short_item_under_a_colon_heading_stays_in_its_list():
    t = _themes(JD_COLON_LISTS)
    assert "Strong communication skills" in t["What we're looking for"]
    assert "Ability to work independently in a remote environment" in t["What we're looking for"]


def test_short_item_is_not_promoted_to_a_heading():
    assert "Strong communication skills" not in _themes(JD_COLON_LISTS)


def test_next_colon_heading_still_starts_a_theme():
    t = _themes(JD_COLON_LISTS)
    assert t["Nice to have"] == ["Published research in a peer-reviewed venue"]
    assert "Training and evaluating AI models in Machine Learning Engineering" in t["Experts in our network contribute to"]


def test_bold_heading_after_a_colon_list_starts_a_theme():
    jd = "What you'll do:\nBuild ranking models for search\n**Benefits overview**\nWe cover health insurance for the family"
    assert list(_themes(jd)) == ["What you'll do", "Benefits overview"]


def test_plain_headings_without_colons_still_split():
    jd = "Responsibilities\nBuild ranking models for search\nRequirements\nFive years of Python in production systems"
    assert list(_themes(jd)) == ["Responsibilities", "Requirements"]


def test_theme_score_never_pools_bullets(monkeypatch):
    """A theme is scored by single bullets only: adding a weaker bullet can never lower it, and two half-matching
    bullets never add up to one full match."""
    from ats_checker import similarity as sim
    table = {"A": .80, "B": .40, "C": .45}
    monkeypatch.setattr(sim, "sim_matrix", lambda q, d: ([[table.get(x[:1], .9 if "A" in x and "B" in x else .1)
                                                            for x in d] for _ in q], "sentence-transformers"))
    monkeypatch.setattr(sim, "active_models", lambda: ["minilm"])
    one, _, _ = sim.theme_scores([("t", ["need"])], ["A"])
    two, _, _ = sim.theme_scores([("t", ["need"])], ["A", "B"])
    halves, _, _ = sim.theme_scores([("t", ["need"])], ["B", "C"])
    assert one == two == .80 and halves == .45


def test_gemma_is_not_an_active_model(monkeypatch):
    from ats_checker import similarity as sim
    monkeypatch.delenv("ATS_EMBED_MODELS", raising=False)
    assert "gemma" not in sim.active_models() and "gemma" not in sim.MODELS


PDF_SKILLS = """SKILLS
AI/ML & Automation: machine learning models (transformer, embedding), generative AI (Claude, ChatGPT,
Gemini), agentic workflows, MLOps
(model deployment, serving), Python, Node.js
Security & Infrastructure: Zscaler (ZIA/ZPA), CyberArk,
Splunk, PKI
Frameworks: Zero Trust, NIST CSF
"""


@pytest.mark.parametrize("i, start, end", [
    (0, "AI/ML & Automation:", "Python, Node.js"),      # 3 wrapped lines rejoined, "(model deployment" continues
    (1, "Security & Infrastructure:", "Splunk, PKI"),
    (2, "Frameworks:", "NIST CSF"),                    # an unwrapped line stays as is
])
def test_wrapped_pdf_skills_lines_are_rejoined(i, start, end):
    from ats_checker.parse import section
    skills = section(PDF_SKILLS)["skills"]
    assert len(skills) == 3 and skills[i].startswith(start) and skills[i].endswith(end)


def test_skills_rejoin_keeps_each_category_separate():
    from ats_checker.parse import section
    assert [s.split(":")[0] for s in section(PDF_SKILLS)["skills"]] == ["AI/ML & Automation", "Security & Infrastructure",
                                                                       "Frameworks"]


def test_fluff_skips_proper_names():
    assert fluff_in("Closed an OCC MRA for Leveraged Finance by leading the upgrade") == []
    assert fluff_in("Leveraged our platform to cut costs") == ["leveraged"]
    assert fluff_in("Built a robust, seamless pipeline") == ["robust", "seamless"]


def test_typography_is_flagged_and_converted():
    s = "SaaS — 2020–2024 “Led” team’s … a​b 5 years"
    assert ascii_typography(s) == "SaaS - 2020-2024 \"Led\" team's ... ab 5 years"
    assert typographic_chars(s) == ["curly apostrophe", "curly quote", "ellipsis", "em dash", "en dash",
                                    "non-breaking space", "zero-width space"]


@pytest.mark.parametrize("url, want", [
    ("https://boards.greenhouse.io/coreweave/jobs/1", "Greenhouse"),
    ("https://jobs.lever.co/acme/1", "Lever"),
    ("https://citi.wd5.myworkdayjobs.com/x", "Workday"),
    ("https://eeho.fa.us2.oraclecloud.com/hcmUI/x", "Oracle Recruiting Cloud"),
    ("https://www.linkedin.com/jobs/view/1/", "www.linkedin.com"),
    ("not a url", None),
])
def test_ats_vendor(url, want):
    assert vendor_of(url) == want


def test_calibration_counts_only_finished_applications():
    from ats_checker import calibrate as C
    p = Path(tempfile.mkdtemp()) / "o.tsv"
    scores = iter([(92, .9), (70, .4), (85, .7)])
    sc = lambda posting, resume: next(scores)
    for post, evs in [("a", ["applied", "interview", "rejected"]), ("b", ["applied", "ghosted"]), ("c", ["applied", "screen"])]:
        for e in evs:
            C.add(post, "r.txt", e, "2026-10-01", path=p, scorer=sc)
    apps = {a[0]: a[4] for a in C.applications(C.read(p))}
    assert apps == {"a": "interview", "b": "no interview", "c": "in flight"}
    rep = C.report(C.read(p))
    assert "1 in flight" in rep and "rate withheld" in rep and "%" not in rep.split("applying:")[1]
