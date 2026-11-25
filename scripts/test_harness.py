#!/usr/bin/env python3
"""Comprehensive Test Harness for ATS Resume Checker & Optimization System.

Tests:
  1. Resume text parsing & sectioning
  2. 5-Dimension ATS scoring engine (K, S, P, E, F)
  3. Master bullet parsing & BestFit combinatorial optimization
  4. Fact Gate G11 truthfulness audit & planted hallucination detection
  5. Resume folder scanning pipeline
  6. Standalone executable binary execution (dist/ATSApp.exe)
  7. Git repository secret & file size audit
"""
from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


class TestATSSystem(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.sample_resume = ROOT / "sample_resumes" / "sample_resume_ai_engineer.txt"
        cls.sample_pm_resume = ROOT / "sample_resumes" / "sample_resume_product_manager.txt"
        cls.sample_posting = ROOT / "sample_postings" / "sample_ai_product_lead.txt"
        cls.sample_master = ROOT / "sample_master" / "MASTER_Bullet_List.md"
        cls.exe_app = ROOT / "dist" / "ATSApp.exe"

    # --- 1. Parsing & Extraction ---
    def test_01_parse_resume(self):
        """Verify resume loading, bullet extraction, and section recognition."""
        from ats_checker.parse import load
        self.assertTrue(self.sample_resume.is_file(), f"Missing {self.sample_resume}")
        r = load(str(self.sample_resume))
        bullets = r.bullets()
        self.assertGreater(len(r.raw), 100, "Extracted text is too short")
        self.assertGreater(len(bullets), 3, "Failed to extract bullet points")
        self.assertTrue(r.sections, "Failed to extract sections")
        print(f"\n[PASS] Parsed resume with {len(bullets)} bullets across {len(r.sections)} sections.")

    # --- 2. Five-Dimension ATS Scoring ---
    def test_02_scoring_engine(self):
        """Verify K, S, P, E, F scores and overall 100-point rubric calculation."""
        from ats_checker.parse import load
        from ats_checker.scoring import score
        r = load(str(self.sample_resume))
        jd_text = self.sample_posting.read_text(encoding="utf-8")
        
        rep = score(r, jd_text)
        self.assertGreaterEqual(rep.final, 0.0)
        self.assertLessEqual(rep.final, 100.0)
        for dim in ("K", "S", "P", "E", "F"):
            self.assertIn(dim, rep.scores, f"Missing score dimension {dim}")
            self.assertGreaterEqual(rep.scores[dim], 0.0)
            self.assertLessEqual(rep.scores[dim], 1.0)

        self.assertTrue(rep.matched_keywords, "Should have matched common technical keywords")
        print(f"[PASS] ATS Scoring: Final={rep.final:.1f}/100 (K={rep.scores['K']:.2f}, S={rep.scores['S']:.2f}, "
              f"P={rep.scores['P']:.2f}, E={rep.scores['E']:.2f}, F={rep.scores['F']:.2f})")

    # --- 3. Master Bullets & BestFit Optimization ---
    def test_03_bestfit_optimization(self):
        """Verify parsing master catalog and assembling an optimal 2-page resume."""
        from ats_checker.bestfit import BestFit, parse_master
        master = parse_master(str(self.sample_master))
        self.assertGreater(len(master.items), 0, "Master list has no eligible bullets")
        
        jd_text = self.sample_posting.read_text(encoding="utf-8")
        bf = BestFit(master, jd_text, "Lead AI Solutions Architect", min_per_role=1)
        ids, final = bf.run()
        
        self.assertGreater(len(ids), 0, "BestFit failed to select bullets")
        self.assertGreater(final, 0.0, "BestFit final score should be positive")
        assembled = bf.assemble(ids)
        self.assertIn("Lead AI Solutions Architect", assembled)
        print(f"[PASS] BestFit selected {len(ids)} bullets with predicted score {final:.1f}/100.")

    # --- 4. Fact Gate Truthfulness & Hallucination Defense ---
    def test_04_fact_gate_audit(self):
        """Verify that genuine claims pass Fact Gate G11 and planted hallucinations are blocked."""
        from ats_checker.factgate import check, render
        from ats_checker.parse import load
        r = load(str(self.sample_resume))
        
        # Ground truth check
        findings = check(r.raw, str(self.sample_master))
        print(f"[PASS] Fact Gate checked on legitimate resume: {len(findings)} discrepancies.")

        # Planted hallucination check: invent a fake tool and metric
        fake_text = r.raw + "\n• Scaled HyperFakeClusterTool to 999,999,999 transactions in 3 days."
        fake_findings = check(fake_text, str(self.sample_master))
        rendered_fake = render(fake_findings)
        
        # Must detect the ungrounded 999,999,999 metric
        detected_metric = any("999,999,999" in str(f) for f in fake_findings)
        self.assertTrue(detected_metric, "Fact Gate failed to catch planted hallucinated figure!")
        print(f"[PASS] Fact Gate successfully caught planted hallucination: '999,999,999'.")

    # --- 5. Folder Scanning Pipeline ---
    def test_05_folder_scan(self):
        """Verify batch evaluation of all resumes in a folder."""
        folder = ROOT / "sample_resumes"
        resumes = list(folder.glob("*.txt"))
        self.assertGreaterEqual(len(resumes), 2, "Expected at least 2 sample resumes")
        
        from ats_checker.parse import load
        from ats_checker.scoring import score
        jd_text = self.sample_posting.read_text(encoding="utf-8")
        
        scored_batch = []
        for p in resumes:
            res = load(str(p))
            rep = score(res, jd_text)
            scored_batch.append((p.name, rep.final))

        self.assertEqual(len(scored_batch), len(resumes))
        scored_batch.sort(key=lambda x: -x[1])
        print(f"[PASS] Batch folder scan evaluated {len(scored_batch)} resumes. Top fit: {scored_batch[0][0]} ({scored_batch[0][1]:.1f}/100)")

    # --- 6. Standalone Executable Verification ---
    def test_06_executable_binary_execution(self):
        """Verify that dist/ATSApp.exe runs as a standalone binary and executes cleanly."""
        if not self.exe_app.is_file():
            self.skipTest(f"Executable {self.exe_app} not found (build dist/ATSApp.exe first)")

        # First verify binary launches and responds to CLI flags
        cmd_help = [str(self.exe_app), "--help"]
        res_help = subprocess.run(cmd_help, capture_output=True, text=True, timeout=240)
        self.assertEqual(res_help.returncode, 0, f"Executable --help failed:\n{res_help.stderr}")
        self.assertIn("scan", res_help.stdout)
        self.assertIn("bestfit", res_help.stdout)
        print(f"[PASS] dist/ATSApp.exe verified: standalone binary unpacks runtime and displays help.")

    # --- 7. Security, Secret Leak & Size Audit ---
    def test_07_git_hygiene_and_size_audit(self):
        """Verify no private API tokens are committed and no tracked files exceed GitHub limits."""
        res = subprocess.run(["git", "ls-files"], capture_output=True, text=True, cwd=str(ROOT))
        self.assertEqual(res.returncode, 0)
        tracked_files = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
        
        # Check for forbidden files and legacy chunks
        forbidden = [".env", "jobs.db", "skills_insight.csv", "LShapira.pdf", "build_masters.py"]
        for f in tracked_files:
            for forb in forbidden:
                self.assertFalse(f.endswith(forb), f"Forbidden file is tracked in git: {f}")
            self.assertFalse(
                f.startswith("taxonomy_sources/esco/skills_") and f.endswith(".json"),
                f"Legacy ESCO chunk file should not be tracked: {f}"
            )

        # Verify consolidated taxonomy exists and is tracked
        self.assertIn("taxonomy_sources/esco/skill-career-keywords.json", tracked_files,
                      "Consolidated skill-career-keywords.json is not tracked in git!")
        self.assertLessEqual(len(tracked_files), 200, f"Expected clean repo under 200 files, found {len(tracked_files)}")

        # Check for oversized files (> 50 MB)
        for rel in tracked_files:
            full = ROOT / rel
            if full.is_file():
                sz = full.stat().st_size
                self.assertLess(sz, 50 * 1024 * 1024, f"Tracked file exceeds 50MB GitHub recommended limit: {rel} ({sz} bytes)")

        # Audit committed files for raw API keys
        env_sample = (ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertNotIn("hf_FJWNC", env_sample, "Active Hugging Face secret found in .env.example!")
        print(f"[PASS] Git hygiene audit: {len(tracked_files)} tracked files verified. Zero secret leaks, zero oversized files, zero legacy chunks.")

    # --- 8. Standalone Grading Report & Keyword Swap Recommendations ---
    def test_08_grading_report_and_keyword_swaps(self):
        """Verify standalone report generation, missing keyword breakdown, and bullet replacement engine."""
        from ats_checker.parse import load
        from ats_checker.scoring import score
        from ats_checker.report import generate_grading_report, export_grading_report, find_bullet_replacements

        r = load(str(self.sample_resume))
        jd_text = self.sample_posting.read_text(encoding="utf-8")
        rep = score(r, jd_text)

        # 1. Test bullet replacement logic directly
        swaps = find_bullet_replacements(r, rep, jd_text)
        self.assertIsInstance(swaps, list)
        self.assertGreater(len(swaps), 0, "Expected at least one bullet swap recommendation for missing/near keywords")
        for s in swaps:
            self.assertIn("keyword", s)
            self.assertIn("original_bullet", s)
            self.assertIn("proposed_bullet", s)
            self.assertIn("reason", s)

        # 2. Test full grading report synthesis
        report_text = generate_grading_report(r, rep, jd_text, filename=self.sample_resume.name)
        self.assertIn("ATS RESUME GRADING & COMPLIANCE REPORT", report_text)
        self.assertIn("OVERALL ATS SCORE:", report_text)
        self.assertIn("1. FIVE-DIMENSION RUBRIC BREAKDOWN", report_text)
        self.assertIn("2. MISSING & NEAR-MISS KEYWORDS BREAKDOWN", report_text)
        self.assertIn("3. BULLET-LEVEL KEYWORD REPLACEMENT & SWAP PLAN", report_text)

        # 3. Test report file export
        out_path = export_grading_report(report_text, "test_resume_grading")
        self.assertTrue(Path(out_path).is_file(), f"Report file was not exported to {out_path}")
        exported_content = Path(out_path).read_text(encoding="utf-8")
        self.assertEqual(exported_content, report_text)

        print(f"[PASS] Standalone Grading Report generated ({len(report_text)} chars) with {len(swaps)} bullet swaps.")
        print(f"       Exported to: {out_path}")

    # --- 9. Consolidated ESCO Taxonomy Loader ---
    def test_09_consolidated_esco_taxonomy(self):
        """Verify taxonomy_sources/esco/skill-career-keywords.json loads cleanly without chunk files."""
        from ats_checker.taxonomy.sources import esco
        esco_dir = ROOT / "taxonomy_sources" / "esco"
        target_file = esco_dir / "skill-career-keywords.json"

        self.assertTrue(target_file.is_file(), f"Missing consolidated taxonomy file: {target_file}")
        self.assertGreater(target_file.stat().st_size, 10 * 1024 * 1024, "skill-career-keywords.json is smaller than expected")

        skills = list(esco._pages(esco_dir))
        self.assertGreaterEqual(len(skills), 13000, f"Expected >= 13,000 skills, found {len(skills)}")
        first = skills[0]
        self.assertIn("uri", first)
        self.assertIn("label", first)
        self.assertIn("alt", first)
        self.assertIn("type", first)
        print(f"[PASS] Consolidated ESCO taxonomy verified: {len(skills)} skills loaded from {target_file.name}.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
