"""CareerOneStop (U.S. Department of Labor) Certification Finder and License Finder: certifications and state
licenses with the occupations they apply to (PMP, CPA, RN, CDL, CISSP, ...).

The Web API needs a free registration (https://www.careeronestop.org/Developers/WebAPI/registration.aspx), which
issues a user ID and token. Set CAREERONESTOP_USER_ID and CAREERONESTOP_TOKEN; the loader is written against the live
API once credentials exist, so its responses can be checked rather than assumed.
"""
import os
from pathlib import Path

NAME = "careeronestop"
LICENSE = "CareerOneStop Web API terms of use - U.S. Department of Labor"
URL = "https://www.careeronestop.org/Developers/WebAPI/web-api.aspx"


def load(raw: Path, w) -> str:
    from ..build import SourceUnavailable
    if not (os.environ.get("CAREERONESTOP_USER_ID") and os.environ.get("CAREERONESTOP_TOKEN")):
        raise SourceUnavailable("set CAREERONESTOP_USER_ID and CAREERONESTOP_TOKEN (free registration: "
                                "https://www.careeronestop.org/Developers/WebAPI/registration.aspx)")
    raise SourceUnavailable("credentials found; the certification/license loader is written against the live API next")
