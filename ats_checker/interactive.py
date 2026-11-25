"""Interactive standalone console runner for ATS Resume Checker & Optimizer.

Runs completely independently of any AI agent or external CLI.
Prompts user for:
  - A folder of existing resumes (.pdf, .docx, .txt)
  - OR a master resume bullets file (.md)
  - Job posting details
Runs ATS scoring, fact gate validation, best-fit generation, and exports reports.
"""
from __future__ import annotations

import datetime
import os
import sys
from pathlib import Path


def _ask_path(prompt: str, default: str = "", must_exist: bool = True, is_dir: bool = False) -> str:
    while True:
        shown_default = f" [{default}]" if default else ""
        val = input(f"{prompt}{shown_default}: ").strip()
        if not val and default:
            val = default
        if not val:
            print("Please enter a valid path.")
            continue
        p = Path(val).expanduser().resolve()
        if must_exist:
            if is_dir and not p.is_dir():
                print(f"Directory not found: {p}. Please try again.")
                continue
            if not is_dir and not p.is_file():
                print(f"File not found: {p}. Please try again.")
                continue
        return str(p)


def _get_job_description() -> tuple[str, str]:
    """Returns (job_title_or_name, job_body_text)."""
    print("\n--- JOB POSTING INPUT ---")
    print("How would you like to provide the target job posting?")
    print("  [1] Load job posting from text file (.txt, .json)")
    print("  [2] Paste job description text directly")
    print("  [3] Use bundled sample job posting (Accenture / Citi sample)")
    
    choice = input("Enter choice [1/2/3] (default 1): ").strip() or "1"
    
    if choice == "2":
        title = input("Enter Job Title / Company (optional): ").strip() or "Target Job"
        print("Paste the job description below. Enter an empty line or EOF/Ctrl-Z when done:")
        lines = []
        try:
            while True:
                line = input()
                lines.append(line)
        except (EOFError, KeyboardInterrupt):
            pass
        body = "\n".join(lines).strip()
        if not body:
            print("No text pasted. Using default empty job description.")
        return title, body

    elif choice == "3":
        root = Path(__file__).resolve().parent.parent
        samples = list((root / "postings").glob("*.txt"))
        if samples:
            sample = samples[0]
            print(f"Loading sample posting: {sample.name}")
            return sample.stem, sample.read_text(encoding="utf-8", errors="replace")
        return "Sample Job", "Looking for AI Product Leader with Python, machine learning and cloud architecture experience."

    else:
        path = _ask_path("Enter path to job posting file (.txt / .json)")
        from .parse import read_text
        text = read_text(path)
        from .jd_parser import parse_posting_file
        jobs = parse_posting_file(text)
        if jobs:
            print(f"Detected {len(jobs)} posting(s) in file:")
            for j in jobs:
                print(f"  [{j['num']}] {j['company']} - {j['role'][:60]}")
            sel = input(f"Select job number (1-{len(jobs)}) or [A]ll combined (default 1): ").strip()
            if sel.isdigit() and 1 <= int(sel) <= len(jobs):
                j = jobs[int(sel) - 1]
                return f"{j['company']} - {j['role']}", j["body"]
        return Path(path).stem, text


def scan_resume_folder_interactive():
    """Evaluate all resumes in a folder against a job posting."""
    print("\n" + "=" * 70)
    print("MODE 1: SCAN A FOLDER OF EXISTING RESUMES")
    print("=" * 70)

    root = Path(__file__).resolve().parent.parent
    default_dir = str(root / "resumes") if (root / "resumes").is_dir() else str(root)
    folder = _ask_path("Enter folder path containing existing resumes", default=default_dir, is_dir=True)

    exts = {".pdf", ".docx", ".txt"}
    resume_files = []
    for r_dir, _, files in os.walk(folder):
        for f in sorted(files):
            if any(f.lower().endswith(ext) for ext in exts):
                resume_files.append(os.path.join(r_dir, f))

    if not resume_files:
        print(f"No .pdf, .docx, or .txt resumes found in {folder}!")
        return

    print(f"\nFound {len(resume_files)} resume file(s) in folder:")
    for i, rf in enumerate(resume_files[:15], 1):
        print(f"  {i}. {os.path.basename(rf)}")
    if len(resume_files) > 15:
        print(f"  ... and {len(resume_files) - 15} more.")

    job_title, job_body = _get_job_description()

    print("\nRunning ATS analysis on all resumes...")
    from .parse import load, format_parse_issues
    from .scoring import score, jd_body
    from .cli import render as cli_render
    from .fixes import recommend, render_fixes

    results = []
    detailed_reports = []

    for idx, path in enumerate(resume_files, 1):
        fname = os.path.basename(path)
        sys.stdout.write(f"\rEvaluating [{idx}/{len(resume_files)}]: {fname[:40]:<40}")
        sys.stdout.flush()
        try:
            r = load(path)
            rep = score(r, job_body)
            parse_review = format_parse_issues(r)
            fix_rec = render_fixes(recommend(r, rep, jd_body(job_body)))
            results.append((fname, rep.final, rep.scores))
            
            rep_text = f"=== RESUME: {fname} ===\n"
            rep_text += cli_render(rep, bool(job_body)) + "\n"
            if parse_review:
                rep_text += "\n--- PARSER HYGIENE ISSUES ---\n" + parse_review + "\n"
            if fix_rec:
                rep_text += "\n--- RECOMMENDED POINT-ESTIMATED FIXES ---\n" + fix_rec + "\n"
            detailed_reports.append(rep_text)
        except Exception as exc:
            results.append((fname, 0.0, {}))
            detailed_reports.append(f"=== RESUME: {fname} ===\nERROR: {exc}\n")

    print("\n\n" + "=" * 70)
    print(f"ATS SCAN SUMMARY REPORT — Target: {job_title}")
    print("=" * 70)
    print(f"{'Resume File':<35} {'Total':>7} {'K(Keys)':>8} {'S(Sem)':>8} {'P(PSO)':>8} {'E(Evid)':>8} {'F(Fmt)':>8}")
    print("-" * 84)

    for fname, final, s in sorted(results, key=lambda x: -x[1]):
        k = s.get("K", 0.0)
        sem = s.get("S", 0.0)
        p = s.get("P", 0.0)
        e = s.get("E", 0.0)
        f = s.get("F", 0.0)
        print(f"{fname[:34]:<35} {final:>6.1f} {k:>8.2f} {sem:>8.2f} {p:>8.2f} {e:>8.2f} {f:>8.2f}")

    # Export report to output folder
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = root / "output"
    out_dir.mkdir(exist_ok=True)
    out_file = out_dir / f"scan_report_{stamp}.txt"
    with open(out_file, "w", encoding="utf-8") as fh:
        fh.write(f"ATS EVALUATION REPORT\nGenerated: {datetime.datetime.now().isoformat()}\nTarget: {job_title}\n\n")
        fh.write("\n\n".join(detailed_reports))

    print("-" * 84)
    print(f"Full detailed report saved to: {out_file}")

    view = input("\nWould you like to view the top-scoring detailed report now? [y/N]: ").strip().lower()
    if view == "y" and detailed_reports:
        print("\n" + detailed_reports[0])


def process_master_bullets_interactive():
    """Generate best-fit resume from a master resume bullets file."""
    print("\n" + "=" * 70)
    print("MODE 2: BEST-FIT RESUME GENERATION FROM MASTER BULLET LIST")
    print("=" * 70)

    root = Path(__file__).resolve().parent.parent
    sample_master = root / "sample_master" / "MASTER_Bullet_List.md"
    default_master = str(sample_master) if sample_master.is_file() else ""
    
    master_path = _ask_path("Enter path to Master Resume Bullets file (.md)", default=default_master)

    from .bestfit import BestFit, parse_master
    from .scoring import score
    from .factgate import check as fact_check, render as fact_render
    from .cli import render as cli_render

    try:
        master = parse_master(master_path)
    except Exception as exc:
        print(f"Error parsing master bullets file: {exc}")
        return

    print(f"\nLoaded master bullet list successfully:")
    print(f"  Candidate Name: {master.name or '(from header)'}")
    print(f"  Eligible Bullets: {len(master.items)} across {len(master.roles)} role(s)")
    if master.excluded:
        print(f"  Excluded Bullets (no figures / unconfirmed): {len(master.excluded)}")

    job_title, job_body = _get_job_description()

    headline = input("\nEnter candidate headline line [default: Target Title | Current Roles]: ").strip()
    if not headline:
        headline = f"{job_title} | Enterprise Technology Leader"

    name_slug = input("Enter output filename slug [default: BestFit_Resume]: ").strip() or "BestFit_Resume"

    print("\nRunning Best-Fit bullet optimization (maximizing whole-resume score under 2-page budget)...")
    bf = BestFit(master, job_body, headline, min_per_role=1)
    ids, final = bf.run()
    assembled = bf.assemble(ids)

    print("\n" + "=" * 70)
    print(f"OPTIMIZATION COMPLETE: Predicted Score {final:.1f}/100 ({len(ids)} bullets selected)")
    print("=" * 70)
    print("Selected bullet IDs:")
    print("  " + ", ".join(ids))

    print("\n--- FACT GATE VERIFICATION (G11 Truthfulness Check) ---")
    findings = fact_check(assembled, master_path)
    fg_lines = fact_render(findings)
    if not fg_lines:
        print("  [PASSED] All figures, tools, attributions, and titles verify against master.")
    else:
        print("\n".join("  " + l for l in fg_lines))

    # ATS Scoring on the assembled resume
    print("\n--- ATS SCORE BREAKDOWN ---")
    rep = score(assembled, job_body)
    print(cli_render(rep, bool(job_body)))

    # Save output
    out_dir = root / "output"
    out_dir.mkdir(exist_ok=True)
    out_file = out_dir / f"{name_slug}.txt"
    out_file.write_text(assembled, encoding="utf-8")
    print(f"\nAssembled best-fit resume saved to: {out_file}")

    # Ask if user wants to render to DOCX / PDF
    render_choice = input("Render to ATS-formatted DOCX and PDF? [y/N]: ").strip().lower()
    if render_choice == "y":
        try:
            from .render import render as do_render
            docx_out, pdf_out, passed_gates, failures = do_render(str(out_file), str(out_dir), job_body)
            print(f"DOCX created: {docx_out}")
            if pdf_out:
                print(f"PDF created: {pdf_out}")
            print(f"Verification gates passed: {', '.join(passed_gates)}")
            if failures:
                print(f"Gate warnings: {failures}")
        except Exception as exc:
            print(f"Note: Rendering to PDF requires Microsoft Word (COM). DOCX error: {exc}")


def audit_fact_gate_interactive():
    """Audit an existing resume against a master bullets file for truthfulness."""
    print("\n" + "=" * 70)
    print("MODE 3: FACT-GATE AUDIT (Verify Resume Against Master Bullet List)")
    print("=" * 70)

    root = Path(__file__).resolve().parent.parent
    sample_master = root / "sample_master" / "MASTER_Bullet_List.md"
    default_master = str(sample_master) if sample_master.is_file() else ""

    resume_path = _ask_path("Enter path to resume file (.pdf, .docx, .txt)")
    master_path = _ask_path("Enter path to master resume bullets file (.md)", default=default_master)

    from .parse import load
    from .factgate import check as fact_check, render as fact_render

    try:
        r = load(resume_path)
        findings = fact_check(r.text, master_path)
        lines = fact_render(findings)
        print("\n--- FACT GATE AUDIT FINDINGS ---")
        if not lines:
            print("  [PASS] Zero discrepancies found:")
            print("    - Every number and percentage is grounded in the master list.")
            print("    - Every tool is recognized in the master list.")
            print("    - All role titles match official dates and employers.")
            print("    - No attribution drift (delegated work claimed as direct build).")
        else:
            print("\n".join(lines))
    except Exception as exc:
        print(f"Error running fact gate: {exc}")


def interactive_main():
    """Main interactive console entry point."""
    while True:
        print("\n" + "=" * 70)
        print("         ATS RESUME CHECKER & OPTIMIZATION SYSTEM")
        print("=" * 70)
        print("Please choose an operation:")
        print("  [1] Scan a folder of existing resumes against a job posting")
        print("  [2] Generate best-fit resume from Master Resume Bullets file")
        print("  [3] Audit a resume against Master Resume Bullets (Truthfulness Check)")
        print("  [4] Launch Graphical User Interface (GUI)")
        print("  [5] Exit")
        print("-" * 70)

        choice = input("Enter choice [1-5]: ").strip()

        if choice == "1":
            scan_resume_folder_interactive()
        elif choice == "2":
            process_master_bullets_interactive()
        elif choice == "3":
            audit_fact_gate_interactive()
        elif choice == "4":
            print("Launching Graphical User Interface...")
            from .gui import main as gui_main
            gui_main()
        elif choice in ("5", "q", "exit"):
            print("Goodbye!")
            break
        else:
            print("Invalid choice, please enter 1, 2, 3, 4, or 5.")


if __name__ == "__main__":
    interactive_main()
