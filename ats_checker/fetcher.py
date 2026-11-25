"""Fetch LinkedIn job postings via the guest API.

Extracted from postings/postingtotext.py so the GUI can import it directly.
The original script is left unchanged.
"""
import re
import time

_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "text/html",
}


def _extract_job_id(url: str) -> str:
    m = re.search(r"/jobs/view/(?:[^/]*-)?(\d+)", url)
    return m.group(1) if m else ""


def _clean(s: str) -> str:
    if not s:
        return ""
    return re.sub(r"\s+", " ", s).strip()


def _fetch_html(session, job_id: str):
    url = f"https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}"
    try:
        r = session.get(url, headers=_HEADERS, timeout=20)
    except Exception:
        return None
    if r.status_code != 200 or not r.text.strip():
        return None
    return r.text


def _parse_job(html: str, job_id: str, url: str) -> dict:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")

    def text(sel):
        el = soup.select_one(sel)
        return _clean(el.get_text()) if el else ""

    def text_all(sel):
        return [_clean(e.get_text()) for e in soup.select(sel) if _clean(e.get_text())]

    role = text("h2.topcard__title")
    company = text("a.topcard__org-name-link") or text("span.topcard__flavor")
    location = text("span.topcard__flavor--bullet")

    desc_el = soup.select_one("div.show-more-less-html__markup")
    description = _clean(desc_el.get_text("\n")) if desc_el else ""

    labels = text_all("h3.description__job-criteria-subheader")
    values = text_all("span.description__job-criteria-text")
    cmap = dict(zip(labels, values))

    return {
        "posting_id": job_id,
        "company": company,
        "role": role,
        "location": location,
        "employment_type": cmap.get("Employment type", "") or cmap.get("Employment Type", ""),
        "seniority": cmap.get("Seniority level", "") or cmap.get("Seniority Level", ""),
        "description": description,
        "url": url,
        "status": "OK" if role else "PARSE_FAIL",
    }


def fetch_postings(urls: list, delay: float = 2.0, progress_cb=None) -> list:
    """Fetch each LinkedIn URL. Returns list of job dicts.

    progress_cb(i, n, company, role) is called after each fetch.
    """
    import requests
    session = requests.Session()
    session.headers.update(_HEADERS)
    records = []
    for i, url in enumerate(urls, 1):
        url = url.strip()
        if not url:
            continue
        job_id = _extract_job_id(url)
        if not job_id:
            rec = {"posting_id": "", "company": "", "role": "", "location": "",
                   "employment_type": "", "seniority": "", "description": "",
                   "url": url, "status": "INVALID_URL"}
            records.append(rec)
            if progress_cb:
                progress_cb(i, len(urls), "", "INVALID_URL")
            continue
        html = _fetch_html(session, job_id)
        if not html:
            rec = {"posting_id": job_id, "company": "", "role": "", "location": "",
                   "employment_type": "", "seniority": "", "description": "",
                   "url": url, "status": "FETCH_FAIL"}
            records.append(rec)
            if progress_cb:
                progress_cb(i, len(urls), "", "FETCH_FAIL")
        else:
            rec = _parse_job(html, job_id, url)
            records.append(rec)
            if progress_cb:
                progress_cb(i, len(urls), rec["company"], rec["role"])
        if i < len(urls):
            time.sleep(delay)
    return records


def records_to_txt(records: list) -> str:
    """Serialise job records to the multi-job .txt format."""
    parts = []
    for i, r in enumerate(records, 1):
        lines = [
            "=" * 80,
            f"JOB {i}",
            "=" * 80,
            "",
            f"Posting ID: {r.get('posting_id', '')}",
            f"Company: {r.get('company', '')}",
            f"Role: {r.get('role', '')}",
            f"Location: {r.get('location', '')}",
            f"Employment Type: {r.get('employment_type', '')}",
            f"Seniority: {r.get('seniority', '')}",
            f"URL: {r.get('url', '')}",
            f"Status: {r.get('status', '')}",
            "",
            "DESCRIPTION",
            "-" * 80,
            r.get("description") or "[No description]",
            "",
        ]
        parts.append("\n".join(lines))
    return "\n".join(parts)
