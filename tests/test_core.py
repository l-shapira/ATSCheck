import os
import tempfile
from ats_checker.canon import skills_in, date_ranges
from ats_checker.copycheck import copied_lines
from ats_checker.parse import load
from ats_checker.pso import analyze
from ats_checker.rewrite import suggest
from ats_checker.scoring import score

RESUME = """Jane Doe
jane@example.com

EXPERIENCE
- Responsible for network security and firewall management.
- Implemented network segmentation and deployed Palo Alto firewalls across 8 datacenter VLANs, reducing unauthorized access attempts by 86% within 9 months.

SKILLS
Python, Terraform, k8s

EDUCATION
BS Computer Science
"""
JD = """We need a security engineer.
- Experience designing network segmentation with firewall platforms such as Palo Alto
- Strong Terraform and Kubernetes automation skills
"""


def _load(text):
    fd, p = tempfile.mkstemp(suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    return load(p)


def test_alias_normalization():
    assert {"kubernetes", "python"} <= skills_in("k8s and Python3")


def test_dates():
    assert date_ranges("Jan 2020 - Mar 2020")[0][2] == 3


def test_pso_strong_vs_weak():
    strong = analyze("Implemented network segmentation using Palo Alto across 8 VLANs, reducing incidents by 86% within 9 months")
    weak = analyze("Responsible for network security and firewall management")
    assert strong.P > weak.P and strong.E > weak.E
    assert weak.weak_opener


def test_rewrite_never_invents_numbers():
    s = suggest(analyze("Responsible for firewall management"))
    assert "[METRIC" in s["draft"] and not any(c.isdigit() for c in s["draft"])


def test_copy_detection():
    jd = "Design and implement scalable data pipelines using modern cloud technologies for analytics"
    assert copied_lines(["Design and implement scalable data pipelines using modern cloud technologies"], jd)
    assert not copied_lines(["Built Kafka ingestion handling 4 TB/day"], jd)


def test_score_and_keywords():
    rep = score(_load(RESUME), JD)
    assert 0 <= rep.final <= 100
    assert "kubernetes" in rep.matched_keywords
    assert rep.scores["P"] > 0


def test_recommended_fixes():
    from ats_checker.fixes import recommend
    r = _load(RESUME + "\n")
    rep = score(r, JD)
    fx = recommend(r, rep, JD)
    cats = {f.category for f in fx}
    assert "statement" in cats
    assert all(f.est_points >= 0 for f in fx)
    weak = next(f for f in fx if "Responsible for" in f.where)
    assert "[METRIC" in weak.draft


def test_cause_effect_is_one_claim_and_tightened():
    from ats_checker.atomize import atomize
    from ats_checker.tighten import tighten
    b = "Built a Kafka pipeline handling 4 TB/day and cut report latency from 12s to 2s"
    assert atomize(b) == [b]
    assert tighten(b) == "Built a Kafka pipeline handling 4 TB/day, cutting report latency from 12s to 2s"
    assert tighten("Led a team and hired 3 engineers") == "Led a team and hired 3 engineers"


def test_fuzzy_keyword_variant():
    from ats_checker.scoring import fuzzy_variant
    assert fuzzy_variant("kubernetes", {"kubernetis", "python"}) == "kubernetis"
    assert fuzzy_variant("go", {"golang"}) is None


def test_evidence_index_and_dupes():
    from ats_checker.evidence import EvidenceIndex
    idx = EvidenceIndex(["Deployed Palo Alto firewalls across 8 VLANs",
                         "Rolled out Palo Alto firewalls on 8 VLANs",
                         "Organized the annual company picnic"])
    assert "Palo Alto" in idx.search("firewall deployment", 1)[0][0]
    assert any(i == 0 and j == 1 for i, j, _ in idx.near_duplicates(0.85))


def test_problem_first_bullet_is_complete_pso():
    from ats_checker.pso import analyze
    a = analyze("Removed the physical risk of roof inspections by building an agentic vision workflow, "
                "producing reports in minutes.")
    assert a.problem and a.solution and a.outcome and not a.metrics  # structure counted, number still demanded
    assert not analyze("Significantly improved reliability of cloud systems.").outcome


def test_posting_is_scored_by_theme_not_line():
    from ats_checker.scoring import jd_themes, jd_body
    jd = ("Our company story is long and flowery and goes on for quite a while here.\n\n"
          "You Are:\n\nA builder who ships fast and works across many disciplines daily.\n\n"
          "Invent & Build\n\nPrototype rapidly from a brief into something tangible.\n\n"
          "If you can imagine it, you should be able to rough it out.\n")
    th = dict(jd_themes(jd_body(jd)))
    assert "Invent & Build" in th and len(th["Invent & Build"]) == 2
    assert not any("company story" in ln for ls in th.values() for ln in ls)


def test_docx_list_paragraphs_and_markerless_lines_are_bullets(tmp_path):
    import docx
    from docx.oxml import OxmlElement
    from ats_checker.parse import load
    d = docx.Document()
    d.add_paragraph("EXPERIENCE")
    p = d.add_paragraph("Led migration of 40 services to Kubernetes, cutting deploy time from 2 hours to 9 minutes")
    num = OxmlElement("w:numPr")
    p._p.get_or_add_pPr().append(num)  # Word list paragraph: bullet lives in metadata, not text
    f = tmp_path / "r.docx"
    d.save(f)
    assert len(load(str(f)).bullets()) == 1
    t = tmp_path / "plain.txt"  # no markers at all
    t.write_text("EXPERIENCE\nAcme Corp, New York, Jan 2020 - Present\nLed migration of 40 services to Kubernetes "
                 "and cut deploy time from 2 hours to 9 minutes\n")
    assert len(load(str(t)).bullets()) == 1


def test_docx_list_paragraphs_and_markerless_lines_are_bullets(tmp_path):
    import docx
    from docx.oxml import OxmlElement
    from ats_checker.parse import load
    d = docx.Document()
    d.add_paragraph("EXPERIENCE")
    p = d.add_paragraph("Led migration of 40 services to Kubernetes, cutting deploy time from 2 hours to 9 minutes")
    p._p.get_or_add_pPr().append(OxmlElement("w:numPr"))  # Word list paragraph: bullet lives in metadata
    f = tmp_path / "r.docx"
    d.save(f)
    assert len(load(str(f)).bullets()) == 1
    t = tmp_path / "plain.txt"  # no markers at all
    t.write_text("EXPERIENCE\nAcme Corp, New York, Jan 2020 - Present\nLed migration of 40 services to Kubernetes "
                 "and cut deploy time from 2 hours to 9 minutes\n")
    assert len(load(str(t)).bullets()) == 1


MASTER_MD = """## 1. ACME - Founder (Jan 2025 - Present)

### A1. Cost
- **A1-A [BEST]** Cut per-unit cost to one-tenth of baseline by building an orchestration framework across 3 offerings.
- **A1-B [SHORT]** Cut per-unit cost by 90% across 3 offerings — with an orchestration framework.
- **A1-C [CONFIRM: count?]** Cut cost across [N] offerings.

### A2. Speed
- **A2-A [BEST]** Increased review speed ~5x by converting the judge model to ONNX Runtime after comparing 4 models.
- **A2-B** Improved review speed with a faster model.

### A3. Other (use only for infrastructure roles)
- **A3-A** Kept 4 clusters highly available.

## 4. Summary lines, skills bank, credentials

### Summary building blocks (pick 2-3)
- **S1 [AI product]** AI product builder with 30+ years in enterprise IT.

### Skills bank (use the lines that match the posting)
- **AI/ML:** agentic workflows, ONNX Runtime

### Education and certifications
- Western Governors University (WGU), Information Assurance - Coursework Completed
- CISSP (ISC2) May 2023

### Contact
- JANE DOE
- Newark, NJ - jane@example.com

### Headers (as used)
- Acme, LLC, Remote, Jan 2025 - Present - Founder
"""


def test_parse_master_filters_and_groups(tmp_path):
    from ats_checker.bestfit import parse_master
    p = tmp_path / "m.md"
    p.write_text(MASTER_MD, encoding="utf-8")
    m = parse_master(str(p))
    ids = [i.id for i in m.items]
    assert ids == ["A1-A", "A1-B", "A2-A", "S1"]
    reasons = dict(m.excluded)
    assert reasons["A1-C"] == "needs confirmation"
    assert reasons["A2-B"].startswith("no number")
    assert reasons["A3-A"].startswith("group restricted")
    assert "—" not in m.items[1].text and m.items[1].group == "A1"
    assert m.roles == {"1": "Founder, Acme, LLC, Remote, Jan 2025 - Present"}
    assert m.name == "JANE DOE" and m.education[0].startswith("Western") and m.certs == ["CISSP (ISC2) May 2023"]


def test_bestfit_one_variant_per_group_and_budget(tmp_path):
    from ats_checker.bestfit import BestFit, parse_master
    p = tmp_path / "m.md"
    p.write_text(MASTER_MD, encoding="utf-8")
    bf = BestFit(parse_master(str(p)), "Product lead with agentic AI and cost optimization", "Product Lead",
                 min_per_role=1)
    ids, final = bf.run()
    groups = [bf.by_id[i].group for i in ids]
    assert len(groups) == len(set(groups)) and "S1" in ids
    assert bf.lines(ids) <= bf.budget and final > 0
    assert "[" not in bf.assemble(ids)


def test_est_lines_calibrated_on_two_page_resume():
    from ats_checker.bestfit import DEFAULT_MAX_LINES, est_lines
    v9 = "output/jobs/Leeor_Shapira_7_CoreWeave_v9.txt"
    if os.path.exists(v9):  # rendered at exactly 2 pages
        assert est_lines(open(v9, encoding="utf-8").read()) <= DEFAULT_MAX_LINES


def test_summary_blocks_may_not_repeat_a_figure(tmp_path):
    from ats_checker.bestfit import BestFit, parse_master
    md = MASTER_MD.replace("- **S1 [AI product]** AI product builder with 30+ years in enterprise IT.\n",
                           "- **S1 [AI product]** AI product builder with 30+ years in enterprise IT.\n"
                           "- **S2 [lead]** Technology leader, 30+ years in enterprise IT across 8,000+ users.\n"
                           "- **S3 [scale]** Led programs across 8,000+ users and ~100 applications.\n")
    p = tmp_path / "m.md"
    p.write_text(md, encoding="utf-8")
    bf = BestFit(parse_master(str(p)), "AI product lead", "Lead", min_per_role=1)
    assert not bf._ok({"S1", "S2"}) and not bf._ok({"S2", "S3"}) and bf._ok({"S1", "S3"})
