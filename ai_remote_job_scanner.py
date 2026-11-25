#!/usr/bin/env python3
"""
AI Remote Job Scanner
Scans public Greenhouse, Lever, and Workable job-board feeds for remote AI-related
roles meeting either compensation floor:
  - >= $45/hour, OR
  - >= $100,000/year.

Input: companies.csv with columns: company,ats,slug
Output: ai_remote_jobs.csv
State: seen_jobs.json (used by --new-only)

This uses public job-board GET endpoints. It does not log in, submit applications,
bypass access controls, or scrape private applicant data.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import logging
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

USER_AGENT = "AI-Remote-Job-Scanner/1.0 (public career-site feed reader)"
TIMEOUT = 25
MAX_WORKERS = 4
REQUEST_PAUSE = 0.25

AI_TERMS = re.compile(
    r"\bAI\b|artificial intelligence|machine learning|deep learning|"
    r"generative[\s-]+AI|GenAI|LLM|large language model|"
    r"foundation model|agentic AI|AI agent|computer vision|"
    r"natural language processing|NLP|MLOps|RAG\b",
    re.IGNORECASE,
)

REMOTE_PHRASES = re.compile(
    r"\b(remote|fully remote|100%\s*remote|work from home|"
    r"work remotely|remote-first|distributed team|"
    r"remote within|remote in the United States|remote - US)\b",
    re.IGNORECASE,
)
HYBRID_OR_ONSITE = re.compile(r"\b(hybrid|on[- ]site|onsite|in[- ]office)\b", re.I)

NUMBER = r"\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?"
RANGE_RE = re.compile(
    rf"(?P<currency>US\$|USD\s*|\$)\s*(?P<low>{NUMBER})\s*(?P<low_k>[kK])?"
    rf"\s*(?:-|–|—|to)\s*(?:(?:US\$|USD\s*|\$)\s*)?"
    rf"(?P<high>{NUMBER})\s*(?P<high_k>[kK])?"
    rf"\s*(?P<unit>per\s+hour|an?\s+hour|hourly|/hr|hr\b|per\s+year|"
    rf"annually|annual|yearly|/yr|/year|per\s+annum)?",
    re.IGNORECASE,
)
SINGLE_RE = re.compile(
    rf"(?P<currency>US\$|USD\s*|\$)\s*(?P<value>{NUMBER})\s*(?P<k>[kK])?"
    rf"\s*(?P<plus>\+)?\s*(?P<unit>per\s+hour|an?\s+hour|hourly|/hr|hr\b|"
    rf"per\s+year|annually|annual|yearly|/yr|/year|per\s+annum)",
    re.IGNORECASE,
)

def clean_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    text = html.unescape(str(value))
    text = re.sub(r"<script\b[^>]*>.*?</script>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<style\b[^>]*>.*?</style>", " ", text, flags=re.I | re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()

def first_value(obj: dict, *keys: str) -> Any:
    for key in keys:
        value = obj.get(key)
        if value not in (None, "", [], {}):
            return value
    return ""

def location_text(value: Any) -> str:
    if isinstance(value, dict):
        return ", ".join(str(v) for v in value.values() if v not in (None, "", [], {}))
    if isinstance(value, list):
        return "; ".join(location_text(v) for v in value)
    return str(value or "")

def extract_structured_salary(obj: Any) -> list[tuple[float, str, str]]:
    """Return (minimum, unit, evidence) candidates from common structured salary fields."""
    found: list[tuple[float, str, str]] = []
    if isinstance(obj, dict):
        key_text = " ".join(str(k).lower() for k in obj.keys())
        if any(term in key_text for term in ("salary", "compensation", "pay")):
            low = first_value(obj, "min", "minimum", "minSalary", "salaryMin", "low")
            high = first_value(obj, "max", "maximum", "maxSalary", "salaryMax", "high")
            amount = low if low not in ("", None) else high
            interval = str(first_value(obj, "interval", "period", "unit", "frequency")).lower()
            currency = str(first_value(obj, "currency", "currencyCode") or "USD")
            if amount not in ("", None):
                try:
                    n = float(str(amount).replace(",", "").replace("$", ""))
                    unit = "hourly" if any(x in interval for x in ("hour", "hr")) else (
                        "annual" if any(x in interval for x in ("year", "annual")) else "unknown"
                    )
                    if n > 0:
                        found.append((n, unit, f"structured salary field ({currency}, {interval or 'unit unspecified'})"))
                except ValueError:
                    pass
        for value in obj.values():
            found.extend(extract_structured_salary(value))
    elif isinstance(obj, list):
        for value in obj:
            found.extend(extract_structured_salary(value))
    return found

def parse_salary(text: str, raw_job: dict) -> tuple[bool, str, str]:
    """Return qualifies, normalized compensation, evidence."""
    structured = extract_structured_salary(raw_job)
    for minimum, unit, evidence in structured:
        if unit == "hourly" and minimum >= 45:
            return True, f"${minimum:,.2f}/hour minimum", evidence
        if unit == "annual" and minimum >= 100000:
            return True, f"${minimum:,.0f}/year minimum", evidence

    candidates: list[tuple[float, str, str]] = []
    for match in RANGE_RE.finditer(text):
        low = float(match.group("low").replace(",", ""))
        if match.group("low_k"):
            low *= 1000
        unit_text = (match.group("unit") or "").lower()
        context = text[max(0, match.start() - 20): min(len(text), match.end() + 30)].lower()
        unit_text = unit_text or context
        if any(x in unit_text for x in ("hour", "/hr", " hr")):
            unit = "hourly"
        elif any(x in unit_text for x in ("year", "annual", "annum", "/yr")):
            unit = "annual"
        elif low >= 10000:
            unit = "annual"  # Bare five/six-figure US salary ranges are treated as annual.
        else:
            unit = "unknown"
        candidates.append((low, unit, clean_text(match.group(0))))

    for match in SINGLE_RE.finditer(text):
        value = float(match.group("value").replace(",", ""))
        if match.group("k"):
            value *= 1000
        unit_text = (match.group("unit") or "").lower()
        unit = "hourly" if any(x in unit_text for x in ("hour", "/hr", " hr")) else "annual"
        candidates.append((value, unit, clean_text(match.group(0))))

    for minimum, unit, evidence in candidates:
        if unit == "hourly" and minimum >= 45:
            return True, f"${minimum:,.2f}/hour minimum", evidence
        if unit == "annual" and minimum >= 100000:
            return True, f"${minimum:,.0f}/year minimum", evidence

    if candidates:
        best = candidates[0]
        return False, f"Below threshold or ambiguous ({best[0]:,.0f} {best[1]})", best[2]
    return False, "Not disclosed / not parsed", "No qualifying salary range found"

def is_remote(job: dict, location: str, description: str) -> tuple[bool, str]:
    workplace = str(first_value(job, "workplaceType", "workplace_type", "remoteStatus", "workplace")).lower()
    location_low = location.lower()
    title = str(first_value(job, "title", "text", "name")).lower()

    if any(x in workplace for x in ("hybrid", "onsite", "on-site", "office")):
        return False, "Explicitly hybrid/on-site"
    if workplace == "remote" or "remote" in workplace:
        return True, "ATS workplace field"
    if "remote" in location_low or "remote" in title:
        return True, "Title/location"
    desc = clean_text(description)
    if REMOTE_PHRASES.search(desc):
        if HYBRID_OR_ONSITE.search(desc[:1200]) and not re.search(r"\bfully remote\b|\b100%\s*remote\b", desc[:1200], re.I):
            return False, "Description also indicates hybrid/on-site; manual review required"
        return True, "Explicit remote wording in description"
    return False, "No explicit remote indicator"

def normalize_greenhouse(company: str, slug: str, job: dict) -> dict:
    desc = clean_text(first_value(job, "content", "description"))
    loc = location_text((job.get("location") or {}).get("name") if isinstance(job.get("location"), dict) else job.get("location"))
    return {
        "company": company, "ats": "greenhouse", "title": first_value(job, "title"),
        "location": loc, "description": desc,
        "url": first_value(job, "absolute_url") or f"https://boards.greenhouse.io/{slug}/jobs/{job.get('id','')}",
        "raw": job,
    }

def normalize_lever(company: str, slug: str, job: dict) -> dict:
    cats = job.get("categories") or {}
    loc = first_value(cats, "location", "allLocations") or location_text(job.get("locations"))
    desc = " ".join([
        clean_text(first_value(job, "descriptionPlain", "description")),
        clean_text(job.get("additional")),
        " ".join(clean_text(x.get("text", "")) + " " + clean_text(x.get("content", "")) for x in (job.get("lists") or []) if isinstance(x, dict)),
    ])
    return {
        "company": company, "ats": "lever", "title": first_value(job, "text", "title"),
        "location": location_text(loc), "description": desc,
        "url": first_value(job, "hostedUrl", "applyUrl"),
        "raw": job,
    }

def normalize_workable(company: str, slug: str, job: dict) -> dict:
    desc = clean_text(first_value(job, "description", "descriptionHtml", "full_description", "details"))
    loc = location_text(first_value(job, "location", "locations", "locationName"))
    url = first_value(job, "url", "application_url", "apply_url", "shortlink")
    if not url and job.get("shortcode"):
        url = f"https://apply.workable.com/{slug}/j/{job['shortcode']}/"
    return {
        "company": company, "ats": "workable", "title": first_value(job, "title", "name"),
        "location": loc, "description": desc, "url": url, "raw": job,
    }

def fetch_json(url: str) -> Any:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    last_error = None
    for attempt in range(3):
        try:
            response = requests.get(url, headers=headers, timeout=TIMEOUT)
            if response.status_code in (403, 404):
                response.raise_for_status()
            response.raise_for_status()
            time.sleep(REQUEST_PAUSE)
            return response.json()
        except requests.RequestException as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"GET failed: {url}: {last_error}")

def fetch_company(company: str, ats: str, slug: str) -> list[dict]:
    slug_q = quote(slug.strip(), safe="")
    ats = ats.strip().lower()
    if ats == "greenhouse":
        payload = fetch_json(f"https://boards-api.greenhouse.io/v1/boards/{slug_q}/jobs?content=true")
        jobs = payload.get("jobs", []) if isinstance(payload, dict) else []
        return [normalize_greenhouse(company, slug, j) for j in jobs]
    if ats == "lever":
        payload = fetch_json(f"https://api.lever.co/v0/postings/{slug_q}?mode=json")
        jobs = payload if isinstance(payload, list) else payload.get("jobs", [])
        return [normalize_lever(company, slug, j) for j in jobs]
    if ats == "workable":
        payload = fetch_json(f"https://apply.workable.com/api/v1/widget/accounts/{slug_q}?details=true")
        if isinstance(payload, list):
            jobs = payload
        elif isinstance(payload, dict):
            jobs = payload.get("jobs") or payload.get("results") or payload.get("offers") or []
        else:
            jobs = []
        return [normalize_workable(company, slug, j) for j in jobs if isinstance(j, dict)]
    raise ValueError(f"Unsupported ATS '{ats}' for {company}. Use greenhouse, lever, or workable.")

def load_companies(path: Path) -> list[tuple[str, str, str]]:
    if not path.exists():
        raise FileNotFoundError(f"Company file not found: {path}")
    rows = []
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        required = {"company", "ats", "slug"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            raise ValueError("companies.csv must have columns: company,ats,slug")
        for row in reader:
            if str(row.get("enabled", "true")).strip().lower() in ("false", "0", "no", "n"):
                continue
            company = (row.get("company") or "").strip()
            ats = (row.get("ats") or "").strip().lower()
            slug = (row.get("slug") or "").strip()
            if company and ats and slug:
                rows.append((company, ats, slug))
    return rows

def job_key(job: dict) -> str:
    basis = "|".join([
        str(job.get("company", "")).lower(),
        str(job.get("title", "")).lower(),
        str(job.get("location", "")).lower(),
        str(job.get("url", "")).lower(),
    ])
    import hashlib
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()

def main() -> int:
    parser = argparse.ArgumentParser(description="Find remote AI jobs meeting $45/hr or $100K/year.")
    parser.add_argument("--companies", default="companies.csv", help="CSV with company,ats,slug columns")
    parser.add_argument("--out", default="ai_remote_jobs.csv", help="Output CSV path")
    parser.add_argument("--new-only", action="store_true", help="Write only jobs not seen in previous runs")
    parser.add_argument("--state", default="seen_jobs.json", help="Deduplication state file")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    companies = load_companies(Path(args.companies))
    if not companies:
        logging.error("No enabled companies found in %s", args.companies)
        return 2

    all_jobs: list[dict] = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
        futures = {
            pool.submit(fetch_company, company, ats, slug): (company, ats, slug)
            for company, ats, slug in companies
        }
        for future in as_completed(futures):
            company, ats, slug = futures[future]
            try:
                results = future.result()
                logging.info("%s (%s): %d postings", company, ats, len(results))
                all_jobs.extend(results)
            except Exception as exc:
                logging.warning("%s (%s) failed: %s", company, ats, exc)

    matches = []
    for job in all_jobs:
        title = clean_text(job.get("title"))
        description = clean_text(job.get("description"))
        combined = f"{title}\n{description}"
        if not AI_TERMS.search(combined):
            continue

        remote, remote_evidence = is_remote(job.get("raw", {}), job.get("location", ""), description)
        if not remote:
            continue

        qualifies, salary, salary_evidence = parse_salary(combined, job.get("raw", {}))
        if not qualifies:
            continue

        matches.append({
            "company": job["company"],
            "title": title,
            "location": job["location"],
            "remote_evidence": remote_evidence,
            "compensation": salary,
            "salary_evidence": salary_evidence,
            "ats": job["ats"],
            "apply_url": job["url"],
            "last_checked_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })

    # Deduplicate within the current run.
    unique = {}
    for row in matches:
        key = job_key(row)
        unique[key] = row
    matches = list(unique.values())

    state_path = Path(args.state)
    seen = set()
    if state_path.exists():
        try:
            seen = set(json.loads(state_path.read_text(encoding="utf-8")))
        except Exception:
            logging.warning("Could not read state file; treating this as a first run.")

    new_keys = {job_key(row) for row in matches}
    output_rows = [row for row in matches if not args.new_only or job_key(row) not in seen]

    output_path = Path(args.out)
    fieldnames = [
        "company", "title", "location", "remote_evidence", "compensation",
        "salary_evidence", "ats", "apply_url", "last_checked_utc",
    ]
    with output_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(sorted(output_rows, key=lambda r: (r["company"].lower(), r["title"].lower())))

    state_path.write_text(json.dumps(sorted(seen | new_keys), indent=2), encoding="utf-8")
    logging.info("Scanned %d companies; %d postings; %d qualifying matches; wrote %d rows to %s",
                 len(companies), len(all_jobs), len(matches), len(output_rows), output_path)
    if not matches:
        logging.info("No postings met all three filters: AI-related, explicitly remote, and salary threshold.")
    return 0

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        raise SystemExit(130)
