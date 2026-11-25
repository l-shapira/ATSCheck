"""Concept-map scoring: does the resume show each capability the posting asks for?

The prose-to-prose similarity gauge cannot connect a posting QUALITY ("thinks like a strategist") to the resume FACTS that
prove it ("cut cost to one-tenth"). A concept map does: each posting requirement is a short tag (3 words or less), each tag
lists the wording that counts as evidence, and every match reports the exact resume line behind it so it can be audited.

kind  skill : needs evidence; a gap lowers the score.
      trait : a quality; credited when evidenced, never penalised when not.
      tool  : pooled breadth. The posting asks for SOME of the listed tools, so one pooled credit comes from the exact-wording
              coverage K already measures, and individual unnamed tools are informational only.
Tag file: postings/<posting>.tags.json (hand-editable; this is the human-in-the-loop labeling surface).
"""
import json
import re
from dataclasses import dataclass, field


@dataclass
class TagResult:
    theme: str
    tag: str
    kind: str
    status: str                 # covered | implied | gap | tool
    posting: str = ""           # what the posting says (internal label, short)
    evidence: list = field(default_factory=list)
    how: str = ""               # keyword | example | both
    example: tuple = ()         # (entailment probability, resume line, decoded claim) from the quality decoder


def load_tags(path: str) -> dict:
    return json.load(open(path, encoding="utf-8"))


def _find(lines: list, patterns: list) -> list:
    return [ln for ln in lines if any(re.search(p, ln, re.I) for p in patterns)]


def _evidence_layer():
    """Adapter to the separate, reviewed quality->evidence layer (E:/pso/mine_evidence.py + its accepted.json).
    Additive and optional: returns None when the layer or its accepted list is absent, and the checker behaves as before.
    Nothing in the layer's store is read or written here; only its lookup() is called."""
    import importlib.util
    import os
    py = os.environ.get("ATS_EVIDENCE_PY", "E:/pso/mine_evidence.py")
    store = os.environ.get("ATS_EVIDENCE_STORE", "E:/pso/evidence")
    if os.environ.get("ATS_EVIDENCE", "1") == "0" or not os.path.isfile(py) \
            or not os.path.isfile(os.path.join(store, "accepted.json")):
        return None
    spec = importlib.util.spec_from_file_location("mine_evidence", py)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return lambda ln: mod.lookup(ln, store)


def score_concepts(resume, spec: dict, tool_cov: float = 0.0, tool_note: str = ""):
    """Returns (S, [theme, score, covered, counted], [TagResult])."""
    lines = [ln.strip(" -•\t") for ln in resume.raw.splitlines() if len(ln.split()) >= 3]
    look = _evidence_layer()
    layer = {ln: look(ln) for ln in lines} if look else {}    # line -> {quality: [matched rules]}
    results, themes = [], []
    for theme, tags in spec["themes"].items():
        rs = []
        for tag, d in tags.items():
            kind, frm = d.get("kind", "skill"), d.get("from", "")
            if kind == "tool":
                rs.append(TagResult(theme, tag, "tool", "tool", frm, [tool_note] if tool_note else []))
                continue
            ev = []
            if d.get("all_of"):
                parts = [_find(lines, [p]) for p in d["all_of"]]
                if all(parts):
                    ev = [p[0] for p in parts]
            else:
                ev = _find(lines, d.get("signals", []))
            status = "covered" if ev else "gap"
            how = "keyword" if ev else ""
            example = ()
            if d.get("claims"):                              # decoded quality -> experience claims (decoder.py)
                from .decoder import best_example, THRESH
                example = best_example(d["claims"], lines) or ()
                if example and example[0] >= THRESH:
                    if not ev:
                        status, ev, how = "covered", [example[1]], "example"
                    else:
                        how = "both"
            lay = [ln for ln, h in layer.items() if tag in h]          # reviewed evidence rules that match this quality
            if lay:
                if not ev:
                    status, ev = "covered", lay[:1]
                how = f"{how}+layer" if how else "layer"
            if not ev and d.get("implied_by"):
                imp = _find(lines, d["implied_by"])
                if imp:
                    status, ev = "implied", imp[:1]
            rs.append(TagResult(theme, tag, kind, status, frm, ev[:2], how, tuple(example)))
        results += rs
        counted = [r for r in rs if r.kind == "skill" or (r.kind == "trait" and r.status != "gap")]
        has_tool = any(r.kind == "tool" for r in rs)
        num = sum(r.status in ("covered", "implied") for r in counted) + (tool_cov if has_tool else 0.0)
        den = len(counted) + (1 if has_tool else 0)
        themes.append((theme, num / den if den else 1.0, int(round(num)), den))
    S = sum(t[1] for t in themes) / len(themes) if themes else 0.0
    return S, themes, results
