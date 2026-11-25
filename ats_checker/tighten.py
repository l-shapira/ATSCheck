"""Rewrite 'did X and <outcome verb> Y' as 'did X, <outcome verb>-ing Y' so the result is
visibly tied to the action. Uses spaCy to find the coordinated verb; wording is otherwise untouched."""
from functools import lru_cache

# outcome verbs only: these describe a result, so they attach to the action as a participle
GERUND = {"reduced": "reducing", "cut": "cutting", "improved": "improving", "increased": "increasing",
          "lowered": "lowering", "decreased": "decreasing", "saved": "saving", "eliminated": "eliminating",
          "shortened": "shortening", "boosted": "boosting", "accelerated": "accelerating",
          "raised": "raising", "grew": "growing", "doubled": "doubling", "tripled": "tripling",
          "halved": "halving", "minimized": "minimizing", "minimised": "minimising",
          "streamlined": "streamlining", "enabled": "enabling"}


@lru_cache(maxsize=1)
def _nlp():
    try:
        from .taxonomy.match import preload_torch
        preload_torch()
        import spacy
        return spacy.load("en_core_web_sm", disable=["ner", "lemmatizer"])
    except Exception:
        return None


def tighten(text: str) -> str:
    """Return the tightened sentence, or the original text if there is nothing to tighten."""
    nlp = _nlp()
    if nlp is None:
        return text
    doc = nlp(text)
    for tok in doc:
        g = GERUND.get(tok.text.lower())
        if not (g and tok.dep_ == "conj" and tok.head.pos_ == "VERB" and tok.i > 0):
            continue
        cc = doc[tok.i - 1]
        if cc.dep_ != "cc" or cc.text.lower() != "and":
            continue
        before = doc[:cc.i].text_with_ws.rstrip(" ,")
        after = doc[tok.i + 1:].text
        g = g.capitalize() if tok.text[0].isupper() else g
        return f"{before}, {g} {after}"
    return text
