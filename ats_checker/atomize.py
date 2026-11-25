"""Split compound bullets into atomic assertions.
Conservative on purpose: only semicolons separate claims. "Did X and cut Y by 30%" is ONE
cause->effect statement, never two; see tighten.py for rewriting it into a single clean sentence."""
import re


def atomize(bullet: str) -> list:
    parts = [p.strip(" ,.") for p in re.split(r";\s+", bullet) if p.strip(" ,.")]
    return parts or [bullet]
