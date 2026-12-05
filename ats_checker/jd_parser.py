"""Strip posting-file metadata and split multi-job posting files."""
import re

_META = re.compile(
    r"^(?:={10,}|-{10,}|JOB\s+\d+|DESCRIPTION"
    r"|Posting\s+ID:.*|Company:.*|Role:.*|Location:.*"
    r"|Employment\s+Type:.*|Seniority:.*|URL:.*|Status:.*)\s*$",
    re.I | re.M,
)
_MULTI_BLANK = re.compile(r"\n{3,}")
_BLOCK_SEP = re.compile(r"={10,}\s*\nJOB\s+\d+\s*\n={10,}", re.M)
_COMPANY = re.compile(r"^Company:\s*(.+)$", re.I | re.M)
_ROLE = re.compile(r"^(?:Role|Title|Job\s+Title|Position):\s*(.+)$", re.I | re.M)


def strip_posting_meta(text: str) -> str:
    """Remove metadata-only lines from a posting file before keyword extraction."""
    cleaned = _META.sub("", text)
    return _MULTI_BLANK.sub("\n\n", cleaned).strip()


def parse_posting_file(text: str) -> list:
    """Split a multi-job posting file into a list of job dicts.

    Each dict: {num, company, role, body}
    body = description text with metadata stripped (preserving Role/Title line for scoring).
    """
    parts = [p for p in _BLOCK_SEP.split(text) if p.strip()]
    jobs = []
    for i, part in enumerate(parts, 1):
        if not part.strip():
            continue
        company = (m.group(1).strip() if (m := _COMPANY.search(part)) else "")
        role = (m.group(1).strip() if (m := _ROLE.search(part)) else "")
        body = strip_posting_meta(part)
        if body:
            if role and not _ROLE.search(body):
                body = f"Title: {role}\n{body}"
            jobs.append({"num": i, "company": company, "role": role, "body": body})
    return jobs
