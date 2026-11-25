"""ats scan RESUME [--jd JD]  |  ats merge R1 R2 ... --jd JD [-o OUT]  |  ats bestfit --jd JD --headline H --name N"""
import argparse
from .parse import load, read_text
from .scoring import score, TARGETS, jd_body
from .merge import merge
from .fixes import recommend, render_fixes


def adjacent_lines(adj: dict) -> list:
    """Adjacency report: full adjacency (stem or both models) first, then partial (shares a word with the keyword)."""
    L = []
    for title, part in (("Adjacent keywords (resume says it in other words; NOT counted - approve to add as a keyword "
                         "alias):", False),
                        ("Partial matches (share a word with the keyword; the models cannot judge the rest - "
                         "weaker, NOT counted):", True)):
        rows = [(k, v) for k, v in sorted(adj.items()) if v[2].startswith("partial") == part]
        if rows:
            L += ["", title]
            for k, (p, sc, how, f, ln) in rows:
                L += [f"  {k} [as '{f}']  <-  \"{p}\"  ({how})", f"        in: {ln[:130]}"]
    return L


def render(rep, with_jd: bool) -> str:
    L = [f"FINAL SCORE: {rep.final:.1f}/100  (similarity backend: {rep.backend})"]
    for k, v in rep.scores.items():
        flag = f"   < target {TARGETS[k]:.2f}" if k in rep.below_target else ""
        L.append(f"  {k}: {v:.2f}{flag}")
    if with_jd:
        def tier(k):
            surface = rep.matched_surfaces.get(k, k)
            label = f"{k} (as '{surface}')" if surface.lower() != k.lower() else k
            return f"{label} ({rep.tiers[k]})" if k in rep.tiers else label
        L += ["", f"Matched keywords: {', '.join(map(tier, rep.matched_keywords)) or '-'}",
              "Missing keywords (add ONLY if truthfully applicable, inside a bullet showing real use): "
              f"{', '.join(map(tier, rep.missing_keywords)) or '-'}",
              "  (importance from the posting itself: stated = it says required or it is in the title; structural = "
              "under a requirements heading or repeated; preferred = nice-to-have only; mentioned = once, elsewhere. "
              "Shown for prioritizing; K does not weight it.)"]
        if rep.concepts:
            L += ["", f"CONCEPT MAP (S uses this; prose similarity for reference: {rep.prose_s:.2f})"]
            for th, sc, cov, den in rep.concept_themes:
                L.append(f"  {sc:.2f}  {th}  ({cov}/{den})")
            gaps = [c for c in rep.concepts if c.status == "gap" and c.kind == "skill"]
            L += ["", "Gaps (skill tags with no evidence):"] + [f"  - {c.tag}  [{c.theme}]  posting: {c.posting}" for c in gaps]
            imp = [c for c in rep.concepts if c.status == "implied"]
            if imp:
                L += ["", "Implied by other evidence (do not state):"] + [f"  - {c.tag}: {c.evidence[0][:90]}" for c in imp]
            ex = [c for c in rep.concepts if c.example]
            if ex:
                L += ["", "Examples behind each quality (decoded claim -> best-supporting resume line; counts at >= 0.80):"]
                for c in sorted(ex, key=lambda c: -c.example[0]):
                    flag = "" if c.example[0] >= 0.80 else ("   <- keyword hit, no example supports it" if c.how == "keyword" else "   <- no example found")
                    L += [f"  {c.example[0]:.2f} [{c.how or 'none'}] {c.tag}{flag}", f"        {c.example[1][:110]}"]
        if rep.via_concept:
            L += ["", "Matched through the skill taxonomy (counted in K; a recruiter's exact-wording search would miss "
                  "these, so use the posting's wording where truthful):"]
            for k, (how, form, path) in sorted(rep.via_concept.items()):
                why = "same skill" if how == "same" else "narrower skill: " + " > ".join(path)
                L.append(f"  posting: {k}  |  resume: {form}  ({why})")
        if rep.near_keywords:
            L += ["", "Near-miss keywords (present only in another wording; an exact-match search would miss them):"]
            L += [f"  posting: {p}  |  resume: {f}" for f, p in rep.near_keywords.values()]
        if rep.adjacent:
            L += adjacent_lines(rep.adjacent)
        if rep.title[0]:
            a = {1.0: "in headline", 0.5: "partly in headline"}.get(rep.title[1], "NOT in headline")
            L += ["", f"Target title: {rep.title[0]} - {a}"]
        if rep.themes:
            L += ["", "Posting themes (semantic fit; weakest first):"]
            L += [f"  {t[1]:.2f}  {t[0]}" + (f"   <- {t[3]}" if t[3] else "") for t in sorted(rep.themes, key=lambda t: t[1])]
        gaps = [(t[0], ln, sc, ev) for t in rep.themes for ln, sc, ev in t[4] if sc < 0.50]
        if gaps:
            L += ["", "Posting lines weakly covered (below 0.50) - each is a specific requirement to address or ignore:"]
            for theme, ln, sc, ev in sorted(gaps, key=lambda g: g[2]):
                L += [f"  {sc:.2f} [{theme}] {ln}", f"        closest resume text: {ev[:120]}"]
        if rep.copied:
            L += ["", "VERBATIM JOB-POSTING COPY DETECTED (rewrite in your own context):"]
            L += [f"  [{r:.0%}] {ln}" for ln, r, _ in rep.copied]
    from .similarity import FALLBACK_ERRORS
    if FALLBACK_ERRORS:
        L += ["", f"WARNING: embedding models failed {len(FALLBACK_ERRORS)} time(s); S used the TF-IDF fallback and is "
              f"NOT comparable to model scores. First error: {FALLBACK_ERRORS[0]}"]
    if rep.fluff:
        L += ["", f"AI/cliche fluff: {', '.join(rep.fluff)}"]
    if rep.format_issues:
        L += ["", "Format/ATS hygiene:"] + [f"  - {i}" for i in rep.format_issues]
    return "\n".join(L)


def _taxonomy(a):
    from pathlib import Path
    from . import taxonomy as tx
    if a.tcmd == "build":
        from .taxonomy.build import build, RAW_DEFAULT
        build(a.source, Path(a.raw) if a.raw else RAW_DEFAULT)
        return
    if not tx.available():
        raise SystemExit("no taxonomy yet: run  python -m ats_checker taxonomy build")
    if a.tcmd == "status":
        import sqlite3
        from .taxonomy.db import DB_PATH
        con = sqlite3.connect(DB_PATH)
        for row in con.execute("SELECT source, version, fetched, concepts, aliases, license FROM meta ORDER BY source"):
            print(f"{row[0]:14s} {row[1]:45s} fetched {row[2]}  {row[3]:>6} concepts {row[4]:>7} aliases")
            print(f"{'':14s} {row[5]}")
        return
    if a.tcmd == "lookup":
        term = " ".join(a.term)
        hits = tx.lookup(term)
        if not hits:
            print(f"'{term}': not in the taxonomy")
        for cid, label, typ, anc in hits:
            print(f"{cid}  [{typ}]  {label}")
            if anc:
                print(f"    broader: {' > '.join(anc)}")
        return
    if a.tcmd == "scan":
        from .jd_parser import strip_posting_meta
        text = strip_posting_meta(read_text(a.file))
        seen = {}
        for m in tx.concepts_in(text):
            seen.setdefault(m.norm, (m.surface, m.ids, 0))
            sf, ids, n = seen[m.norm]
            seen[m.norm] = (sf, ids, n + 1)
        print(f"{len(seen)} taxonomy concepts in {a.file}:")
        for k, (sf, ids, n) in sorted(seen.items(), key=lambda kv: (-kv[1][2], kv[0])):
            hot = " [hot]" if any(tx.is_hot(c) for c in ids) else ""
            srcs = ",".join(sorted({c.split(":")[0] for c in ids}))
            print(f"  {n}x  {sf}{hot}  -> {tx.label_of(ids[0])}  ({srcs})")
        return
    if a.tcmd == "unknown":
        import json
        from .jd_parser import strip_posting_meta
        from .taxonomy.build import RAW_DEFAULT
        from .taxonomy.discover import candidates, wikidata
        cands = candidates(strip_posting_meta(read_text(a.file)))
        print(f"{len(cands)} term(s) in {a.file} that no taxonomy source resolves:")
        pending = []
        for t, n in sorted(cands.items(), key=lambda kv: (-kv[1], kv[0])):
            wd = [] if a.no_wikidata else wikidata(t)
            print(f"  {n}x  {t}")
            for qid, lab, desc, cls in wd:
                print(f"        Wikidata {qid}: {lab} - {desc[:90]}  [{', '.join(cls[:3]) or 'no class'}]")
            pending.append({"term": t, "count": n, "type": "", "aliases": [], "broader": [],
                            "wikidata": [{"id": q, "label": lb, "description": d, "classes": c} for q, lb, d, c in wd]})
        out = RAW_DEFAULT / "approved" / f"pending_{Path(a.file).stem}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(pending, indent=1, ensure_ascii=False), encoding="utf-8")
        print(f"\nReview list written to {out}\nCopy the terms you approve (with a type, any aliases and broader skill "
              f"names) into {out.parent / 'approved.json'}, then run: python -m ats_checker taxonomy build --source approved")
        return


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ats")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("resume")
    s.add_argument("--jd")
    s.add_argument("--tags", help="concept map JSON (default: <jd>.tags.json beside the posting if it exists)")
    m = sub.add_parser("merge")
    m.add_argument("resumes", nargs="+")
    m.add_argument("--jd", required=True)
    m.add_argument("-o", "--out")
    q = sub.add_parser("searchable", help="check PDFs are searchable; OCR image-only ones into a new folder")
    q.add_argument("path", help="a PDF or a folder of PDFs")
    q.add_argument("--out", default="", help="output folder (default: AtsSearchable next to the source)")
    q.add_argument("--check-only", action="store_true", help="classify only; write nothing")
    r_ = sub.add_parser("render", help="render the master .txt to ATS-safe DOCX + PDF (Word) and verify gates G1-G9")
    r_.add_argument("master")
    r_.add_argument("--jd")
    r_.add_argument("--out", default="output")
    b_ = sub.add_parser("bestfit", help="pick the master-list bullets that maximize the whole-resume score for a posting")
    b_.add_argument("--jd", required=True)
    b_.add_argument("--headline", required=True, help="line under the name, e.g. target title | current roles")
    b_.add_argument("--name", required=True, help="output file stem, e.g. Leeor_Shapira_7_CoreWeave_v10")
    b_.add_argument("--master", default=None, help="master bullet list (default: E:/all_resumes/MASTER_Bullet_List.md)")
    b_.add_argument("--skills", help="skills lines file (default: <jd>.skills.txt beside the posting, else the master bank)")
    b_.add_argument("--tags", help="concept map JSON (default: <jd>.tags.json beside the posting if it exists)")
    b_.add_argument("--require", nargs="*", default=[], help="ids that must be included, e.g. C12-C")
    b_.add_argument("--exclude", nargs="*", default=[], help="ids that must not be used")
    b_.add_argument("--min-per-role", type=int, default=2)
    b_.add_argument("--max-summary", type=int, default=4)
    b_.add_argument("--max-lines", type=float, default=None, help="estimated line budget (default: calibrated 2 pages)")
    b_.add_argument("--min-fill", type=float, default=0.94, help="share of the line budget the page must reach")
    b_.add_argument("--baseline", help="existing resume .txt to compare sub-scores against")
    b_.add_argument("--render", action="store_true", help="render DOCX/PDF and shrink until all gates pass")
    b_.add_argument("--out", default="output")
    t_ = sub.add_parser("taxonomy", help="build or query the public skill taxonomy (O*NET, ESCO, Stack Exchange, NICE, ...)")
    tsub = t_.add_subparsers(dest="tcmd", required=True)
    tb = tsub.add_parser("build", help="download/refresh sources into ats_checker/data/taxonomy.sqlite")
    tb.add_argument("--source", nargs="*", help="sources to (re)build (default: all)")
    tb.add_argument("--raw", help="folder for downloaded source files (default: taxonomy_sources/ beside the package)")
    tsub.add_parser("status", help="sources, versions and fetch dates")
    tl = tsub.add_parser("lookup", help="concepts an exact term maps to, with their broader concepts")
    tl.add_argument("term", nargs="+")
    ts = tsub.add_parser("scan", help="taxonomy concepts found in a posting or resume (the keyword review list)")
    ts.add_argument("file")
    tu = tsub.add_parser("unknown", help="posting terms no source knows yet, with Wikidata suggestions to review")
    tu.add_argument("file")
    tu.add_argument("--no-wikidata", action="store_true", help="list candidates only")
    of = sub.add_parser("occfit", help="occupations a resume or posting reads like, from US job-ad skill demand")
    of.add_argument("file")
    of.add_argument("--top", type=int, default=5)
    ca = sub.add_parser("calibrate", help="log application outcomes and check whether scores predict interviews")
    ca.add_argument("posting", nargs="?", help="posting file (to log an event); omit to print the report")
    ca.add_argument("outcome", nargs="?", help="applied | screen | interview | offer | rejected | ghosted | withdrawn")
    ca.add_argument("--resume", help="resume file that was sent (required for the first event of a posting)")
    ca.add_argument("--date", help="YYYY-MM-DD (default today)")
    bc = sub.add_parser("benchcompare", help="compare our keyword verdicts with an external ATS checker's list")
    bc.add_argument("resume")
    bc.add_argument("--jd", required=True)
    bc.add_argument("--tool", default="novoresume", help="folder under postings/benchmarks/ (default: novoresume)")
    a = ap.parse_args(argv)
    if a.cmd == "benchcompare":
        from .benchcompare import compare, load_external, render as render_cmp
        print(render_cmp(compare(load(a.resume), read_text(a.jd), load_external(a.jd, a.tool), a.tool)))
        return
    if a.cmd == "taxonomy":
        return _taxonomy(a)
    if a.cmd == "calibrate":
        from . import calibrate
        if a.posting:
            if not a.outcome:
                raise SystemExit("give the outcome after the posting")
            row = calibrate.add(a.posting, a.resume or "", a.outcome, a.date or "")
            print(f"logged: {row['posting']} {row['outcome']} (FinalScore {row['final']}, K {row['K']})")
        print(calibrate.report(calibrate.read()))
        return
    if a.cmd == "occfit":
        from . import occfit
        if not occfit.available():
            raise SystemExit("no job-ad demand data: run  python -m ats_checker taxonomy build --source unesco_gst")
        text = read_text(a.file)
        print(occfit.render(occfit.fit(text, a.top), len(occfit.skills_in(text))))
        return
    if a.cmd == "bestfit":
        return _bestfit(a)
    if a.cmd == "render":
        from .render import render as do_render
        jd = read_text(a.jd) if a.jd else ""
        from pathlib import Path
        from .concepts import load_tags
        tp = Path(a.jd).with_suffix(".tags.json") if a.jd else None
        rep = do_render(a.master, a.out, jd, load_tags(str(tp)) if tp and tp.is_file() else None)
        print(f"DOCX: {rep.docx}\nPDF:  {rep.pdf}\n")
        for g in rep.gates:
            print(f"  {g.id} {'PASS' if g.ok else 'FAIL'}  {g.name}" + (f"  [{g.detail}]" if g.detail else ""))
        print("\nALL GATES PASS" if rep.ok else "\nGATE FAILURE: do not submit these files")
        raise SystemExit(0 if rep.ok else 1)
    if a.cmd == "searchable":
        from pathlib import Path
        from .searchable import classify, make_searchable
        p = Path(a.path)
        files = sorted(p.glob("*.pdf")) if p.is_dir() else [p]
        label = {"native": "Native Searchable", "ocr": "OCR Searchable", "image_only": "IMAGE ONLY (needs OCR)"}
        for f in files:
            if a.check_only:
                c = classify(str(f))
                print(f"{f.name:40s} {label[c.status]}" + (f"  [{c.error}]" if c.error else ""))
                continue
            r = make_searchable(str(f), a.out)
            msg = f"{f.name:40s} {label.get(r.original, r.original)}"
            if r.ocred:
                msg += f" -> OCR'd ({r.words} words) -> {label.get(r.final, r.final)}  {r.output}"
            print(msg + (f"  ERROR: {r.error}" if r.error else ""))
            for w in r.warnings:
                print(f"    warning: {w}")
        return
    if a.cmd == "scan":
        full = read_text(a.jd) if a.jd else ""  # score() needs the whole posting: the title line precedes the role section
        r = load(a.resume)
        from pathlib import Path
        from .concepts import load_tags
        tp = Path(a.tags) if a.tags else (Path(a.jd).with_suffix(".tags.json") if a.jd else None)
        tags = load_tags(str(tp)) if tp and tp.is_file() else None
        rep = score(r, full, tags, adjacency=bool(full))
        from .report import generate_grading_report, export_grading_report
        report_text = generate_grading_report(r, rep, full, a.resume)
        print(report_text)
        out_file = export_grading_report(report_text, Path(a.resume).stem)
        print(f"\n[Grading & Bullet Swap Report saved to: {out_file}]")
        from .parse import format_parse_issues
        parse_review = format_parse_issues(r)
        if parse_review:
            print("\n" + parse_review)
        from .atsvendor import posting_vendor
        v = posting_vendor(full) if full else None
        if v:
            note = (" (keyword search there matches the posting's exact wording: the exact-match K above is the number "
                    "that counts)" if v[0] == "Greenhouse" else "" if " " in v[0] or "." not in v[0]
                    else " (a job board or careers site: the employer's ATS is not known from this link)")
            print(f"\nApplicant tracking system: {v[0]}{note}")
        from . import factgate
        if Path(factgate.DEFAULT_MASTER).exists():
            print()
            print("\n".join(factgate.render(factgate.check(r.raw))))
        print()
        print(render_fixes(recommend(r, rep, jd_body(full))))
    else:
        out = merge(a.resumes, jd_body(read_text(a.jd)))
        if a.out:
            with open(a.out, "w", encoding="utf-8") as f:
                f.write(out)
        else:
            print(out)


def _bestfit(a):
    import os
    from pathlib import Path
    from .bestfit import DEFAULT_MASTER, BestFit, parse_master, write_log
    from .concepts import load_tags
    jd = read_text(a.jd)
    sk = Path(a.skills) if a.skills else Path(a.jd).with_suffix(".skills.txt")
    skills = [ln.strip() for ln in sk.read_text(encoding="utf-8").splitlines() if ln.strip()] if sk.is_file() else None
    tp = Path(a.tags) if a.tags else Path(a.jd).with_suffix(".tags.json")
    tags = load_tags(str(tp)) if tp.is_file() else None
    bf = BestFit(parse_master(a.master or DEFAULT_MASTER), jd, a.headline, skills, a.max_lines,
                 a.min_per_role, a.max_summary, a.require, a.exclude, tags, a.min_fill)
    ids, final = bf.run()
    os.makedirs(a.out, exist_ok=True)
    txt = os.path.join(a.out, f"{a.name}.txt")
    rrep = None
    while True:
        with open(txt, "w", encoding="utf-8", newline="\n") as f:
            f.write(bf.assemble(ids))
        if not a.render:
            break
        from .render import render as do_render
        rrep = do_render(txt, a.out, jd, tags)
        failed = {g.id for g in rrep.gates if not g.ok}
        if "G5" in failed:                    # over 2 pages: drop the cheapest bullet
            ids, final = bf.shrink(ids)
            continue
        bad = bf.unparsed(ids, rrep.pdf)      # every render: a split bullet can pass the score-parity gate
        if not bad:
            break
        bf.ban(bad, "PDF parse splits this bullet (wrapped line read as a job header)")
        ids, final = bf.run()
    final, scores = bf.evaluate(ids)
    base = None
    if a.baseline:
        br = score(load(a.baseline), jd, tags)
        base = (br.final, dict(br.scores))
    log = os.path.join(a.out, f"{a.name}.selection.md")
    write_log(log, bf, ids, final, scores, base, rrep)
    print(f"FINAL SCORE: {final:.1f}/100  " + "  ".join(f"{k}={v:.2f}" for k, v in scores.items()))
    if base:
        print(f"baseline:    {base[0]:.1f}/100  " + "  ".join(f"{k}={v:.2f}" for k, v in base[1].items()))
    print(f"text: {txt}\nlog:  {log}")
    kr = score(load(txt), jd, tags, adjacency=True)
    from .similarity import FALLBACK_ERRORS
    if FALLBACK_ERRORS:
        print(f"WARNING: embedding models failed {len(FALLBACK_ERRORS)} time(s) during this run; S used the TF-IDF "
              f"fallback for those scores. First error: {FALLBACK_ERRORS[0]}")
    print(f"Matched keywords: {', '.join(kr.matched_keywords) or '-'}")
    print(f"Missing keywords: {', '.join(kr.missing_keywords) or '-'}")
    print("\n".join(adjacent_lines(kr.adjacent)))
    if rrep:
        for g in rrep.gates:
            print(f"  {g.id} {'PASS' if g.ok else 'FAIL'}  {g.name}" + (f"  [{g.detail}]" if g.detail else ""))
        print("\nALL GATES PASS" if rrep.ok else "\nGATE FAILURE: do not submit these files")
        raise SystemExit(0 if rrep.ok else 1)


if __name__ == "__main__":
    main()
