#!/usr/bin/env python3
"""
ATS-wide Remote AI Job Crawler
==============================

Discovers employers automatically from a public, live-validated ATS board
directory, then retrieves postings from public ATS endpoints.

No employer list, company names, board slugs, search-engine scraping, or API
keys are required.

Default filters:
  * AI-related jobs (title, department, team, or description)
  * Explicitly remote (not hybrid/on-site)
  * US-oriented postings where location information is available
  * Base pay >= USD 45/hour OR >= USD 100,000/year

Supported directory platforms:
  Greenhouse, Lever, Ashby, Workable, Workday, Recruitee, Personio, Rippling

Outputs:
  jobs.db                  Persistent SQLite history and deduplication
  ai_remote_jobs.csv       All currently qualifying jobs
  new_ai_remote_jobs.csv   Newly discovered qualifying jobs
  scan_report.json         Scan statistics, errors, platform coverage
  ats_boards_cache.json    Cached board directory

Install:
  py -m pip install requests

Run:
  py ats_ai_remote_crawler.py

Useful options:
  py ats_ai_remote_crawler.py --refresh-directory
  py ats_ai_remote_crawler.py --max-boards 500
  py ats_ai_remote_crawler.py --platform greenhouse,ashby,workday
  py ats_ai_remote_crawler.py --workers 8
  py ats_ai_remote_crawler.py --no-us-location-filter
  py ats_ai_remote_crawler.py --export-only

Be considerate:
  Public job-board endpoints are queried at a controlled rate. The crawler
  does not submit applications, authenticate, bypass access controls, or
  collect applicant information.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import logging
import re
import sqlite3
import sys
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import requests

APP_VERSION = "2.0.0"
DIRECTORY_JSON = (
    "https://kalebconfer-sys.github.io/job-board-directory/"
    "job-board-directory.json"
)
DIRECTORY_CACHE = Path("ats_boards_cache.json")
DB_PATH = Path("jobs.db")
ALL_CSV = Path("ai_remote_jobs.csv")
NEW_CSV = Path("new_ai_remote_jobs.csv")
REPORT_JSON = Path("scan_report.json")

DEFAULT_WORKERS = 4
DEFAULT_TIMEOUT = 25
DEFAULT_RETRIES = 3
DIRECTORY_TTL_HOURS = 24

PLATFORMS = {
    "greenhouse", "lever", "ashby", "workable",
    "workday", "recruitee", "personio", "rippling",
}

AI_RE = re.compile(
    r"\bAI\b|artificial[- ]intelligence|machine[- ]learning|\bML\b|deep learning|"
    r"generative[\s-]*AI|GenAI|LLM|large language model|foundation model|"
    r"agentic AI|AI agent|computer vision|natural language processing|"
    r"\bNLP\b|MLOps|\bRAG\b|retrieval[- ]augmented generation|"
    r"neural network|intelligent automation|AI platform|AI security",
    re.I,
)
REMOTE_RE = re.compile(
    r"\b(remote|fully remote|100\s*%\s*remote|work from home|"
    r"work remotely|remote[- ]first|distributed team|"
    r"remote within|remote anywhere|remote \(us\)|"
    r"united states[-, ]+remote|remote[-, ]+united states|"
    r"us[- ]remote|usa[- ]remote)\b",
    re.I,
)
HYBRID_RE = re.compile(r"\b(hybrid|on[- ]site|onsite|in[- ]office)\b", re.I)
US_RE = re.compile(
    r"\b(united states|u\.s\.a?\.?|usa|us only|remote\s*\(?\s*us\s*\)?|us remote|"
    r"all us states|anywhere in the us)\b",
    re.I,
)

# Money parsing is deliberately USD-only. A salary is a match only when its
# lower bound meets the threshold. Upper bounds alone do not qualify.
CURRENCY_TOKEN = r"(?:US\s*\$|USD\s*|\$)"
NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
RANGE_RE = re.compile(
    rf"(?P<cur>{CURRENCY_TOKEN})\s*(?P<lo>{NUM})\s*(?P<lok>[kK])?"
    rf"\s*(?:-|–|—|to)\s*(?:(?:{CURRENCY_TOKEN})\s*)?"
    rf"(?P<hi>{NUM})\s*(?P<hik>[kK])?"
    rf"\s*(?P<unit>per\s+hour|an?\s+hour|hourly|/hr|hr\b|"
    rf"per\s+year|annually|annual|yearly|/yr|/year|per\s+annum)?",
    re.I,
)
SINGLE_RE = re.compile(
    rf"(?P<cur>{CURRENCY_TOKEN})\s*(?P<val>{NUM})\s*(?P<k>[kK])?"
    rf"\s*(?P<plus>\+)?\s*(?P<unit>per\s+hour|an?\s+hour|hourly|/hour|/hr|hr\b|"
    rf"per\s+year|annually|annual|yearly|/year|/yr|per\s+annum)",
    re.I,
)
SALARY_CONTEXT_RE = re.compile(
    r"(base salary|base pay|salary range|pay range|compensation range|"
    r"annual salary|hourly rate|hourly pay|salary is|pay is)",
    re.I,
)

import threading

_THREAD_LOCAL = threading.local()


def get_session() -> requests.Session:
    session = getattr(_THREAD_LOCAL, "session", None)
    if session is None:
        session = requests.Session()
        session.headers.update({
            "User-Agent": f"ATS-AI-Job-Crawler/{APP_VERSION} (public job-board feed reader)",
            "Accept": "application/json, application/xml, text/xml, */*",
        })
        _THREAD_LOCAL.session = session
    return session


@dataclass
class Job:
    platform: str
    company: str
    job_id: str
    title: str
    location: str
    department: str
    employment_type: str
    workplace_type: str
    remote_evidence: str
    country_evidence: str
    salary: str
    salary_basis: str
    salary_evidence: str
    ai_evidence: str
    description: str
    apply_url: str
    job_url: str
    posted_at: str
    first_seen: str = ""
    last_seen: str = ""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        return " ".join(text(x) for x in value.values()) if isinstance(value, dict) else " ".join(text(x) for x in value)
    value = html.unescape(str(value))
    value = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", value)
    value = re.sub(r"(?s)<[^>]+>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def first(obj: dict, *keys: str, default: Any = "") -> Any:
    for key in keys:
        value = obj.get(key)
        if value not in (None, "", [], {}):
            return value
    return default


def join_location(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "; ".join(filter(None, (join_location(v) for v in value)))
    if isinstance(value, dict):
        # Avoid dumping arbitrary metadata; use known location members first.
        preferred = [
            "name", "location", "city", "region", "state", "country",
            "countryCode", "addressLocality", "addressRegion", "addressCountry",
            "fullLocation", "descriptor",
        ]
        parts = []
        for k in preferred:
            if value.get(k):
                v = value[k]
                if isinstance(v, dict):
                    v = join_location(v)
                if str(v) not in parts:
                    parts.append(str(v))
        if not parts:
            parts = [str(v) for v in value.values() if isinstance(v, (str, int)) and v]
        return ", ".join(parts)
    return str(value or "")


def safe_json(response: requests.Response) -> Any:
    try:
        return response.json()
    except Exception:
        return json.loads(response.text)


def request(url: str, *, method: str = "GET", json_body: dict | None = None,
            timeout: int = DEFAULT_TIMEOUT) -> requests.Response:
    last = None
    for attempt in range(DEFAULT_RETRIES):
        try:
            session = get_session()
            if method == "POST":
                response = session.post(url, json=json_body, timeout=timeout)
            else:
                response = session.get(url, timeout=timeout)
            if response.status_code in (403, 404, 410):
                response.raise_for_status()
            if response.status_code == 429 or response.status_code >= 500:
                response.raise_for_status()
            response.raise_for_status()
            return response
        except requests.RequestException as exc:
            last = exc
            status = getattr(getattr(exc, "response", None), "status_code", None)
            if status in (403, 404, 410):
                break
            if attempt + 1 < DEFAULT_RETRIES:
                retry_after = None
                try:
                    retry_after = float(exc.response.headers.get("Retry-After"))
                except Exception:
                    pass
                time.sleep(retry_after if retry_after else (1.5 * (attempt + 1)))
    raise RuntimeError(f"{method} {url}: {last}")


def load_directory(refresh: bool = False) -> list[dict]:
    use_cache = False
    if DIRECTORY_CACHE.exists() and not refresh:
        age_hours = (time.time() - DIRECTORY_CACHE.stat().st_mtime) / 3600
        use_cache = age_hours < DIRECTORY_TTL_HOURS
    if use_cache:
        data = json.loads(DIRECTORY_CACHE.read_text(encoding="utf-8"))
    else:
        logging.info("Downloading current ATS board directory.")
        response = request(DIRECTORY_JSON, timeout=60)
        data = safe_json(response)
        if not isinstance(data, list):
            raise RuntimeError("ATS directory did not return a JSON array.")
        DIRECTORY_CACHE.write_text(json.dumps(data), encoding="utf-8")
    # Validate rows and retain only known platforms with API endpoints.
    rows = []
    seen = set()
    for row in data:
        if not isinstance(row, dict):
            continue
        platform = str(row.get("platform", "")).lower()
        api_url = str(row.get("api_url", ""))
        board_url = str(row.get("board_url", ""))
        company = str(row.get("company", ""))
        token = str(row.get("token", ""))
        if platform not in PLATFORMS or not (api_url or board_url):
            continue
        key = (platform, api_url or board_url)
        if key in seen:
            continue
        seen.add(key)
        rows.append({
            "platform": platform,
            "api_url": api_url,
            "board_url": board_url,
            "company": company or token or urlparse(board_url).netloc,
            "token": token,
        })
    if not rows:
        raise RuntimeError("No usable ATS boards found in directory.")
    return rows


def normalize_job(board: dict, raw: dict, *, title="", location="", description="",
                  department="", employment_type="", workplace_type="",
                  apply_url="", job_url="", posted_at="", job_id="") -> dict:
    return {
        "platform": board["platform"],
        "company": board["company"],
        "job_id": str(job_id or first(raw, "id", "jobId", "postingId", "requisitionId")),
        "title": text(title or first(raw, "title", "name")),
        "location": join_location(location or first(raw, "location", "locations", "jobLocation")),
        "department": text(department or first(raw, "department", "team", "category")),
        "employment_type": text(employment_type or first(raw, "employmentType", "type")),
        "workplace_type": text(workplace_type or first(raw, "workplaceType", "workplace_type", "workplace_type_name")),
        "description": text(description or first(raw, "description", "content", "jobDescription")),
        "apply_url": str(apply_url or first(raw, "applyUrl", "applicationUrl", "apply_url")),
        "job_url": str(job_url or first(raw, "hostedUrl", "url", "absolute_url", "jobUrl")),
        "posted_at": str(posted_at or first(raw, "publishedAt", "createdAt", "updatedAt", "published", "created_at")),
        "raw": raw,
    }


def fetch_greenhouse(board: dict) -> list[dict]:
    token = board["token"]
    url = board["api_url"] or f"https://boards-api.greenhouse.io/v1/boards/{quote(token)}/jobs?content=true"
    data = safe_json(request(url))
    jobs = data.get("jobs", []) if isinstance(data, dict) else []
    out = []
    for raw in jobs:
        offices = raw.get("offices") or []
        location = [x.get("name", "") for x in offices if isinstance(x, dict)]
        if not location:
            location = first(raw, "location", default={})
        departments = raw.get("departments") or []
        department = ", ".join(x.get("name", "") for x in departments if isinstance(x, dict))
        out.append(normalize_job(
            board, raw, title=raw.get("title"), location=location,
            description=raw.get("content"), department=department,
            apply_url=raw.get("absolute_url"), job_url=raw.get("absolute_url"),
            posted_at=raw.get("updated_at"), job_id=raw.get("id"),
        ))
    return out


def fetch_lever(board: dict) -> list[dict]:
    token = board["token"]
    url = board["api_url"] or f"https://api.lever.co/v0/postings/{quote(token)}?mode=json"
    data = safe_json(request(url))
    out = []
    for raw in data if isinstance(data, list) else []:
        categories = raw.get("categories") or {}
        location = categories.get("location") or categories.get("allLocations") or ""
        department = categories.get("department") or categories.get("team") or ""
        workplace = raw.get("workplaceType") or raw.get("workplace_type") or ""
        description = " ".join(filter(None, [
            text(raw.get("description")), text(raw.get("additional")),
            text(raw.get("lists")),
        ]))
        hosted = raw.get("hostedUrl") or ""
        apply = raw.get("applyUrl") or hosted
        out.append(normalize_job(
            board, raw, title=raw.get("text"), location=location,
            description=description, department=department,
            employment_type=categories.get("commitment") or "",
            workplace_type=workplace, apply_url=apply, job_url=hosted,
            posted_at=raw.get("createdAt"), job_id=raw.get("id"),
        ))
    return out


def fetch_ashby(board: dict) -> list[dict]:
    token = board["token"]
    url = board["api_url"] or f"https://api.ashbyhq.com/posting-api/job-board/{quote(token)}?includeCompensation=true"
    data = safe_json(request(url))
    jobs = data.get("jobs", []) if isinstance(data, dict) else []
    out = []
    for raw in jobs:
        location = raw.get("location") or raw.get("locationName") or ""
        workplace = raw.get("workplaceType") or ""
        comp = raw.get("compensation") or {}
        description = " ".join(filter(None, [
            text(raw.get("descriptionHtml")), text(raw.get("description")),
            text(raw.get("team")), text(raw.get("department")),
        ]))
        out.append(normalize_job(
            board, raw, title=raw.get("title"), location=location,
            description=description, department=raw.get("department") or raw.get("team"),
            employment_type=raw.get("employmentType") or "",
            workplace_type=workplace, apply_url=raw.get("applyUrl") or raw.get("jobUrl"),
            job_url=raw.get("jobUrl"), posted_at=raw.get("publishedAt"),
            job_id=raw.get("id") or raw.get("jobId"),
        ))
        out[-1]["raw"]["compensation"] = comp
    return out


def fetch_workable(board: dict) -> list[dict]:
    token = board["token"]
    url = board["api_url"] or f"https://www.workable.com/api/accounts/{quote(token)}/jobs"
    data = safe_json(request(url))
    jobs = data.get("jobs", []) if isinstance(data, dict) else data if isinstance(data, list) else []
    out = []
    for raw in jobs:
        location = raw.get("location") or {}
        location_text = join_location(location)
        workplace = first(location, "workplace_type", "workplaceType") if isinstance(location, dict) else ""
        out.append(normalize_job(
            board, raw, title=raw.get("title"), location=location_text,
            description=raw.get("description") or raw.get("full_description"),
            department=raw.get("department"), employment_type=raw.get("employment_type"),
            workplace_type=workplace, apply_url=raw.get("application_url"),
            job_url=raw.get("url"), posted_at=raw.get("created_at"),
            job_id=raw.get("shortcode") or raw.get("id"),
        ))
    return out
    if "mode=json" not in url:
        url += ("&" if "?" in url else "?") + "mode=json"
    data = safe_json(request(url))
    result = []
    for j in data if isinstance(data, list) else []:
        cats = j.get("categories") or {}
        desc = " ".join([
            text(j.get("descriptionPlain")),
            text(j.get("additionalPlain") or j.get("additional")),
            " ".join(text(x.get("content")) + " " + text(x.get("text")) for x in j.get("lists", []) if isinstance(x, dict)),
        ])
        salary = j.get("salaryDescriptionPlain") or j.get("salaryRange") or ""
        result.append(normalize_job(
            board, j, title=j.get("text"),
            location=first(cats, "allLocations", "location"),
            description=desc, salary_text=salary,
            url=j.get("hostedUrl") or j.get("applyUrl"),
            job_id=j.get("id"), department=first(cats, "department", "team"),
            employment_type=cats.get("commitment"),
            workplace_type=j.get("workplaceType"),
            posted_at=j.get("createdAt"),
        ))
    return result


def fetch_ashby(board: dict) -> list[dict]:
    url = board["api_url"]
    if "includeCompensation=" not in url:
        url += ("&" if "?" in url else "?") + "includeCompensation=true"
    data = safe_json(request(url))
    result = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        comp = j.get("compensation") or {}
        comp_text = " ".join([
            text(comp.get("scrapeableCompensationSalarySummary")),
            text(comp.get("compensationTierSummary")),
            " ".join(text(x.get("summary")) for x in comp.get("summaryComponents", []) if isinstance(x, dict)),
        ])
        result.append(normalize_job(
            board, j, title=j.get("title"),
            location="; ".join(filter(None, [
                join_location(j.get("location")),
                join_location(j.get("secondaryLocations", [])),
            ])),
            description=j.get("descriptionPlain") or j.get("descriptionHtml"),
            salary_text=comp_text, url=j.get("applyUrl") or j.get("jobUrl"),
            job_id=j.get("id"), department=j.get("department") or j.get("team"),
            employment_type=j.get("employmentType"),
            workplace_type=j.get("workplaceType") or ("Remote" if j.get("isRemote") else ""),
            posted_at=j.get("publishedAt"),
        ))
    return result


def fetch_workable(board: dict) -> list[dict]:
    url = board["api_url"]
    if "details=" not in url:
        url += ("&" if "?" in url else "?") + "details=true"
    data = safe_json(request(url))
    jobs = data if isinstance(data, list) else data.get("jobs") or data.get("results") or []
    result = []
    for j in jobs:
        if not isinstance(j, dict):
            continue
        loc = j.get("locations") or j.get("location") or {
            "city": j.get("city"), "state": j.get("state"), "country": j.get("country")
        }
        remote = "Remote" if j.get("telecommuting") is True else ""
        result.append(normalize_job(
            board, j, title=j.get("title"),
            location=join_location(loc),
            description=j.get("description") or j.get("descriptionHtml"),
            url=j.get("application_url") or j.get("url"),
            job_id=j.get("shortcode") or j.get("id"),
            department=j.get("department"),
            employment_type=j.get("employment_type"),
            workplace_type=remote,
            posted_at=j.get("published_on"),
        ))
    return result


def fetch_recruitee(board: dict) -> list[dict]:
    data = safe_json(request(board["api_url"]))
    offers = data.get("offers", []) if isinstance(data, dict) else data
    result = []
    for j in offers:
        salary = j.get("salary") or {}
        salary_text = ""
        lo, hi = salary.get("min"), salary.get("max")
        if lo and hi and float(lo) > 0 and float(hi) > 0:
            salary_text = f"{salary.get('currency', 'USD')} {lo} - {hi} {salary.get('period', '')}"
        remote = "Remote" if j.get("remote") is True else ""
        if j.get("hybrid") is True:
            remote = "Hybrid"
        if j.get("on_site") is True:
            remote = "On-site"
        result.append(normalize_job(
            board, j, title=j.get("title"),
            location=", ".join(filter(None, [j.get("location"), j.get("city"), j.get("country_code")])),
            description=" ".join([text(j.get("description")), text(j.get("requirements"))]),
            salary_text=salary_text, url=j.get("careers_apply_url") or j.get("careers_url"),
            job_id=j.get("id"), department=j.get("department"),
            employment_type=j.get("employment_type_code"),
            workplace_type=remote, posted_at=j.get("published_at"),
        ))
    return result


def fetch_personio(board: dict) -> list[dict]:
    # The directory's API URL may already identify .de or .com. Try the
    # advertised endpoint first, then the alternate public domain.
    urls = [board["api_url"]]
    host = urlparse(board["api_url"]).hostname or ""
    if host.endswith(".jobs.personio.de"):
        urls.append(board["api_url"].replace(".jobs.personio.de", ".jobs.personio.com"))
    elif host.endswith(".jobs.personio.com"):
        urls.append(board["api_url"].replace(".jobs.personio.com", ".jobs.personio.de"))
    response = None
    last = None
    for url in urls:
        try:
            response = request(url)
            break
        except Exception as exc:
            last = exc
    if response is None:
        raise RuntimeError(str(last))
    root = ET.fromstring(response.content)
    result = []
    for p in root.findall(".//position"):
        descriptions = []
        for jd in p.findall(".//jobDescription"):
            descriptions.append(text(jd.findtext("value", default="")))
        loc = "; ".join(filter(None, [
            p.findtext("office", default=""),
            "; ".join(x.text or "" for x in p.findall(".//additionalOffices/office")),
        ]))
        jid = p.findtext("id", default="")
        company = board["company"]
        host = urlparse(response.url).hostname or f"{company}.jobs.personio.de"
        job_url = f"https://{host}/job/{jid}" if jid else response.url
        raw = {"id": jid}
        result.append(normalize_job(
            board, raw, title=p.findtext("name", default=""),
            location=loc, description=" ".join(descriptions),
            url=job_url, job_id=jid,
            department=p.findtext("department", default=""),
            employment_type=p.findtext("employmentType", default=""),
            posted_at=p.findtext("createdAt", default=""),
        ))
    return result


def fetch_workday(board: dict, max_pages: int = 30) -> list[dict]:
    # Workday has a 20-result page cap. Use server-side AI search terms rather
    # than crawling every unrelated posting on large boards.
    api = board["api_url"]
    base = api.rsplit("/jobs", 1)[0] + "/jobs"
    terms = ["AI", "artificial intelligence", "machine learning",
             "generative AI", "LLM", "MLOps", "computer vision"]
    found: dict[str, dict] = {}
    for term in terms:
        offset = 0
        for page in range(max_pages):
            payload = {"limit": 20, "offset": offset, "searchText": term, "appliedFacets": {}}
            data = safe_json(request(base, method="POST", json_body=payload))
            postings = data.get("jobPostings", [])
            if not postings:
                break
            for j in postings:
                ext = j.get("externalPath") or j.get("jobReqId") or j.get("title", "")
                found[str(ext)] = j
            if len(postings) < 20:
                break
            offset += 20
            time.sleep(0.12)

    result = []
    for j in found.values():
        external = j.get("externalPath", "")
        detail_url = base.rsplit("/jobs", 1)[0] + external if external.startswith("/") else ""
        detail = {}
        if detail_url:
            try:
                detail_data = safe_json(request(detail_url))
                detail = detail_data.get("jobPostingInfo", detail_data)
            except Exception:
                detail = {}
        desc = detail.get("jobDescription", "")
        loc = detail.get("location") or j.get("locationsText", "")
        job_id = detail.get("jobReqId") or j.get("jobReqId") or external
        job_url = detail.get("externalUrl") or (board["board_url"].rstrip("/") + external)
        result.append(normalize_job(
            board, {**j, **detail}, title=detail.get("title") or j.get("title"),
            location=loc, description=desc, url=job_url,
            job_id=job_id, department=detail.get("jobFamily"),
            employment_type=detail.get("timeType"),
            posted_at=detail.get("startDate") or j.get("postedOn"),
        ))
        time.sleep(0.1)
    return result


def fetch_rippling(board: dict, max_pages: int = 30) -> list[dict]:
    # Use the directory's validated endpoint rather than reconstructing it
    # from the company label. The directory may encode a distinct board slug.
    base = board["api_url"].split("?", 1)[0].rstrip("/")
    if not base.endswith("/jobs"):
        base += "/jobs"
    items = []
    for page in range(max_pages):
        data = safe_json(request(f"{base}?page={page}"))
        rows = data.get("items", [])
        if not rows:
            break
        items.extend(rows)
        if page + 1 >= int(data.get("totalPages", page + 1)):
            break
        time.sleep(0.1)
    result = []
    for item in items:
        jid = item.get("id")
        detail = {}
        if jid:
            try:
                detail = safe_json(request(f"{base}/{quote(str(jid), safe='')}"))
            except Exception:
                detail = {}
        desc_obj = detail.get("description") or {}
        desc = " ".join(text(v) for v in desc_obj.values()) if isinstance(desc_obj, dict) else text(desc_obj)
        pay = detail.get("payRangeDetails") or []
        pay_text = " ".join(
            f"{p.get('currency', 'USD')} {p.get('rangeStart')} - {p.get('rangeEnd')} {p.get('frequency')}"
            for p in pay if isinstance(p, dict)
        )
        result.append(normalize_job(
            board, {**item, **detail}, title=item.get("name") or detail.get("name"),
            location=join_location(detail.get("workLocations") or item.get("locations")),
            description=desc, salary_text=pay_text,
            url=item.get("url") or detail.get("url"), job_id=jid,
            department=join_location(item.get("department")),
            employment_type=detail.get("employmentType"),
            posted_at=detail.get("createdOn"),
        ))
        time.sleep(0.1)
    return result


FETCHERS = {
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "ashby": fetch_ashby,
    "workable": fetch_workable,
    "workday": fetch_workday,
    "recruitee": fetch_recruitee,
    "personio": fetch_personio,
    "rippling": fetch_rippling,
}


def parse_amount(value: str, suffix: str) -> float:
    number = float(value.replace(",", ""))
    return number * 1000 if suffix else number


def is_usd_marker(text_value: str, match_start: int) -> bool:
    """Reject CAD/AUD/NZD markers where the regex would otherwise match '$'."""
    prefix = text_value[max(0, match_start - 5):match_start].upper()
    if re.search(r"(?:CA|CAD|C|AU|AUD|A|NZ|NZD)\s*$", prefix):
        return False
    return True


def salary_qualifies(raw: dict) -> tuple[bool, str, str, str]:
    """Returns qualifies, normalized salary, basis, evidence."""
    # Structured Ashby compensation.
    comp = raw.get("compensation") or {}
    components = comp.get("summaryComponents") or []
    for c in components:
        if not isinstance(c, dict):
            continue
        component_type = str(c.get("compensationType") or c.get("type") or c.get("label") or "").lower()
        if component_type and not any(term in component_type for term in ("salary", "base", "cash")):
            continue
        currency = str(c.get("currencyCode") or "").upper()
        interval = str(c.get("interval") or "").upper()
        lo = c.get("minValue")
        hi = c.get("maxValue")
        if currency not in ("USD", "US DOLLAR", "US$") or lo is None:
            continue
        try:
            lo = float(lo)
            hi = float(hi) if hi is not None else lo
        except (TypeError, ValueError):
            continue
        if "HOUR" in interval or interval in ("1 HR", "1 HOUR"):
            if lo >= 45:
                return True, f"${lo:,.2f}-${hi:,.2f}/hour", "hourly", "ATS structured compensation"
        elif "YEAR" in interval or "ANNU" in interval:
            if lo >= 100000:
                return True, f"${lo:,.0f}-${hi:,.0f}/year", "annual", "ATS structured compensation"

    # Recruitee/Rippling structured pay often serialized into salary_text.
    corpus = " ".join([
        raw.get("salary_text", ""),
        raw.get("description", ""),
    ])
    # Only parse explicit USD markers; reject EUR/GBP/CAD/AUD.
    ranges = list(RANGE_RE.finditer(corpus))
    for m in ranges:
        if not is_usd_marker(corpus, m.start()):
            continue
        lo = parse_amount(m.group("lo"), m.group("lok"))
        hi = parse_amount(m.group("hi"), m.group("hik"))
        unit = (m.group("unit") or "").lower()
        context = corpus[max(0, m.start()-100):m.end()+70].lower()
        unit = unit or context
        if any(x in unit for x in ("hour", "/hr", " hr")):
            if lo >= 45 and lo <= 1000:
                return True, f"${lo:,.2f}-${hi:,.2f}/hour", "hourly", m.group(0)
        elif (
            any(x in unit for x in ("year", "annual", "annum", "/yr"))
            or SALARY_CONTEXT_RE.search(context)
            or 10000 <= lo <= 2000000
        ):
            if 100000 <= lo <= 2000000:
                return True, f"${lo:,.0f}-${hi:,.0f}/year", "annual", m.group(0)

    # Do not reinterpret the upper endpoint of a non-qualifying range as a
    # qualifying standalone salary (e.g. $44-$60/hour or $95K-$110K/year).
    if ranges:
        return False, "", "", ""

    for m in SINGLE_RE.finditer(corpus):
        if not is_usd_marker(corpus, m.start()):
            continue
        value = parse_amount(m.group("val"), m.group("k"))
        unit = m.group("unit").lower()
        if any(x in unit for x in ("hour", "/hr", " hr")) and 45 <= value <= 1000:
            return True, f"${value:,.2f}/hour", "hourly", m.group(0)
        if any(x in unit for x in ("year", "annual", "annum", "/yr")) and 100000 <= value <= 2000000:
            return True, f"${value:,.0f}/year", "annual", m.group(0)
    return False, "", "", ""


def ai_match(job: dict) -> tuple[bool, str]:
    fields = [
        ("title", job.get("title", "")),
        ("department", job.get("department", "")),
        ("description", job.get("description", "")),
    ]
    hits = []
    for label, value in fields:
        m = AI_RE.search(value or "")
        if m:
            hits.append(f"{label}: {m.group(0)}")
    return bool(hits), "; ".join(hits[:5])


def remote_match(job: dict, require_us: bool = True) -> tuple[bool, str, str]:
    workplace = (job.get("workplace_type") or "").lower()
    location = job.get("location") or ""
    desc = job.get("description") or ""
    raw = job.get("raw") or {}

    if any(x in workplace for x in ("hybrid", "on-site", "onsite", "office")) or raw.get("hybrid") is True or raw.get("on_site") is True:
        return False, "", "ATS identifies hybrid/on-site"
    elif raw.get("isRemote") is True or raw.get("telecommuting") is True or raw.get("remote") is True:
        remote = True
        evidence = "ATS remote flag"
    elif "remote" in workplace:
        remote = True
        evidence = "ATS workplace type"
    elif REMOTE_RE.search(location):
        remote = True
        evidence = "location field"
    elif REMOTE_RE.search(desc[:2500]):
        first_part = desc[:2500]
        if HYBRID_RE.search(first_part) and not re.search(
            r"\bfully remote\b|100\s*%\s*remote", first_part, re.I
        ):
            return False, "", "ambiguous hybrid/on-site description"
        remote = True
        evidence = "description explicitly states remote"
    else:
        return False, "", "no explicit remote signal"

    if not require_us:
        return True, evidence, "US filter disabled"

    combined = f"{location} {desc[:4000]} {job.get('salary_text', '')}"
    if US_RE.search(combined):
        return True, evidence, "US work eligibility explicitly indicated"
    return False, evidence, "US eligibility not established"


def make_job(row: dict, require_us: bool) -> Job | None:
    raw = row.get("raw") or {}
    ok_ai, ai_evidence = ai_match(row)
    if not ok_ai:
        return None
    ok_remote, remote_evidence, country_evidence = remote_match(row, require_us)
    if not ok_remote:
        return None

    salary_source = dict(row)
    salary_source["compensation"] = raw.get("compensation") or row.get("compensation") or {}
    ok_salary, salary, basis, salary_evidence = salary_qualifies(salary_source)
    if not ok_salary:
        return None

    company = row.get("company") or ""
    jid = str(row.get("job_id") or row.get("job_url") or row.get("title"))
    if not row.get("apply_url"):
        row["apply_url"] = row.get("job_url", "")

    return Job(
        platform=row["platform"],
        company=company,
        job_id=jid,
        title=row.get("title", ""),
        location=row.get("location", ""),
        department=row.get("department", ""),
        employment_type=row.get("employment_type", ""),
        workplace_type=row.get("workplace_type", ""),
        remote_evidence=remote_evidence,
        country_evidence=country_evidence,
        salary=salary,
        salary_basis=basis,
        salary_evidence=salary_evidence,
        ai_evidence=ai_evidence,
        description=row.get("description", "")[:12000],
        apply_url=row.get("apply_url", ""),
        job_url=row.get("job_url", ""),
        posted_at=str(row.get("posted_at", "")),
    )


def init_db(conn: sqlite3.Connection) -> None:
    conn.execute("""
    CREATE TABLE IF NOT EXISTS jobs (
        platform TEXT NOT NULL,
        company TEXT NOT NULL,
        job_id TEXT NOT NULL,
        title TEXT,
        location TEXT,
        department TEXT,
        employment_type TEXT,
        workplace_type TEXT,
        remote_evidence TEXT,
        country_evidence TEXT,
        salary TEXT,
        salary_basis TEXT,
        salary_evidence TEXT,
        ai_evidence TEXT,
        description TEXT,
        apply_url TEXT,
        job_url TEXT,
        posted_at TEXT,
        first_seen TEXT NOT NULL,
        last_seen TEXT NOT NULL,
        active INTEGER NOT NULL DEFAULT 1,
        PRIMARY KEY(platform, company, job_id)
    )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_active ON jobs(active, last_seen)")
    conn.commit()


def save_jobs(conn: sqlite3.Connection, jobs: list[Job]) -> tuple[list[Job], str]:
    now = utc_now()
    new_jobs = []

    for job in jobs:
        payload = asdict(job)
        payload["last_seen"] = now

        existing = conn.execute(
            "SELECT first_seen FROM jobs WHERE platform=? AND company=? AND job_id=?",
            (job.platform, job.company, job.job_id),
        ).fetchone()

        payload["first_seen"] = existing[0] if existing else now
        if not existing:
            new_jobs.append(job)

        cols = list(payload.keys())
        updates = ", ".join(
            f"{c}=excluded.{c}"
            for c in cols
            if c not in ("platform", "company", "job_id")
        )

        sql = (
            f"INSERT INTO jobs ({','.join(cols)},active) VALUES "
            f"({','.join('?' for _ in cols)},1) "
            f"ON CONFLICT(platform,company,job_id) DO UPDATE SET {updates},active=1"
        )
        conn.execute(sql, [payload[c] for c in cols])

    conn.commit()
    return new_jobs, now


def deactivate_missing(conn: sqlite3.Connection, seen_at: str) -> None:
    conn.execute("UPDATE jobs SET active=0 WHERE last_seen<>?", (seen_at,))
    conn.commit()


def export_csv(
    conn: sqlite3.Connection,
    path: Path,
    new_only_ids: set[tuple] | None = None,
) -> int:
    rows = conn.execute("""
        SELECT platform, company, job_id, title, location, department,
               employment_type, workplace_type, salary, salary_basis,
               salary_evidence, remote_evidence, country_evidence, ai_evidence,
               posted_at, first_seen, last_seen, apply_url, job_url, description
        FROM jobs WHERE active=1 ORDER BY first_seen DESC
    """).fetchall()

    headers = [
        "platform", "company", "job_id", "title", "location", "department",
        "employment_type", "workplace_type", "compensation", "compensation_basis",
        "salary_evidence", "remote_evidence", "country_evidence", "ai_evidence",
        "posted_at", "first_seen", "last_seen", "apply_url", "job_url", "description",
    ]

    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(headers)
        count = 0

        for row in rows:
            if new_only_ids is not None and (row[0], row[1], row[2]) not in new_only_ids:
                continue
            writer.writerow(row)
            count += 1

    return count


def scan(args) -> int:
    started = utc_now()

    if args.export_only:
        with sqlite3.connect(DB_PATH) as conn:
            init_db(conn)
            count = export_csv(conn, ALL_CSV)
        logging.info("Exported %d active jobs from local database.", count)
        return 0

    boards = load_directory(refresh=args.refresh_directory)
    full_directory_count = len(boards)

    if args.platform:
        selected = {
            p.strip().lower()
            for p in args.platform.split(",")
            if p.strip()
        }
        boards = [b for b in boards if b["platform"] in selected]

    if args.max_boards:
        by_platform = {}
        for board in boards:
            by_platform.setdefault(board["platform"], []).append(board)

        sampled = []
        platform_names = sorted(by_platform)

        while len(sampled) < args.max_boards and any(by_platform.values()):
            for name in platform_names:
                if by_platform[name] and len(sampled) < args.max_boards:
                    sampled.append(by_platform[name].pop(0))

        boards = sampled

    logging.info(
        "Loaded %d ATS boards across %d platforms.",
        len(boards),
        len(set(b["platform"] for b in boards)),
    )

    platform_stats = {
        p: {"boards": 0, "ok": 0, "failed": 0, "postings": 0, "matches": 0}
        for p in sorted(PLATFORMS)
    }

    errors = []
    matches: list[Job] = []
    postings_total = 0

    def work(board):
        return board, FETCHERS[board["platform"]](board)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(work, b): b for b in boards}

        for future in as_completed(futures):
            board = futures[future]
            platform = board["platform"]
            platform_stats[platform]["boards"] += 1

            try:
                _, rows = future.result()
                platform_stats[platform]["ok"] += 1
                platform_stats[platform]["postings"] += len(rows)
                postings_total += len(rows)

                for row in rows:
                    row["raw"] = row.get("raw") or {}

                    if platform == "ashby":
                        row["raw"]["compensation"] = (
                            row["raw"].get("compensation") or {}
                        )

                    job = make_job(row, not args.no_us_location_filter)

                    if job:
                        matches.append(job)
                        platform_stats[platform]["matches"] += 1

            except Exception as exc:
                platform_stats[platform]["failed"] += 1

                if len(errors) < 1000:
                    errors.append({
                        "platform": platform,
                        "company": board["company"],
                        "board_url": board["board_url"],
                        "error": str(exc)[:500],
                    })

            if (
                args.progress_every
                and sum(x["boards"] for x in platform_stats.values())
                % args.progress_every == 0
            ):
                done = sum(x["boards"] for x in platform_stats.values())
                logging.info(
                    "Progress: %d/%d boards; %d postings; %d matches",
                    done, len(boards), postings_total, len(matches),
                )

    # Deduplicate postings returned by multiple location rows or boards.
    dedup = {}
    for job in matches:
        key = (job.platform, job.company, job.job_id)
        dedup[key] = job

    matches = list(dedup.values())

    with sqlite3.connect(DB_PATH) as conn:
        init_db(conn)
        new_jobs, seen_at = save_jobs(conn, matches)

        full_coverage = (
            not args.platform
            and not args.max_boards
            and len(boards) == full_directory_count
            and sum(v["failed"] for v in platform_stats.values()) == 0
        )

        if full_coverage:
            deactivate_missing(conn, seen_at)

        all_count = export_csv(conn, ALL_CSV)
        new_keys = {
            (job.platform, job.company, job.job_id)
            for job in new_jobs
        }
        new_count = export_csv(conn, NEW_CSV, new_keys)

    finished = utc_now()

    report = {
        "version": APP_VERSION,
        "started_utc": started,
        "finished_utc": finished,
        "directory_source": DIRECTORY_JSON,
        "boards_attempted": len(boards),
        "postings_retrieved": postings_total,
        "qualifying_unique_jobs_this_scan": len(matches),
        "new_jobs_this_scan": len(new_jobs),
        "active_jobs_in_database": all_count,
        "new_jobs_csv_rows": new_count,
        "workers": args.workers,
        "salary_thresholds": {
            "hourly_usd_min": 45,
            "annual_usd_min": 100000,
        },
        "filters": {
            "ai_terms": AI_RE.pattern,
            "explicit_remote": True,
            "us_location_required": not args.no_us_location_filter,
            "salary_requires_lower_bound": True,
        },
        "platforms": platform_stats,
        "errors_sample": errors,
        "errors_total": sum(v["failed"] for v in platform_stats.values()),
        "notes": [
            "A directory board is a crawl target, not a guarantee of a successful response.",
            "Only explicitly disclosed, parseable compensation is accepted.",
            "Salary qualification uses the lower end of a disclosed range.",
            "Remote classification is conservative; verify each employer's geographic eligibility.",
            "A job may be missing if its ATS board is absent from the directory or its endpoint changes.",
        ],
    }

    REPORT_JSON.write_text(json.dumps(report, indent=2), encoding="utf-8")

    logging.info(
        "Finished. Boards=%d postings=%d qualifying=%d new=%d errors=%d",
        len(boards),
        postings_total,
        len(matches),
        len(new_jobs),
        report["errors_total"],
    )
    logging.info(
        "Outputs: %s, %s, %s, %s",
        ALL_CSV, NEW_CSV, DB_PATH, REPORT_JSON,
    )

    return 0


def parse_args():
    parser = argparse.ArgumentParser(
        description="Crawl public ATS job boards for remote AI roles."
    )
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument(
        "--max-boards",
        type=int,
        default=0,
        help="Limit boards for testing; default scans the full directory.",
    )
    parser.add_argument(
        "--platform",
        default="",
        help="Comma-separated platform filter, e.g. greenhouse,ashby,workday.",
    )
    parser.add_argument("--refresh-directory", action="store_true")
    parser.add_argument(
        "--no-us-location-filter",
        action="store_true",
        help="Include remote roles where US geographic eligibility is not established.",
    )
    parser.add_argument("--progress-every", type=int, default=100)
    parser.add_argument(
        "--export-only",
        action="store_true",
        help="Re-export existing database without contacting ATS boards.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    args = parse_args()

    if args.workers < 1 or args.workers > 20:
        print("--workers must be between 1 and 20", file=sys.stderr)
        raise SystemExit(2)

    try:
        raise SystemExit(scan(args))
    except KeyboardInterrupt:
        logging.error("Interrupted by user.")
        raise SystemExit(130)
    except Exception as exc:
        logging.exception("Fatal error: %s", exc)
        raise SystemExit(1)

