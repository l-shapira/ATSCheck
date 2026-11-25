"""Problem -> Solution -> Outcome detection and evidence extraction."""
import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from .canon import ontology, skills_in

_ROOT = Path(__file__).resolve().parent.parent
LEXDIR = os.environ.get("ATS_LEXDIR", str(_ROOT / "pso" / "lexicons"))
USE_SRL = os.environ.get("ATS_SRL", "1") != "0"


@lru_cache(maxsize=1)
def lexicons() -> dict:
    r"""Problem / resolution / outcome lemma sets built by E:\pso\build_lexicons.py (WordNet senses, audited)."""
    out = {}
    for name in ("problem", "resolution", "outcome"):
        try:
            out[name] = {l.strip() for l in open(os.path.join(LEXDIR, name + ".txt"), encoding="utf8") if l.strip()}
        except OSError:
            out[name] = set()
    return out


_WNL = None


@lru_cache(maxsize=None)
def _lemma(word: str, pos: str) -> str:
    global _WNL
    if _WNL is None:
        try:
            from nltk.stem import WordNetLemmatizer
            _WNL = WordNetLemmatizer()
        except Exception:
            return word.lower()
    try:
        return _WNL.lemmatize(word.lower(), pos)
    except Exception:
        return word.lower()


def _in_lex(span: str, lex: set) -> bool:
    return any(_lemma(w, p) in lex for w in re.findall(r"[A-Za-z][A-Za-z-]+", span or "") for p in ("n", "v", "a"))


def srl_evidence(text: str) -> dict:
    """What SRL + the lexicons add. Additive only: callers OR this into the regex result, never subtract.
    problem  the thing the opening verb acted on names a problem (lexicon word), or is the quantity being cut/reduced
    solution a 'by <gerund> ...' method clause exists
    outcome  an outcome-class verb carries an explicit amount"""
    if not USE_SRL:
        return {}
    try:
        from . import srl
        r = srl.roles(text)
    except Exception:
        return {}
    if not r or not r.get("thing") or not r.get("pred"):
        return {}
    lx = lexicons()
    verb = _lemma(r["pred"], "v")
    ev = {"solution": bool(r.get("method"))}
    change_verb = verb in lx["outcome"]
    ev["problem"] = ev["solution"] and (_in_lex(r["thing"], lx["problem"]) or change_verb)
    ev["outcome"] = change_verb and bool(r.get("amount"))
    ev["roles"] = r
    return ev

PROBLEM = re.compile(r"\b(faced|inconsistent|lack(?:ing|ed)?|legacy|bottleneck\w*|manual|slow|"
                     r"unreliable|outage\w*|incidents?|backlog|failing|failures?|high (?:cost|latency)|"
                     r"unauthorized|downtime|vulnerabilit\w+|defects?|errors?|churn|gaps?|loss(?:es)?|lost|losing|forget\w*|forgot\w*|"
                     r"miss(?:ing|ed|es)|drift\w*|leak\w*|exposure|blind spots?|discard\w*|unprovable|unverif\w+)\b", re.I)
SOLUTION = re.compile(r"\b(implemented|designed|deployed|automated|migrated|integrated|engineered|"
                      r"architected|built|developed|created|introduced|established|re-?architected|"
                      r"refactored|optimi[sz]ed|remediated|led|launched|established|negotiated|"
                      r"consolidated|standardi[sz]ed|hardened|authored|wrote|mapped|prototyped|shipped|diagnosed|traced|directed|"
                      r"owned|drove|delivered|resolved|moved|prepared|restored|caught|ran|managed|embedded|self-hosted|fine-tuned)\b", re.I)
IDENTIFIER = re.compile(r"\b(?:SHA|RFC|ISO|IEC|NIST|FIPS|AES|TLS|SSL|IPv|CVE|GPT|HTTP|PCI|SOC)[-\s]?\d[\w.-]*", re.I)
BY_GERUND = re.compile(r"\bby\s+[a-z-]+ing\b", re.I)
# A problem can be named by the opening verb itself: "Removed the risk of X by building Y".
PROBLEM_FRAME = re.compile(
    r"^\s*(?:removed|eliminated|prevented|stopped|closed|resolved|fixed|replaced|restored|unblocked|avoided|"
    r"mitigated|remediated|retired|eradicated|shortened|prepared|compensated|countered|offset|addressed|guarded|safeguarded|reduced|cut|lowered|decreased|minimi[sz]ed|slashed)\b"
    r"[^.;]*?\bby\s+[a-z-]+ing\b", re.I)
# Results stated in words rather than digits ("in minutes", "restoring ...", "with zero breach").
QUAL_OUTCOME = re.compile(
    r"\b(?:in|within)\s+(?:seconds|minutes|hours|days)\b|"
    r"\b(?:restor(?:ed|ing)|prevent(?:ed|ing)|preserv(?:ed|ing)|eliminat(?:ed|ing)|unblock(?:ed|ing)|"
    r"earn(?:ed|ing)|brought back|enabling|enabled)\b|"
    r"\bwith zero\b|\bbetter than\b|\bcatch(?:es)?\b.{0,40}\bbetter\b|\bfrom\s+\w+\s+to\s+\w+\b|"
    r"\b(?:shorten|cut|reduc|lower|speed|accelerat)\w*\b[^.;]{0,60}\bto\s+(?:hours|minutes|seconds|days|one-tenth|a fraction)\b|"
    r"\b(?:turn|convert|transform)(?:ed|ing)\b[^.;]{0,70}\binto\b|"
    r"\bso (?:that )?(?:each|every|teams?|clients?|they|it|offerings?|users?)\b|"
    r"\bsubmitted (?:as|to|for)\b|\bpublished\b|\bwhich (?:brought|restored|enabled|let)\b", re.I)
_NUM = r"\$?\d[\d,]*(?:\.\d+)?"
OUTCOME = re.compile(
    rf"(?:\b(?:reduc|improv|increas|cut|decreas|lower|rais|boost|sav|grow|accelerat|eliminat|shorten)\w*\b"
    rf"[^.;]*?{_NUM}\s*(?:%|x|k|m|b|ms|s|hours?|days?|mins?|minutes?)?)"
    rf"|(?:{_NUM}\s*(?:%|x)\b)|(?:from\s+{_NUM}\S*\s+to\s+{_NUM})|(?:\$\s?{_NUM}\s*[kmb]?)", re.I)
METRIC = re.compile(rf"{_NUM}\s*(?:%|x|ms|tb|gb|mb|k|m|b|req/s|hours?|days?|minutes?|mins?|servers?|users?|"
                    rf"customers?|people|engineers?|vlans?|services?|clients?)?\b", re.I)
TIMEFRAME = re.compile(r"\b(?:within|over|in|across)\s+(?:the\s+)?(?:\d+|one|two|three|four|six|twelve|several)\s+"
                       r"(?:days?|weeks?|months?|quarters?|years?)\b|\b(?:Q[1-4]\s+)?(?:19|20)\d{2}\b|"
                       r"\b(?:per|each|every)\s+(?:day|week|month|quarter|year)\b", re.I)
SCOPE = re.compile(r"(?<![\w.])[~]?(?:\d[\d,]*|two|three|four|five|six|seven|eight|nine|ten)\+?(?:\s*-\s*|\s+)"
                   r"(?:person|servers?|users?|customers?|engineers?|people|vlans?|services?|clients?|teams?|sites?|"
                   r"regions?|datacenters?|tb|gb|applications?|apps|machines?|endpoints?|devices?|analysts?|documents?|"
                   r"verticals?|offerings?|platforms?|systems?|workflows?|pipelines?|stakeholders?|photos?|images?|reports?|inspections?|roofs?|properties|claims?|cases?|tickets?|accounts?|projects?|records?|file[- ]types?|formats?)\b", re.I)
VAGUE = re.compile(r"\b(significant(?:ly)?|major(?:ly)?|drastic(?:ally)?|substantial(?:ly)?|"
                   r"numerous|various|several|many|a lot|greatly)\b", re.I)


@dataclass
class Analysis:
    text: str
    problem: bool = False
    solution: bool = False
    outcome: bool = False
    metrics: list = field(default_factory=list)
    tools: set = field(default_factory=set)
    has_timeframe: bool = False
    has_scope: bool = False
    vague: list = field(default_factory=list)
    weak_opener: str = ""
    fluff: list = field(default_factory=list)

    @property
    def P(self) -> float:
        return (self.problem + self.solution + self.outcome) / 3

    @property
    def E(self) -> float:
        # metrics 0.4, tools 0.2, scope 0.2, timeframe 0.2; vague language penalised
        e = (0.4 * bool(self.metrics) + 0.2 * bool(self.tools) +
             0.2 * self.has_scope + 0.2 * self.has_timeframe)
        return max(0.0, e - 0.1 * len(self.vague))

    @property
    def missing(self) -> list:
        m = []
        if not self.solution: m.append("action/solution (concrete verb + system)")
        if not self.problem: m.append("problem/baseline (what was broken or missing)")
        if not self.outcome or not self.metrics: m.append("outcome metric (number, baseline -> result)")
        if not self.has_timeframe: m.append("timeframe")
        if not self.has_scope: m.append("scope (people/systems/volume)")
        if not self.tools: m.append("named tool/method")
        return m


def analyze(text: str) -> Analysis:
    o = ontology()
    low = text.lower()
    a = Analysis(text=text)
    framed = bool(PROBLEM_FRAME.search(text))
    a.problem = bool(PROBLEM.search(text)) or framed
    # the "by <verb>ing ..." clause is the solution
    a.solution = bool(SOLUTION.search(text)) or framed or bool(BY_GERUND.search(text))
    a.outcome = bool(OUTCOME.search(text)) or bool(QUAL_OUTCOME.search(text))
    if not (a.problem and a.solution and a.outcome):
        ev = srl_evidence(text)
        a.problem = a.problem or bool(ev.get("problem"))
        a.solution = a.solution or bool(ev.get("solution"))
        a.outcome = a.outcome or bool(ev.get("outcome"))
    clean = IDENTIFIER.sub(" ", text)  # SHA-256, RFC 3161, ISO 27001, GPT-4o ... are names, not results
    a.metrics = [m.group(0).strip() for m in METRIC.finditer(clean) if re.search(r"\d", m.group(0))]
    a.tools = skills_in(text)
    a.has_timeframe = bool(TIMEFRAME.search(text))
    a.has_scope = bool(SCOPE.search(text))
    a.vague = [m.group(0).lower() for m in VAGUE.finditer(text)]
    a.weak_opener = next((w for w in o["verbs"]["weak"] if low.startswith(w)), "")
    a.fluff = [w for w in o["ai_fluff"] if re.search(rf"\b{re.escape(w)}\b", low)]
    return a
