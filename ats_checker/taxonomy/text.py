"""Normalization and alias generation shared by every taxonomy loader and by the matcher.

A posting phrase and a taxonomy alias meet only through norm(): lowercase, NFKC, one space between tokens, edge
punctuation stripped. Tokens keep the characters that carry meaning in skill names (C++, C#, .NET, CI/CD, Node.js).

Alias kinds and how the matcher treats them:
    pref / alt / title  any case
    acronym             only when written in capitals in the text ("LAWS" yes, "laws" no)
    brand               only when capitalized in the text ("Excel" yes, "excel"... no; "Teams" yes, "teams" no)
"""
import re
import unicodedata

TOKEN = re.compile(r"[A-Za-z0-9+#][A-Za-z0-9+#/.\-~']*[A-Za-z0-9+#]|[A-Za-z0-9+#]")
_PAREN = re.compile(r"\s*\(([^()]{1,60})\)\s*")
_ACR = re.compile(r"[A-Z][A-Z0-9]{1,7}")
MAX_TOKENS = 8
CASED = {"acronym", "brand"}
# Function words that never open or close a skill name; an alias that does is a label fragment.
_STOP = set("a an the and or of to in for with on at by as is are be from that this into via".split())
# O*NET names product families "<product> software"; the bare product name is the same concept.
_GENERIC_TAIL = {"software"}


# A word below this Zipf frequency (wordfreq) is a proper name rather than an English word: Splunk 2.2, Atlassian
# 1.9, Salesforce 2.9; compare deployment 3.9, mapping 3.9, enterprise 4.4.
PROPER_ZIPF = 3.0


def _zipf(word: str) -> float:
    try:
        from wordfreq import zipf_frequency
    except ImportError:
        return 9.0
    return zipf_frequency(word.lower(), "en")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s).replace("’", "'").lower()
    return " ".join(t.rstrip(".") if t.endswith(".") and not re.fullmatch(r"\.?[a-z]+\.[a-z]+", t) else t
                    for t in TOKEN.findall(s))


def tokens(text: str) -> list:
    """[(token, start, end)] over the original text."""
    return [(m.group(0), m.start(), m.end()) for m in TOKEN.finditer(text)]


def _acronym_of(acr: str, words: list) -> int:
    """Number of words immediately before the acronym whose initials spell it (0 if none)."""
    a = acr.lower()
    for k in range(min(len(a), len(words)), 1, -1):
        if "".join(w[0] for w in words[-k:] if w).lower() == a:
            return k
    return 0


def variants(label: str, kind: str = "pref", vendors: frozenset = frozenset()) -> dict:
    """{normalized alias: kind} for one taxonomy label.

    - "Python Tools for Visual Studio (PTVS)" -> also "PTVS" (acronym) and the label without the parenthetical
    - "Amazon Web Services AWS CloudFormation" (O*NET inlines acronyms) -> "AWS CloudFormation" and
      "Amazon Web Services CloudFormation"; an inline acronym counts only when it equals the initials of the words
      right before it. A bare acronym alias is made only when its expansion is the whole rest of the label
      ("Legislative Automative Workflow System LAWS" -> "LAWS"), never from a longer product name.
    - "<X> software" -> also "<X>"
    - a leading vendor word (first word of many product names in the same source) is dropped, as a brand alias:
      "Microsoft Excel" -> "Excel"
    """
    out = {}

    def add(s, k):
        if _ACR.fullmatch(s.strip()):
            k = "acronym"
        n = norm(s)
        w = n.split()
        if not w or w[0] in _STOP or w[-1] in _STOP:     # "and procedures", "be responsible"
            return
        if len(w) <= MAX_TOKENS and (n not in out or out[n] in CASED and k not in CASED):
            out[n] = k

    base = label.strip()
    add(base, kind)
    plain = _PAREN.sub(" ", base).strip()
    for m in _PAREN.finditer(base):
        inner = m.group(1).strip()
        if _ACR.fullmatch(inner):
            # "(AI)" names the whole label only when it closes the label and spells the words before it
            # ("Python Tools for Visual Studio (PTVS)"); in "Artificial Intelligence (AI) Security" it names part of it
            before = [x for x in base[:m.start()].split() if x.lower() not in _STOP]
            if not base[m.end():].strip() and _acronym_of(inner, before) == len(before):
                add(inner, "acronym")
        elif inner and not re.search(r"\b(?:e\.g|i\.e|see|formerly|includes?)\b", inner, re.I):
            add(inner, kind)
    forms = [plain]
    pw = plain.split()
    # "Amazon Web Services AWS software" -> "Amazon Web Services AWS", but "Deployment software" keeps its tail: the
    # bare remainder must still name something (an acronym, or a proper name that is not an English word)
    if (len(pw) >= 2 and pw[-1].lower() in _GENERIC_TAIL
            and any(_ACR.fullmatch(x) or _zipf(x) < PROPER_ZIPF for x in pw[:-1])):
        forms.append(" ".join(pw[:-1]))
    for f in list(forms):
        words = f.split()
        for i, w in enumerate(words):
            if _ACR.fullmatch(w):
                k = _acronym_of(w, words[:i])
                if k:
                    forms.append(" ".join(words[:i - k] + [w] + words[i + 1:]))
                    forms.append(" ".join(words[:i] + words[i + 1:]))
                    if k == i and i == len(words) - 1:
                        add(w, "acronym")
    for f in forms:
        add(f, kind)
        fw = f.split()
        rest = fw[1:]
        # the remainder must still name something: one word (the matcher checks its case and frequency), or a phrase
        # with an acronym or a word below Zipf 4 ("Microsoft Visual Studio" -> "Visual Studio"); never an all-English
        # phrase ("QuickBase business management software" -> no "business management software")
        # A lone remainder that is a version, roman numeral or short acronym ("JudgeIt II" -> "II", "Amazon ECS" ->
        # "ECS") means nothing without the vendor word, so it is not kept.
        lone_bad = len(rest) == 1 and (re.fullmatch(r"[IVX]+|[\d.]+|v?\d[\w.]*", rest[0])
                                       or _ACR.fullmatch(rest[0]) and len(rest[0]) <= 3)
        if len(fw) >= 2 and norm(fw[0]) in vendors and not lone_bad and (
                len(rest) == 1 or any(_ACR.fullmatch(x) or _zipf(x) < 4.0 for x in rest)):
            add(" ".join(rest), "brand")
    return out
