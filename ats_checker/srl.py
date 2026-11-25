"""PropBank semantic role labelling without AllenNLP (CPU, plain transformers).

Two backends, both loaded from local files:
  allen  - the archived AllenNLP model structured-prediction-srl-bert.2020.12.15 (Apache-2.0, bert-base-uncased,
           trained on CoNLL-2012 / OntoNotes 5.0, the model CLAUDE.md names). Verb marker rides in token_type_ids,
           labels are read at each word's first word-piece, decoding is BIO-constrained Viterbi (as AllenNLP does).
           Files: E:\\resumes\\srl\\allennlp\\{weights.th, vocabulary\\labels.txt}
  local  - best_srl_Sep_29.ckpt, a BERT-base-cased + BiLSTM head rebuilt from tensor shapes. Quality unmeasured.
`ATS_SRL_BACKEND` selects (default allen).
"""
from __future__ import annotations
import os
from functools import lru_cache
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("HF_HOME", str(_ROOT / ".hf_cache"))
BACKEND = os.environ.get("ATS_SRL_BACKEND", "allen")
ALLEN_DIR = os.environ.get("ATS_SRL_ALLEN", str(_ROOT / "srl" / "allennlp"))
LOCAL_CKPT = os.environ.get("ATS_SRL_CKPT", str(_ROOT / "srl" / "best_srl_Sep_29.ckpt"))
MAXD = 128


# ----------------------------------------------------------------------------- allen backend
@lru_cache(maxsize=1)
def _load_allen():
    import torch
    from transformers import AutoConfig, AutoModel, AutoTokenizer

    labels = [l.rstrip("\n") for l in open(os.path.join(ALLEN_DIR, "vocabulary", "labels.txt"), encoding="utf8")]
    labels = [l for l in labels if l]
    sd = torch.load(os.path.join(ALLEN_DIR, "weights.th"), map_location="cpu", weights_only=True)
    bert = AutoModel.from_config(AutoConfig.from_pretrained("bert-base-uncased"))
    bsd = {k[len("bert_model."):]: v for k, v in sd.items() if k.startswith("bert_model.")}
    miss, unexp = bert.load_state_dict(bsd, strict=False)
    miss = [m for m in miss if "position_ids" not in m]
    if miss:
        raise RuntimeError(f"AllenNLP weights mismatch: {miss[:4]}")
    proj = torch.nn.Linear(768, len(labels))
    proj.weight.data, proj.bias.data = sd["tag_projection_layer.weight"], sd["tag_projection_layer.bias"]
    bert.eval(); proj.eval()
    return bert, proj, AutoTokenizer.from_pretrained("bert-base-uncased"), labels


def _viterbi(logp, labels):
    """BIO-constrained decoding: I-X may only follow B-X / I-X."""
    import numpy as np
    n, k = logp.shape
    ok = np.ones((k, k), bool)
    for j, lj in enumerate(labels):
        if lj.startswith("I-"):
            for i, li in enumerate(labels):
                ok[i, j] = li[2:] == lj[2:] and li[:1] in "BI"
    start = np.array([not l.startswith("I-") for l in labels])
    trans = np.where(ok, 0.0, -1e9)
    score = np.where(start, logp[0], -1e9); back = np.zeros((n, k), int)
    for t in range(1, n):
        cand = score[:, None] + trans
        back[t] = cand.argmax(0)
        score = cand.max(0) + logp[t]
    path = [int(score.argmax())]
    for t in range(n - 1, 0, -1):
        path.append(int(back[t][path[-1]]))
    return path[::-1]


def _label_allen(words, pred_index):
    import torch
    bert, proj, tok, labels = _load_allen()
    pieces, first, ind = ["[CLS]"], [], [0]
    for i, w in enumerate(words):
        wp = tok.tokenize(w.lower()) or ["[UNK]"]
        first.append(len(pieces))
        pieces += wp
        ind += [1 if i == pred_index else 0] * len(wp)
    pieces.append("[SEP]"); ind.append(0)
    ids = torch.tensor([tok.convert_tokens_to_ids(pieces)])
    with torch.no_grad():
        h = bert(input_ids=ids, token_type_ids=torch.tensor([ind]),
                 attention_mask=torch.ones_like(ids)).last_hidden_state
        logp = torch.log_softmax(proj(h)[0], -1)[first].numpy()
    return [labels[i] for i in _viterbi(logp, labels)]


# ----------------------------------------------------------------------------- local backend
@lru_cache(maxsize=1)
def _load_local():
    import torch
    from torch import nn
    from transformers import AutoConfig, AutoModel, AutoTokenizer

    ck = torch.load(LOCAL_CKPT, map_location="cpu", weights_only=True)
    hp, label2id = ck["hparams"], ck["label2id"]
    id2label = {v: k for k, v in label2id.items()}

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.bert = AutoModel.from_config(AutoConfig.from_pretrained("bert-base-cased"))
            self.indicator_emb = nn.Embedding(2, hp["indicator_dim"])
            self.pos_emb = nn.Embedding(2 * MAXD + 1, hp["pos_dim"])
            self.bilstm = nn.LSTM(768 + hp["indicator_dim"] + hp["pos_dim"], hp["lstm_hidden"] // 2,
                                  batch_first=True, bidirectional=True)
            self.classifier = nn.Sequential(nn.Linear(2 * hp["lstm_hidden"], hp["mlp_hidden"]), nn.ReLU(),
                                            nn.Dropout(0.0), nn.Linear(hp["mlp_hidden"], hp["num_labels"]))

        def forward(self, ids, mask, ind, dist, p):
            h = self.bert(input_ids=ids, attention_mask=mask).last_hidden_state
            o, _ = self.bilstm(torch.cat([h, self.indicator_emb(ind), self.pos_emb(dist)], -1))
            return self.classifier(torch.cat([o, o[:, p].unsqueeze(1).expand_as(o)], -1))

    net = Net()
    miss, unexp = net.load_state_dict(ck["state_dict"], strict=False)
    if [m for m in miss if "position_ids" not in m] or unexp:
        raise RuntimeError("local SRL checkpoint mismatch")
    net.eval()
    return net, AutoTokenizer.from_pretrained("bert-base-cased"), id2label


def _label_local(words, pred_index):
    import torch
    net, tok, id2label = _load_local()
    enc = tok(words, is_split_into_words=True, return_tensors="pt", truncation=True, max_length=256)
    wid = enc.word_ids(0)
    first = {}
    for i, w in enumerate(wid):
        if w is not None and w not in first:
            first[w] = i
    p = first[pred_index]
    ind = torch.tensor([[1 if w == pred_index else 0 for w in wid]])
    dist = ((torch.arange(len(wid)) - p).clamp(-MAXD, MAXD) + MAXD).unsqueeze(0)
    with torch.no_grad():
        lg = net(enc["input_ids"], enc["attention_mask"], ind, dist, p)
    ids = lg[0].argmax(-1).tolist()
    return [id2label[ids[first[w]]] for w in range(len(words))]


# ----------------------------------------------------------------------------- public API
def label(words: list[str], pred_index: int, backend: str | None = None) -> list[str]:
    """BIO PropBank tags for `words` with the predicate at `pred_index`."""
    return (_label_local if (backend or BACKEND) == "local" else _label_allen)(words, pred_index)


def spans(words: list[str], tags: list[str]) -> dict[str, str]:
    out: dict[str, list[str]] = {}
    cur = None
    for w, t in zip(words, tags):
        if t == "O":
            cur = None
        elif t.startswith("B-"):
            cur = t[2:]; out.setdefault(cur, []).append(w)
        elif t.startswith("I-") and cur == t[2:]:
            out[cur].append(w)
        else:
            cur = None
    return {k: " ".join(v) for k, v in out.items()}


# ----------------------------------------------------------------------------- resume-bullet view
import re as _re
from functools import lru_cache as _lru

_TOK = _re.compile(r"[~$]?\d[\d,]*\d(?:\.\d+)?[%+kKmMbBxX]*|[A-Za-z0-9%$~'\-\.\+/&]+(?<!\.)|[,;()]")
_BY_GER = _re.compile(r"\bby\s+([a-z][a-z-]*ing)\b", _re.I)
MAX_WORDS = 70          # AllenNLP was trained on sentences; very long bullets degrade, so we skip them


@_lru(maxsize=4096)
def roles(bullet: str) -> dict:
    """Roles of a bullet's opening verb, with guards so SRL can only ADD evidence, never invent it.

    Returns {} (no opinion) unless the bullet's first word is the predicate and the parse is usable.
      pred    opening verb (lower-case)
      thing   what the verb acted on (ARG1)        - for 'Cut X ...', X is the thing reduced
      method  'by <gerund> ...' clause (ARGM-MNR/PRP, else carved out of ARG1/ARG2 by a literal 'by <gerund>')
      amount  ARG2/ARG4/ARGM-EXT text that contains a number or 'to <quantity>'
    A span is kept only if it is a verbatim slice of the bullet. Single-token and empty spans are dropped.
    """
    words = _TOK.findall(bullet.strip().lstrip("-\u2022 ").strip())
    if len(words) < 4 or len(words) > MAX_WORDS or not words[0][:1].isalpha():
        return {}
    w = ["I", words[0].lower()] + words[1:]          # resume bullets drop the subject; restore it
    sp = spans(w, label(w, 1))
    if "V" not in sp:
        return {}
    text = " ".join(words[1:])
    out = {"pred": words[0].lower()}

    def keep(s):
        s = (s or "").strip()
        return s if len(s.split()) >= 2 and s.replace(" ,", ",") in text.replace(" ,", ",") else ""

    thing = sp.get("ARG1", "")
    method = sp.get("ARGM-MNR") or sp.get("ARGM-PRP") or ""
    for key in ("ARG1", "ARG2", "ARG3"):             # the model sometimes folds the method into an argument
        m = _BY_GER.search(sp.get(key, ""))
        if m and not method:
            span = sp[key]
            method = span[m.start():]
            if key == "ARG1":
                thing = span[:m.start()].strip()
    out["thing"] = keep(thing)
    out["method"] = keep(method) if _BY_GER.search(method) or sp.get("ARGM-MNR") or sp.get("ARGM-PRP") else ""
    amt = next((sp[k] for k in ("ARG2", "ARG4", "ARGM-EXT", "ARG3") if k in sp and
                (_re.search(r"\d", sp[k]) or _re.match(r"to\s", sp[k]))), "")
    # an amount is a short quantity ("to one-tenth of baseline", "by 35%"), never a whole clause
    out["amount"] = keep(amt) if amt and len(amt.split()) <= 8 and not _BY_GER.search(amt) else ""
    return out
