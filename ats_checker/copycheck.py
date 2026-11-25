"""Detect verbatim copying of job-posting text into a resume."""
import re

_W = re.compile(r"[a-z0-9+#/]+")


def _words(t):
    return _W.findall(t.lower())


def shingles(words, n):
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


def copied_lines(resume_lines: list, jd_text: str, n: int = 6, min_ratio: float = 0.5) -> list:
    """Return [(line, ratio, shared_phrase)] where >= min_ratio of a line's n-grams occur in the JD,
    or two or more distinct n-grams match."""
    jd = shingles(_words(jd_text), n)
    hits = []
    for line in resume_lines:
        sh = shingles(_words(line), n)
        if not sh:
            continue
        shared = sh & jd
        ratio = len(shared) / len(sh)
        if shared and (ratio >= min_ratio or len(shared) >= 2):
            hits.append((line, round(ratio, 2), " ".join(sorted(shared)[0])))
    return hits
