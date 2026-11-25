"""Which applicant tracking system a posting runs on, from its URL host. Known vendors return their name; any other
web host is returned as the host (a job board like linkedin.com says nothing about the employer's ATS)."""
import re
from urllib.parse import urlparse

VENDORS = [
    ("Greenhouse", ("greenhouse.io",)),
    ("Lever", ("lever.co",)),
    ("Ashby", ("ashbyhq.com",)),
    ("Workday", ("myworkdayjobs.com", "myworkdaysite.com")),
    ("iCIMS", ("icims.com",)),
    ("SAP SuccessFactors", ("successfactors.com", "successfactors.eu", "jobs2web.com")),
    ("Dayforce", ("dayforcehcm.com",)),
    ("UKG UltiPro", ("ultipro.com", "ultipro.ca")),
    ("Oracle Taleo", ("taleo.net",)),
    ("BambooHR", ("bamboohr.com",)),
    ("SmartRecruiters", ("smartrecruiters.com",)),
    ("Cornerstone", ("csod.com",)),
    ("Jobvite", ("jobvite.com",)),
    ("Workable", ("workable.com",)),
]
_ORACLE = re.compile(r"(^|\.)oraclecloud\d{0,2}\.com$")
_URL = re.compile(r"https?://[^\s)>\]]+")


def vendor_of(url: str):
    """Vendor name, the host for an unknown site, or None for something that is not a web URL."""
    try:
        u = urlparse(url.strip())
    except ValueError:
        return None
    if u.scheme not in ("http", "https") or not u.hostname:
        return None
    host = u.hostname.lower()
    for name, domains in VENDORS:
        if any(host == d or host.endswith("." + d) for d in domains):
            return name
    if _ORACLE.search(host):
        return "Oracle Recruiting Cloud"
    return host


def posting_vendor(text: str):
    """(vendor, url) for the first URL in a posting that names a known ATS, else the first URL's host, else None."""
    urls = _URL.findall(text)
    known = [(vendor_of(u), u) for u in urls if vendor_of(u) and "." not in vendor_of(u).replace(" ", "")]
    if known:
        return known[0]
    return (vendor_of(urls[0]), urls[0]) if urls else None
