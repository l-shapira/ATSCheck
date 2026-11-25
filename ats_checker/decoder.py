"""Quality -> experience decoder.

A posting asks for QUALITIES ("questions established processes", "AI-first"). A resume proves them with EXAMPLES. Keyword
signals can only find examples that happen to share words with the quality, so each tag may also carry `claims`: the quality
decoded into concrete experience statements in problem -> solution -> outcome form ("The candidate replaced a manual task with
an AI-based workflow."). A natural-language-inference model then asks, for every resume line, "does this line entail the claim?"
and the best-supporting line is reported as the example.

Model: MoritzLaurer/deberta-v3-base-zeroshot-v2.0 (entailment vs not_entailment, CPU, ~380 MB, local cache).
Calibration observed on the best-fit resume: unrelated control claim 0.00 on every line; genuine examples 0.90-0.99;
vague/contrastive wording ("rather than bolted on") collapsed to 0.00, which is why claims must be concrete experience.
"""
from __future__ import annotations
import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("HF_HOME", str(_ROOT / ".hf_cache"))
NLI = os.environ.get("ATS_NLI_MODEL", "MoritzLaurer/deberta-v3-base-zeroshot-v2.0")
ENABLED = os.environ.get("ATS_NLI", "1") != "0"
THRESH = float(os.environ.get("ATS_NLI_THRESH", "0.80"))     # entailment probability that counts as an example
CACHE_PATH = os.environ.get("ATS_NLI_CACHE", str(_ROOT / ".nli_cache.json"))     # readable export; also the legacy flat cache
DB_PATH = os.environ.get("ATS_NLI_DB", str(_ROOT / ".nli_cache.sqlite"))          # the lookup table


ONNX_PATH = os.environ.get("ATS_NLI_ONNX", str(_ROOT / ".hf_cache" / "onnx" / "deberta-nli" / "model.onnx"))  # exported from the cached weights
BACKEND = os.environ.get("ATS_NLI_BACKEND", "onnx" if os.path.isfile(ONNX_PATH) else "torch")
THREADS = int(os.environ.get("ATS_NLI_THREADS", "0"))        # 0 = onnxruntime default (all cores)
MODEL_TAG = NLI + ("|onnx" if BACKEND == "onnx" else "")      # stored with every row so backends stay distinguishable


@lru_cache(maxsize=1)
def _model():
    """Returns a function (premises, claims) -> entailment probabilities. ONNX Runtime by default (~5x faster than torch on CPU,
    max probability difference 0.002 on a 24-pair parity check); torch is the fallback."""
    if BACKEND == "onnx":
        import numpy as np
        import onnxruntime as ort
        from transformers import AutoTokenizer
        tok = AutoTokenizer.from_pretrained(os.path.dirname(ONNX_PATH))
        so = ort.SessionOptions()
        if THREADS:
            so.intra_op_num_threads = THREADS
        so.log_severity_level = 3
        sess = ort.InferenceSession(ONNX_PATH, so, providers=["CPUExecutionProvider"])

        def run(prem, claim):
            e = tok(prem, claim, return_tensors="np", padding=True, truncation=True, max_length=256)
            lg = sess.run(None, {"input_ids": e["input_ids"].astype("int64"),
                                 "attention_mask": e["attention_mask"].astype("int64")})[0]
            x = np.exp(lg - lg.max(-1, keepdims=True))
            return (x / x.sum(-1, keepdims=True))[:, 0].tolist()       # index 0 = entailment (id2label of this model)
        return run
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer
    tok = AutoTokenizer.from_pretrained(NLI)
    m = AutoModelForSequenceClassification.from_pretrained(NLI).eval()
    ent = next(i for i, l in m.config.id2label.items() if l.lower().startswith("entail"))

    def run(prem, claim):
        enc = tok(prem, claim, return_tensors="pt", padding=True, truncation=True, max_length=256)
        with torch.no_grad():
            return torch.softmax(m(**enc).logits, -1)[:, int(ent)].tolist()
    return run


@lru_cache(maxsize=1)
def _db():
    """SQLite lookup of every (resume line, claim) already judged. Rows always keep the line and claim text, never a bare hash."""
    import sqlite3
    db = sqlite3.connect(DB_PATH)
    db.execute("CREATE TABLE IF NOT EXISTS nli (key TEXT PRIMARY KEY, model TEXT, premise TEXT NOT NULL, claim TEXT NOT NULL, p REAL)")
    return db


def _key(premise: str, claim: str) -> str:
    return hashlib.sha1((NLI + chr(0) + premise + chr(0) + claim).encode("utf-8")).hexdigest()


def export_json(path: str = None) -> str:
    """Readable snapshot of the lookup table (premise, claim, probability) for audit and reuse."""
    path = path or CACHE_PATH
    rows = _db().execute("SELECT model, premise, claim, p FROM nli ORDER BY claim, p DESC").fetchall()
    json.dump([{"model": m, "line": pr, "claim": c, "p": p} for m, pr, c, p in rows],
              open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return path


def entail(pairs: list) -> list:
    """Entailment probability for each (premise, claim). Known pairs come from SQLite; only new ones run the model."""
    db = _db()
    keys = [_key(p, h) for p, h in pairs]
    got = {}
    for s in range(0, len(keys), 500):
        part = keys[s:s + 500]
        got.update(db.execute(f"SELECT key, p FROM nli WHERE key IN ({','.join('?' * len(part))})", part).fetchall())
    need = [(i, p, h) for i, (p, h) in enumerate(pairs) if keys[i] not in got]
    if need:
        run = _model()
        for s in range(0, len(need), 32):
            chunk = need[s:s + 32]
            pr = run([p for _, p, _ in chunk], [h for _, _, h in chunk])
            rows = [(keys[i], MODEL_TAG, p, h, round(float(v), 4)) for (i, p, h), v in zip(chunk, pr)]
            db.executemany("INSERT OR REPLACE INTO nli (key, model, premise, claim, p) VALUES (?, ?, ?, ?, ?)", rows)
            db.commit()
            got.update({r[0]: r[4] for r in rows})
        export_json()
    return [got[k] for k in keys]


def best_example(claims: list, lines: list):
    """(probability, line, claim) of the line that best supports any claim, or None when disabled or nothing to test."""
    if not ENABLED or not claims or not lines:
        return None
    pairs = [(ln, cl) for cl in claims for ln in lines]
    pr = entail(pairs)
    i = max(range(len(pr)), key=pr.__getitem__)
    return pr[i], pairs[i][0], pairs[i][1]
