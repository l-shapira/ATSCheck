"""Outcome calibration: do higher-scored applications actually get interviews?

postings/outcomes.tsv is an append-only log, one row per event:
    date  posting  resume  final  K  outcome
outcome is one of applied, screen, interview, offer, rejected, ghosted, withdrawn. The score columns are filled when
the application is first logged (the resume as sent, against that posting) and copied to later events.

Honesty rules:
  - An application with no result yet (only applied / screen) is in flight and is not a data point.
  - The furthest stage ever reached counts: an interview later rejected still reached interview.
  - No rate is printed for a group under MIN_N applications; "2 of 3" is an anecdote, not a rate.
"""
import csv
import datetime as _dt
from pathlib import Path

LOG = Path(__file__).resolve().parents[1] / "postings" / "outcomes.tsv"
FIELDS = ["date", "posting", "resume", "final", "K", "outcome"]
STAGES = ["applied", "screen", "interview", "offer"]
CLOSED_NEGATIVE = {"rejected", "ghosted", "withdrawn"}
OUTCOMES = set(STAGES) | CLOSED_NEGATIVE
MIN_N = 5
BANDS = [(0, 80, "under 80"), (80, 90, "80-89"), (90, 101, "90+")]


def read(path: Path = LOG) -> list:
    if not path.exists():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f, delimiter="\t"))


def add(posting: str, resume: str, outcome: str, date: str = "", path: Path = LOG, scorer=None) -> dict:
    outcome = outcome.lower()
    if outcome not in OUTCOMES:
        raise SystemExit(f"outcome must be one of: {', '.join(sorted(OUTCOMES))}")
    rows = read(path)
    prior = [r for r in rows if r["posting"] == posting]
    if prior:
        final, k, resume = prior[0]["final"], prior[0]["K"], resume or prior[0]["resume"]
    else:
        if not resume:
            raise SystemExit("the first event for a posting needs the resume that was sent")
        final, k = (scorer or _score)(posting, resume)
        final, k = f"{final:.1f}", f"{k:.2f}"
    row = {"date": date or _dt.date.today().isoformat(), "posting": posting, "resume": resume,
           "final": final, "K": k, "outcome": outcome}
    new = not path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, FIELDS, delimiter="\t")
        if new:
            w.writeheader()
        w.writerow(row)
    return row


def _score(posting: str, resume: str):
    from .parse import load, read_text
    from .scoring import score
    from .concepts import load_tags
    tp = Path(posting).with_suffix(".tags.json")
    rep = score(load(resume), read_text(posting), load_tags(str(tp)) if tp.is_file() else None)
    return rep.final, rep.scores["K"]


def applications(rows: list) -> list:
    """[(posting, final, K, furthest stage, result)] with result 'interview' / 'no interview' / 'in flight'."""
    by = {}
    for r in rows:
        by.setdefault(r["posting"], []).append(r)
    out = []
    for p, rs in by.items():
        outs = [r["outcome"] for r in rs]
        furthest = max((s for s in outs if s in STAGES), key=STAGES.index, default="applied")
        if STAGES.index(furthest) >= STAGES.index("interview"):
            result = "interview"
        elif any(o in CLOSED_NEGATIVE for o in outs):
            result = "no interview"
        else:
            result = "in flight"
        out.append((p, float(rs[0]["final"]), float(rs[0]["K"]), furthest, result))
    return out


def report(rows: list) -> str:
    apps = applications(rows)
    done = [a for a in apps if a[4] != "in flight"]
    flight = len(apps) - len(done)
    L = [f"{len(apps)} application(s) logged: {len(done)} with a result, {flight} in flight (not counted)."]
    if not done:
        return "\n".join(L + ["No results yet: nothing to calibrate."])
    L.append("Interview rate by FinalScore at the time of applying:")
    for lo, hi, name in BANDS:
        grp = [a for a in done if lo <= a[1] < hi]
        hits = sum(a[4] == "interview" for a in grp)
        rate = f"{hits / len(grp):.0%}" if len(grp) >= MIN_N else f"rate withheld (n < {MIN_N})"
        L.append(f"  {name:9} n={len(grp):<3} interviews={hits:<3} {rate}")
    yes = [a for a in done if a[4] == "interview"]
    no = [a for a in done if a[4] == "no interview"]
    if len(yes) >= MIN_N and len(no) >= MIN_N:
        mean = lambda g, i: sum(a[i] for a in g) / len(g)
        L.append(f"Mean FinalScore: interview {mean(yes, 1):.1f} vs no interview {mean(no, 1):.1f}; "
                 f"mean K: {mean(yes, 2):.2f} vs {mean(no, 2):.2f}")
    else:
        L.append(f"Score comparison withheld until both groups have {MIN_N}+ applications "
                 f"(now {len(yes)} interview, {len(no)} no interview).")
    return "\n".join(L)
