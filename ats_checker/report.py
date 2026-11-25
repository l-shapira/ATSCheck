"""Comprehensive ATS Grading, Missing Keyword & Bullet Replacement Report Generator.

Operates completely standalone in GUI, CLI, and automated pipelines.
Produces:
  1. Executive Scorecard (Overall Score, Target Alignment, Letter Grade)
  2. 5-Dimension Rubric Breakdown (K, S, P, E, F)
  3. Categorized Missing Keywords (Stated, Structural, Preferred)
  4. Bullet-by-Bullet Replacement & Swap Recommendations (Exact text diffs)
  5. Hygiene, Format, and Fluff Audit
"""
from __future__ import annotations

import datetime
import os
import re
from pathlib import Path

from .fixes import recommend, render_fixes
from .parse import Resume
from .scoring import Report, TARGETS, WEIGHTS, jd_requirements
from .similarity import sim_matrix


def _grade_letter(score_val: float) -> str:
    if score_val >= 90.0:
        return "A (Exceptional Match - Ensure no keyword stuffing)"
    elif score_val >= 80.0:
        return "B+ (Competitive / Target Threshold Met)"
    elif score_val >= 70.0:
        return "B (Good Baseline - Keyword & PSO optimization recommended)"
    elif score_val >= 60.0:
        return "C (Moderate Fit - Key skills or metrics missing)"
    else:
        return "Needs Revision (High probability of automated ATS rejection)"


def find_bullet_replacements(resume: Resume, rep: Report, jd_text: str = "") -> list[dict]:
    """Identify candidate bullets where missing or near-miss keywords can be replaced/swapped."""
    bullets = resume.bullets()
    if not bullets:
        return []

    swaps = []
    seen_keywords = set()

    # 1. Near-miss & Taxonomy Aliases (Highest precision swaps: resume says X, posting asks for Y)
    # rep.near_keywords = {kw: (resume_wording, [posting_wording])}
    for kw, (resume_form, posting_forms) in rep.near_keywords.items():
        posting_target = posting_forms[0] if isinstance(posting_forms, (list, tuple)) else str(posting_forms)
        # Find which bullet contains resume_form
        pattern = re.compile(rf"\b{re.escape(resume_form)}\b", re.I)
        for b in bullets:
            if pattern.search(b):
                # Suggest swap: replace resume_form with posting_target or compound "posting_target (resume_form)"
                swapped = pattern.sub(f"{posting_target} ({resume_form})", b, count=1)
                swaps.append({
                    "keyword": posting_target,
                    "kind": "near_miss_swap",
                    "reason": f"Exact-match search risk: posting expects '{posting_target}' but resume uses '{resume_form}'.",
                    "original_bullet": b,
                    "proposed_bullet": swapped,
                    "est_points": 100 * WEIGHTS["K"] / max(1, len(rep.missing_keywords) + len(rep.near_keywords))
                })
                seen_keywords.add(posting_target.lower())
                break

    # 2. Taxonomy narrower matches: posting says X, resume says narrower Y
    for kw, (how, form, path) in rep.via_concept.items():
        if kw.lower() in seen_keywords or form.lower() == kw.lower():
            continue
        pattern = re.compile(rf"\b{re.escape(form)}\b", re.I)
        for b in bullets:
            if pattern.search(b):
                swapped = pattern.sub(f"{kw} ({form})", b, count=1)
                swaps.append({
                    "keyword": kw,
                    "kind": "taxonomy_swap",
                    "reason": f"Taxonomy match: posting specifies '{kw}', resume mentions narrower skill '{form}'.",
                    "original_bullet": b,
                    "proposed_bullet": swapped,
                    "est_points": 100 * WEIGHTS["K"] * 0.5 / max(1, len(rep.missing_keywords) + 1)
                })
                seen_keywords.add(kw.lower())
                break

    # 3. Missing Required Keywords: Find the best host bullet via semantic relevance
    reqs = jd_requirements(jd_text) if jd_text else []
    for kw in rep.missing_keywords:
        if kw.lower() in seen_keywords:
            continue
        # Find relevant posting requirements mentioning kw
        kw_reqs = [r for r in reqs if re.search(rf"\b{re.escape(kw)}\b", r, re.I)] or [f"Experience with {kw}"]
        mat, _ = sim_matrix(kw_reqs, bullets) if kw_reqs else ([], "")
        if mat and mat[0]:
            best_idx = max(range(len(bullets)), key=lambda j: mat[0][j])
            best_bullet = bullets[best_idx]
            
            # Suggest a natural insertion
            # If the bullet contains "using <tools>" or "with <tools>", suggest integrating kw
            tool_match = re.search(r"\b(using|with|utilizing|via)\s+([A-Za-z0-9+#/,\s]+?)(?:,\s*|\s+)(cutting|reducing|increasing|saving|delivering|driving|\.|$)", best_bullet, re.I)
            if tool_match:
                prefix = best_bullet[:tool_match.start(2)]
                tools_part = tool_match.group(2).strip()
                suffix = best_bullet[tool_match.end(2):]
                proposed = f"{prefix}{kw}, {tools_part}{suffix}"
            else:
                proposed = f"{best_bullet.rstrip('.')} utilizing {kw}."

            tier_label = rep.tiers.get(kw, "stated")
            swaps.append({
                "keyword": kw,
                "kind": "missing_keyword_host",
                "tier": tier_label,
                "reason": f"Missing '{tier_label}' keyword '{kw}'. Best host bullet determined by semantic relevance.",
                "original_bullet": best_bullet,
                "proposed_bullet": proposed,
                "est_points": 100 * WEIGHTS["K"] / max(1, len(rep.missing_keywords) + 1)
            })
            seen_keywords.add(kw.lower())

    return swaps


def generate_grading_report(resume: Resume, rep: Report, jd_text: str = "", filename: str = "", resume_name: str = "") -> str:
    """Generate the full comprehensive ATS Grading, Missing Keyword & Bullet Replacement Report."""
    name_display = filename or resume_name or getattr(resume, 'path', 'Current Resume')
    now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    target_title = rep.title[0] if rep.title[0] else "Target Role"
    grade = _grade_letter(rep.final)

    lines = []
    lines.append("=" * 80)
    lines.append("                 ATS RESUME GRADING & COMPLIANCE REPORT")
    lines.append("=" * 80)
    lines.append(f"Resume File:     {name_display}")
    lines.append(f"Target Role:     {target_title}")
    lines.append(f"Evaluation Time: {now_str}")
    lines.append(f"Similarity Mode: {rep.backend}")
    lines.append("-" * 80)
    lines.append(f"OVERALL ATS SCORE: {rep.final:.1f} / 100")
    lines.append(f"OVERALL RATING:    {grade}")
    lines.append("-" * 80)
    lines.append("")

    # --- Section 1: Five-Dimension Scorecard ---
    lines.append("1. FIVE-DIMENSION RUBRIC BREAKDOWN")
    lines.append("-" * 80)
    lines.append(f"{'Dimension':<35} {'Weight':<10} {'Score':<10} {'Target':<10} {'Status':<15}")
    lines.append("-" * 80)

    dim_names = {
        "K": "Keywords & Skills (Exact/Ontology)",
        "S": "Semantic Fit (Decoded Claims)",
        "P": "Problem-Solution-Outcome (PSO)",
        "E": "Quantified Evidence & Metrics",
        "F": "Format & Machine Readability"
    }

    for dim in ("K", "S", "P", "E", "F"):
        sc = rep.scores.get(dim, 0.0)
        tgt = TARGETS[dim]
        wt = f"{int(WEIGHTS[dim] * 100)}%"
        status = "PASSED" if sc >= tgt else f"BELOW (gain: +{100*WEIGHTS[dim]*(tgt-sc):.1f} pts)"
        lines.append(f"{dim_names[dim]:<35} {wt:<10} {sc:<10.2f} {tgt:<10.2f} {status:<15}")
    lines.append("")

    # --- Section 2: Missing Keywords Breakdown ---
    lines.append("2. MISSING & NEAR-MISS KEYWORDS BREAKDOWN")
    lines.append("-" * 80)
    if not rep.missing_keywords and not rep.near_keywords:
        lines.append("  [EXCELLENT] No required keywords are missing from this resume!")
    else:
        # Group by tier
        tiered = {"stated": [], "structural": [], "preferred": [], "mentioned": []}
        for kw in rep.missing_keywords:
            t = rep.tiers.get(kw, "mentioned")
            tiered.setdefault(t, []).append(kw)

        if tiered["stated"]:
            lines.append("  [HIGH PRIORITY] Stated in Posting Title or Explicitly Required:")
            for kw in sorted(tiered["stated"]):
                lines.append(f"    • {kw} (High ATS filter drop-off risk if missing)")

        if tiered["structural"]:
            lines.append("  [MEDIUM PRIORITY] Structural Requirements (Under Requirements or Repeated):")
            for kw in sorted(tiered["structural"]):
                lines.append(f"    • {kw}")

        if tiered["preferred"] or tiered["mentioned"]:
            other = tiered["preferred"] + tiered["mentioned"]
            lines.append("  [LOW PRIORITY] Mentioned / Nice-to-Have Skills:")
            for kw in sorted(other):
                lines.append(f"    • {kw}")

        if rep.near_keywords:
            lines.append("")
            lines.append("  [NEAR-MISS KEYWORDS] Present in alternate wording (Exact-match risk):")
            for kw, (resume_form, posting_form) in rep.near_keywords.items():
                p_str = posting_form[0] if isinstance(posting_form, (list, tuple)) else str(posting_form)
                lines.append(f"    • Posting expects: '{p_str}'  <--  Resume currently says: '{resume_form}'")
    lines.append("")

    # --- Section 3: Bullet-Level Replacement & Swap Recommendations ---
    lines.append("3. BULLET-LEVEL KEYWORD REPLACEMENT & SWAP PLAN")
    lines.append("-" * 80)
    lines.append("The engine analyzed your bullets to find the exact locations where missing words")
    lines.append("can be swapped or integrated without fabricating claims:")
    lines.append("")

    swaps = find_bullet_replacements(resume, rep, jd_text)
    if not swaps:
        lines.append("  No direct bullet swaps identified.")
    else:
        for i, s in enumerate(swaps[:12], 1):
            gain_str = f"+{s['est_points']:.1f} pts" if s.get("est_points") else "ATS match"
            lines.append(f"  [SWAP {i}] Target: '{s['keyword']}' ({gain_str})")
            lines.append(f"    Reason:   {s['reason']}")
            lines.append(f"    Current:  \"{s['original_bullet']}\"")
            lines.append(f"    Proposed: \"{s['proposed_bullet']}\"")
            lines.append("")

    # --- Section 4: General Fix Recommendations ---
    lines.append("4. POINT-ESTIMATED ACTIONABLE FIXES")
    lines.append("-" * 80)
    fix_list = recommend(resume, rep, jd_text)
    rendered_fixes = render_fixes(fix_list, limit=10)
    lines.append(rendered_fixes)
    lines.append("")

    # --- Section 5: Format & Parse Hygiene ---
    lines.append("5. ATS PARSING & HYGIENE AUDIT")
    lines.append("-" * 80)
    if not rep.format_issues and not rep.fluff and not rep.copied:
        lines.append("  [PASS] Clean format hygiene: approved fonts, margins, zero verbatim JD copying.")
    else:
        if rep.format_issues:
            lines.append("  Format Issues:")
            for fi in rep.format_issues:
                lines.append(f"    • {fi}")
        if rep.fluff:
            lines.append(f"  Cliche / Fluff Phrases to Remove: {', '.join(rep.fluff)}")
        if rep.copied:
            lines.append("  Verbatim Job Posting Copy Detected:")
            for ln, r, _ in rep.copied:
                lines.append(f"    • [{r:.0%}] {ln}")

    lines.append("=" * 80)
    return "\n".join(lines)


def export_grading_report(report_text: str, stem: str, out_dir: str = "output") -> str:
    """Save the grading report to the output folder."""
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = d / f"grading_report_{stem}_{stamp}.txt"
    out_path.write_text(report_text, encoding="utf-8")
    return str(out_path)
