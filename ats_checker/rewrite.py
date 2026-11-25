"""Rewrite guidance. Never invents facts: missing numbers become explicit placeholders
for the candidate to confirm (human-in-the-loop)."""
from .pso import Analysis

STRONG = {"responsible for": "Owned", "helped": "Contributed to", "assisted": "Supported",
          "worked on": "Delivered", "involved in": "Contributed to", "participated in": "Contributed to",
          "duties included": "Delivered", "tasked with": "Delivered", "handled": "Operated",
          "managed": "Led"}
TEMPLATE = "<Verb> <scope> by <method/tool> producing <metric change> <timeframe>."


def suggest(a: Analysis) -> dict:
    text = a.text.strip().rstrip(".")
    for weak, strong in STRONG.items():
        if text.lower().startswith(weak):
            text = strong + text[len(weak):]
            break
    asks = []
    if not a.has_scope: asks.append("[SCOPE: # people / systems / users / data volume]")
    if not a.tools: asks.append("[TOOL/METHOD: what exactly did you use?]")
    if not a.metrics or not a.outcome: asks.append("[METRIC: baseline -> result, e.g. 'from X to Y' or '-N%']")
    if not a.has_timeframe: asks.append("[TIMEFRAME: e.g. 'within N months']")
    draft = text + (" -- " + " ".join(asks) if asks else "")
    return {"original": a.text, "draft": draft, "confirm": asks, "template": TEMPLATE,
            "provenance": "rewrite=derived from original; bracketed fields=manual input required"}
