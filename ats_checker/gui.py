"""Tkinter GUI for ATS Resume Checker."""
import os
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


def _resource_path(rel: str) -> str:
    """Resolve path to bundled data files when running as a PyInstaller exe."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


# When running as a PyInstaller exe, __file__ inside the package points to _MEIPASS,
# so ats_checker/canon.py's Path(__file__).parent / "data" already resolves correctly.
# No monkey-patching needed; this is a no-op kept for clarity.
def _patch_env():
    pass


def _count_urls(text: str) -> int:
    return sum(1 for ln in text.splitlines() if "linkedin.com/jobs/" in ln.strip())


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        _patch_env()
        self.title("ATS Resume Checker & Optimizer")
        self.resizable(True, True)
        self.minsize(860, 720)
        self._jobs: list = []          # [{num, company, role, body}]
        self._job_text: str = ""       # full raw posting text (for "all jobs")
        self._master_path: str = ""    # path to master resume bullets file (.md)
        self._busy = False
        self._build_ui()

    # ------------------------------------------------------------------ UI --

    def _build_ui(self):
        pad = {"padx": 8, "pady": 4}

        # ---- Step 1: Job Postings ----
        f1 = ttk.LabelFrame(self, text="STEP 1 — Job Postings", padding=8)
        f1.pack(fill="x", **pad)

        ttk.Label(f1, text="Paste up to 10 LinkedIn job URLs (one per line):").pack(anchor="w")

        url_row = ttk.Frame(f1)
        url_row.pack(fill="x")

        self._url_text = tk.Text(url_row, height=6, width=60, wrap="none",
                                 font=("Courier", 9))
        sb_url = ttk.Scrollbar(url_row, orient="vertical",
                               command=self._url_text.yview)
        self._url_text.configure(yscrollcommand=sb_url.set)
        self._url_text.pack(side="left", fill="both", expand=True)
        sb_url.pack(side="left", fill="y")

        btn_col = ttk.Frame(url_row)
        btn_col.pack(side="left", padx=(6, 0), anchor="n")
        self._fetch_btn = ttk.Button(btn_col, text="Fetch (0 URLs)",
                                     command=self._on_fetch)
        self._fetch_btn.pack(fill="x", pady=(0, 4))
        ttk.Button(btn_col, text="Load file...",
                   command=self._on_load_file).pack(fill="x", pady=(0, 4))
        ttk.Button(btn_col, text="Paste text...",
                   command=self._on_paste_job).pack(fill="x", pady=(0, 4))
        self._url_count_lbl = ttk.Label(btn_col, text="0 URLs  (max 10)",
                                        foreground="gray")
        self._url_count_lbl.pack()

        self._url_text.bind("<KeyRelease>", self._on_url_key)

        job_row = ttk.Frame(f1)
        job_row.pack(fill="x", pady=(6, 0))
        ttk.Label(job_row, text="Select job:").pack(side="left")
        self._job_var = tk.StringVar()
        self._job_combo = ttk.Combobox(job_row, textvariable=self._job_var,
                                       state="readonly", width=70)
        self._job_combo.pack(side="left", padx=(6, 0))

        # ---- Step 2: Resume Files / Master Bullets ----
        f2 = ttk.LabelFrame(self, text="STEP 2 — Resume Inputs (Folder of Resumes or Master Bullets File)", padding=8)
        f2.pack(fill="x", **pad)

        # Master bullets row
        m_frame = ttk.Frame(f2)
        m_frame.pack(fill="x", pady=(0, 6))
        self._master_lbl = ttk.Label(m_frame, text="Master bullets file: (none selected)", foreground="gray",
                                     font=("Segoe UI", 9, "italic"))
        self._master_lbl.pack(side="left", fill="x", expand=True)
        ttk.Button(m_frame, text="Select Master Bullets...",
                   command=self._on_select_master).pack(side="right")

        res_row = ttk.Frame(f2)
        res_row.pack(fill="x")

        self._res_list = tk.Listbox(res_row, height=5, selectmode="extended",
                                    font=("Courier", 9))
        sb_res = ttk.Scrollbar(res_row, orient="vertical",
                               command=self._res_list.yview)
        self._res_list.configure(yscrollcommand=sb_res.set)
        self._res_list.pack(side="left", fill="both", expand=True)
        sb_res.pack(side="left", fill="y")

        res_btn = ttk.Frame(res_row)
        res_btn.pack(side="left", padx=(6, 0), anchor="n")
        ttk.Button(res_btn, text="Add Folder...",
                   command=self._on_add_folder).pack(fill="x", pady=(0, 2))
        ttk.Button(res_btn, text="Add Files...",
                   command=self._on_add_resumes).pack(fill="x", pady=(0, 2))
        ttk.Button(res_btn, text="Remove",
                   command=self._on_remove_resume).pack(fill="x", pady=(0, 2))
        ttk.Button(res_btn, text="Clear All",
                   command=self._on_clear_resumes).pack(fill="x")

        # ---- Action buttons ----
        act = ttk.Frame(self)
        act.pack(fill="x", **pad)
        self._scan_btn = ttk.Button(act, text="Scan Resumes vs Job",
                                    command=self._on_scan)
        self._scan_btn.pack(side="left", padx=(0, 6))
        self._bestfit_btn = ttk.Button(act, text="Generate Best-Fit from Master",
                                       command=self._on_bestfit)
        self._bestfit_btn.pack(side="left", padx=(0, 6))
        self._factgate_btn = ttk.Button(act, text="Fact-Gate Audit",
                                        command=self._on_factgate)
        self._factgate_btn.pack(side="left", padx=(0, 6))
        self._merge_btn = ttk.Button(act, text="Merge Best Sections",
                                     command=self._on_merge)
        self._merge_btn.pack(side="left")

        # ---- Output ----
        f3 = ttk.LabelFrame(self, text="Output", padding=8)
        f3.pack(fill="both", expand=True, **pad)

        self._out = tk.Text(f3, wrap="word", state="disabled",
                            font=("Courier", 9))
        sb_out = ttk.Scrollbar(f3, orient="vertical", command=self._out.yview)
        self._out.configure(yscrollcommand=sb_out.set)
        self._out.pack(side="left", fill="both", expand=True)
        sb_out.pack(side="right", fill="y")

        # ---- Bottom bar ----
        bot = ttk.Frame(self)
        bot.pack(fill="x", **pad)
        ttk.Button(bot, text="Save output...",
                   command=self._on_save).pack(side="left")
        self._status = ttk.Label(bot, text="Ready", foreground="gray")
        self._status.pack(side="right")

    # ---------------------------------------------------------------- Events -

    def _on_url_key(self, _event=None):
        n = _count_urls(self._url_text.get("1.0", "end"))
        n = min(n, 10)
        self._url_count_lbl.config(
            text=f"{n} URL{'s' if n != 1 else ''}  (max 10)",
            foreground="red" if n >= 10 else "gray",
        )
        self._fetch_btn.config(
            text=f"Fetch ({n} URL{'s' if n != 1 else ''})" if n else "Fetch (0 URLs)"
        )

    def _on_fetch(self):
        raw = self._url_text.get("1.0", "end")
        urls = [ln.strip() for ln in raw.splitlines()
                if "linkedin.com/jobs/" in ln.strip()][:10]
        if not urls:
            messagebox.showwarning("No URLs", "Paste at least one LinkedIn job URL.")
            return
        self._set_busy(True)
        self._append_output(f"Fetching {len(urls)} posting(s)...\n")

        def _run():
            from .fetcher import fetch_postings, records_to_txt

            def _cb(i, n, company, role):
                msg = f"  [{i}/{n}] {company or '?'} | {role or '(parse failed)'}\n"
                self.after(0, lambda m=msg: self._append_output(m))

            records = fetch_postings(urls, delay=2.0, progress_cb=_cb)
            txt = records_to_txt(records)

            # Save to postings/ directory beside the project
            from pathlib import Path
            import datetime
            stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            out_dir = Path(__file__).parent.parent / "postings"
            out_dir.mkdir(exist_ok=True)
            out_path = out_dir / f"jobs_{stamp}.txt"
            out_path.write_text(txt, encoding="utf-8")

            self.after(0, lambda: self._load_posting_text(txt,
                                                          str(out_path), records))

        threading.Thread(target=_run, daemon=True).start()

    def _on_load_file(self):
        path = filedialog.askopenfilename(
            title="Load job postings file",
            filetypes=[("Job postings", "*.txt"), ("All files", "*.*")],
        )
        if not path:
            return
        with open(path, encoding="utf-8", errors="replace") as fh:
            txt = fh.read()
        self._load_posting_text(txt, path)

    def _load_posting_text(self, txt: str, path: str, records=None):
        from .jd_parser import parse_posting_file
        self._job_text = txt
        self._jobs = parse_posting_file(txt)
        if not self._jobs and records:
            # Build from fetcher records directly if parser found nothing
            self._jobs = [
                {"num": i, "company": r.get("company", ""),
                 "role": r.get("role", ""), "body": r.get("description", "")}
                for i, r in enumerate(records, 1) if r.get("description")
            ]
        choices = ["— All jobs (combined) —"] + [
            f"JOB {j['num']} — {j['company']}: {j['role'][:60]}"
            for j in self._jobs
        ]
        self._job_combo["values"] = choices
        self._job_combo.current(0)
        self._status.config(
            text=f"Loaded {len(self._jobs)} job(s) from {os.path.basename(path)}"
        )
        self._append_output(
            f"\nLoaded {len(self._jobs)} job(s) from {path}\n"
        )
        self._set_busy(False)

    def _on_paste_job(self):
        dlg = tk.Toplevel(self)
        dlg.title("Paste Job Description")
        dlg.geometry("580x420")
        dlg.transient(self)
        dlg.grab_set()

        ttk.Label(dlg, text="Company / Role (optional):").pack(anchor="w", padx=8, pady=(8, 2))
        title_ent = ttk.Entry(dlg, width=50)
        title_ent.pack(fill="x", padx=8, pady=(0, 6))

        ttk.Label(dlg, text="Paste Job Description:").pack(anchor="w", padx=8, pady=(0, 2))
        txt = tk.Text(dlg, wrap="word", font=("Courier", 9))
        txt.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        def _use():
            body = txt.get("1.0", "end").strip()
            if not body:
                messagebox.showwarning("Empty", "Please paste job description text.")
                return
            label = title_ent.get().strip() or "Pasted Job Description"
            self._job_text = body
            self._jobs = [{"num": 1, "company": label, "role": label, "body": body}]
            self._job_combo["values"] = [f"JOB 1 — {label}"]
            self._job_combo.current(0)
            self._status.config(text="Loaded pasted job description")
            self._append_output(f"\nLoaded pasted job description: {label} ({len(body)} chars)\n")
            dlg.destroy()

        ttk.Button(dlg, text="Use This Job", command=_use).pack(pady=(0, 8))

    def _on_add_folder(self):
        folder = filedialog.askdirectory(title="Select Folder of Resumes")
        if not folder:
            return
        exts = {".pdf", ".docx", ".txt"}
        added = 0
        existing = set(self._res_list.get(0, "end"))
        for root, _, files in os.walk(folder):
            for f in sorted(files):
                if any(f.lower().endswith(ext) for ext in exts):
                    full = os.path.normpath(os.path.join(root, f))
                    if full not in existing:
                        self._res_list.insert("end", full)
                        existing.add(full)
                        added += 1
        self._append_output(f"\nLoaded {added} resume(s) from folder: {folder}\n")
        self._status.config(text=f"Added {added} resume(s) from folder")

    def _on_select_master(self):
        path = filedialog.askopenfilename(
            title="Select Master Resume Bullets File",
            filetypes=[("Markdown", "*.md"), ("Text", "*.txt"), ("All files", "*.*")],
        )
        if not path:
            return
        self._master_path = os.path.normpath(path)
        self._master_lbl.config(text=f"Master bullets: {os.path.basename(path)}", foreground="navy")
        self._append_output(f"\nMaster resume bullets file selected: {path}\n")
        self._status.config(text=f"Loaded master: {os.path.basename(path)}")

    def _on_clear_resumes(self):
        self._res_list.delete(0, "end")
        self._status.config(text="Cleared resume list")

    def _on_add_resumes(self):
        paths = filedialog.askopenfilenames(
            title="Add resume files",
            filetypes=[
                ("Supported", "*.pdf *.docx *.txt"),
                ("PDF", "*.pdf"),
                ("Word", "*.docx"),
                ("Text", "*.txt"),
                ("All files", "*.*"),
            ],
        )
        existing = list(self._res_list.get(0, "end"))
        for p in paths:
            if p not in existing:
                self._res_list.insert("end", p)

    def _on_remove_resume(self):
        for idx in reversed(self._res_list.curselection()):
            self._res_list.delete(idx)

    def _on_scan(self):
        resumes = list(self._res_list.get(0, "end"))
        if not resumes:
            messagebox.showwarning("No resumes", "Add at least one resume file.")
            return
        job_body = self._selected_job_body()
        self._set_busy(True)
        self._append_output("\n" + "=" * 60 + "\n")

        def _run():
            from .parse import load, format_parse_issues
            from .scoring import score
            from .cli import render as cli_render
            from .fixes import recommend, render_fixes
            from .scoring import jd_body

            for path in resumes:
                self.after(0, lambda p=path: self._append_output(
                    f"Scanning: {os.path.basename(p)}\n"))
                try:
                    r = load(path)
                    rep = score(r, job_body)
                    from .report import generate_grading_report, export_grading_report
                    out = generate_grading_report(r, rep, job_body, os.path.basename(path))
                    saved_path = export_grading_report(out, Path(path).stem)
                    out += f"\n\n[Full Grading & Bullet Swap Report auto-saved to: {saved_path}]"
                except Exception as exc:
                    out = f"ERROR: {exc}"
                self.after(0, lambda o=out: self._append_output(o + "\n\n"))

            self.after(0, lambda: self._set_busy(False))

        threading.Thread(target=_run, daemon=True).start()

    def _on_merge(self):
        resumes = list(self._res_list.get(0, "end"))
        if len(resumes) < 2:
            messagebox.showwarning("Need more files",
                                   "Add at least 2 resume files to merge.")
            return
        job_body = self._selected_job_body()
        self._set_busy(True)

        def _run():
            from .merge import merge
            from .scoring import jd_body
            try:
                result = merge(resumes, jd_body(job_body))
            except Exception as exc:
                result = f"ERROR: {exc}"
            self.after(0, lambda: self._append_output(
                "\n" + "=" * 60 + "\nMERGED MASTER\n" + "=" * 60 + "\n"
                + result + "\n"))
            self.after(0, lambda: self._set_busy(False))

        threading.Thread(target=_run, daemon=True).start()

    def _on_bestfit(self):
        if not self._master_path:
            messagebox.showwarning("No Master File", "Please select a Master Resume Bullets file first in Step 2.")
            return
        job_body = self._selected_job_body()
        if not job_body.strip():
            messagebox.showwarning("No Job Posting", "Please select or paste a job posting in Step 1 first.")
            return
        self._set_busy(True)
        self._append_output("\n" + "=" * 60 + "\nGENERATING BEST-FIT RESUME FROM MASTER BULLETS\n" + "=" * 60 + "\n")

        def _run():
            from .bestfit import BestFit, parse_master
            from .parse import Resume, section
            from .scoring import score
            from .factgate import check as fact_check, render as fact_render
            from .cli import render as cli_render
            try:
                master = parse_master(self._master_path)
                bf = BestFit(master, job_body, "Candidate | Targeted Resume", min_per_role=1)
                ids, final = bf.run()
                assembled = bf.assemble(ids)
                self.after(0, lambda: self._append_output(
                    f"Selected {len(ids)} bullets (Predicted Fit Score: {final:.1f}/100):\n" + ", ".join(ids) + "\n\n"
                    + "--- ASSEMBLED RESUME TEXT ---\n" + assembled + "\n\n"
                ))
                # Fact gate verification
                fg_findings = fact_check(assembled, self._master_path)
                fg_lines = fact_render(fg_findings)
                self.after(0, lambda: self._append_output(
                    "--- FACT GATE VERIFICATION (G11) ---\n"
                    + ("PASSED: All numbers, tools, and titles match master list.\n\n" if not fg_lines else "\n".join(fg_lines) + "\n\n")
                ))
                # ATS Score report
                rep = score(Resume("assembled", assembled, section(assembled)), job_body)
                out = cli_render(rep, True)
                self.after(0, lambda: self._append_output("--- ATS SCORING REPORT ---\n" + out + "\n\n"))
            except Exception as exc:
                self.after(0, lambda e=exc: self._append_output(f"ERROR: {e}\n\n"))
            self.after(0, lambda: self._set_busy(False))

        threading.Thread(target=_run, daemon=True).start()

    def _on_factgate(self):
        if not self._master_path:
            messagebox.showwarning("No Master File", "Please select a Master Resume Bullets file first in Step 2.")
            return
        selected = [self._res_list.get(i) for i in self._res_list.curselection()]
        if not selected:
            selected = list(self._res_list.get(0, "end"))
        if not selected:
            messagebox.showwarning("No Resumes", "Add at least one resume file to check against the master list.")
            return
        self._set_busy(True)
        self._append_output("\n" + "=" * 60 + "\nFACT GATE AUDIT (Truthfulness against Master Bullets)\n" + "=" * 60 + "\n")

        def _run():
            from .parse import load
            from .factgate import check as fact_check, render as fact_render
            for p in selected:
                try:
                    r = load(p)
                    self.after(0, lambda name=os.path.basename(p): self._append_output(f"Auditing: {name}\n"))
                    findings = fact_check(r.raw, self._master_path)
                    lines = fact_render(findings)
                    if not lines:
                        msg = "  [PASS] All figures, tools, attributions, and titles verify against master.\n"
                    else:
                        msg = "\n".join("  " + l for l in lines) + "\n"
                    self.after(0, lambda m=msg: self._append_output(m + "\n"))
                except Exception as exc:
                    self.after(0, lambda e=exc: self._append_output(f"  ERROR: {e}\n\n"))
            self.after(0, lambda: self._set_busy(False))

        threading.Thread(target=_run, daemon=True).start()

    def _on_save(self):
        txt = self._out.get("1.0", "end")
        if not txt.strip():
            return
        path = filedialog.asksaveasfilename(
            defaultextension=".txt",
            filetypes=[("Text", "*.txt"), ("All files", "*.*")],
        )
        if path:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(txt)
            self._status.config(text=f"Saved: {os.path.basename(path)}")

    # -------------------------------------------------------------- Helpers --

    def _selected_job_body(self) -> str:
        idx = self._job_combo.current()
        if idx <= 0 or not self._jobs:
            return self._job_text
        return self._jobs[idx - 1]["body"]

    def _append_output(self, text: str):
        self._out.config(state="normal")
        self._out.insert("end", text)
        self._out.see("end")
        self._out.config(state="disabled")

    def _set_busy(self, busy: bool):
        self._busy = busy
        state = "disabled" if busy else "normal"
        self._scan_btn.config(state=state)
        self._bestfit_btn.config(state=state)
        self._factgate_btn.config(state=state)
        self._merge_btn.config(state=state)
        self._fetch_btn.config(state=state)
        self._status.config(text="Working..." if busy else "Done")


def main():
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
