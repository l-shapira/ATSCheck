#!/usr/bin/env python3
"""
srl_pso_extractor.py

Run an AllenNLP SRL predictor over input text and produce PSO extractions.

Usage:
  python srl_pso_extractor.py --infile bullets.txt --outfile pso.jsonl

Requirements:
  pip install allennlp allennlp-models
  (Use Python 3.8 or 3.9 for best compatibility.)
"""
import argparse, json, re
from collections import defaultdict
from allennlp.predictors.predictor import Predictor
import allennlp_models.tagging  # registers SRL model

NUM_RE = re.compile(r"\d+(\.\d+)?%?|\bpercent\b|\bx?%|\b\d+[kKmM]\b", re.I)

# model URL (AllenNLP public SRL model)
SRL_MODEL_URL = "https://storage.googleapis.com/allennlp-public-models/structured-prediction-srl-bert.2020.12.15.tar.gz"

def load_predictor(model_url=SRL_MODEL_URL):
    print("Loading SRL model (may take a moment)...")
    pred = Predictor.from_path(model_url)
    print("Model loaded.")
    return pred

def sentences_from_text(text):
    # simple split on newlines or sentence punctuation; feed bullet-level lines instead if available
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if not line: 
            continue
        # if line is long with multiple sentences, split on punctuation but keep short
        parts = re.split(r'(?<=[\.\!\?])\s+', line)
        lines.extend([p.strip() for p in parts if p.strip()])
    return lines

def extract_pso_from_srl(srl):
    """
    srl is predictor output for a single sentence.
    Typical keys: 'words' and 'verbs' where each verb has 'verb' and 'description' (BIO tags)
    We'll parse each verb frame into arguments and map to PSO heuristics.
    """
    words = srl["words"]
    pso_list = []
    for verb_frame in srl["verbs"]:
        v = verb_frame["verb"]
        desc = verb_frame["description"]  # human-readable with [ARGX: ...]
        # easier: use tags (if available)
        try:
            tags = verb_frame["tags"]  # BIO-style tags aligned with words
        except Exception:
            # fallback to parsing desc, but tags normally exist
            tags = None
        # build args from BIO tags
        args = defaultdict(list)
        if tags:
            cur_tag = None
            for w, t in zip(words, tags):
                if t == "O":
                    cur_tag = None
                else:
                    if t.startswith("B-"):
                        cur_tag = t[2:]
                        args[cur_tag].append(w)
                    elif t.startswith("I-") and cur_tag is not None:
                        args[cur_tag].append(w)
                    else:
                        # unexpected, treat as O
                        cur_tag = None
            # join tokens
            args = {k: " ".join(v) for k,v in args.items()}
        else:
            # parse description like "[ARG0: X] ... (V) ... [ARG1: Y]"
            for m in re.finditer(r"\[([A-Z0-9\-]+):\s*([^\]]+)\]", desc):
                args[m.group(1)] = m.group(2).strip()

        # Now heuristics: ARG1 often patient/theme; ARG0 often agent; ARGM-MNR/ARGM-CAU/ARGM-RESULT are modifiers
        problem = None
        solution = None
        outcome = None

        # If verb is reduction/improvement verb, treat ARG1 as problem and ARGM-... as method/outcome
        lower_v = v.lower()
        improvement_verbs = {"reduce","cut","decrease","lower","improve","optimize","minimize","eliminate","save"}
        if lower_v in improvement_verbs:
            problem = args.get("ARG1") or args.get("ARG2") or args.get("ARG0")
            # method often in ARGM-MNR or ARGM-CAU or ARG2 if used as 'by X' in many resumes
            solution = args.get("ARGM-MNR") or args.get("ARGM-CAU") or args.get("ARG2")
            # check for numeric in any arg: that's outcome
            for k, text in args.items():
                if NUM_RE.search(text):
                    outcome = text
                    break
            # if no numeric, try ARGM-RESULT
            if not outcome:
                outcome = args.get("ARGM-RESULT")
        else:
            # general-case heuristics
            # 1) Problem candidates: ARG1 when paired with verbs like 'identify','diagnose','detect','observe'
            diagnostic_verbs = {"identify","diagnose","detect","observe","find","notice"}
            if lower_v in diagnostic_verbs:
                problem = args.get("ARG1") or args.get("ARG0")
                solution = args.get("ARGM-MNR") or args.get("ARGM-PRP") or args.get("ARGM-CAU")
            else:
                # 2) If sentence contains 'by <method>' (AROUND 'by' token) pick that as solution
                if any(k.startswith("ARGM-") and "by" in (args.get(k,"").lower()) for k in args):
                    # choose the argm containing 'by'
                    for k, txt in args.items():
                        if "by " in txt.lower():
                            solution = txt
                            break
                # 3) fallback: ARG0/ARG1 mapping
                solution = solution or args.get("ARG0") or args.get("ARGM-MNR")
                problem = problem or args.get("ARG1") or args.get("ARG2")
                # outcome is numeric or ARGM-RESULT
                for k, text in args.items():
                    if NUM_RE.search(text):
                        outcome = text
                        break
                if not outcome:
                    outcome = args.get("ARGM-RESULT")

        # pack if anything found
        if any((problem, solution, outcome)):
            pso_list.append({
                "predicate": v,
                "args": args,
                "problem": problem,
                "solution": solution,
                "outcome": outcome,
                "full_sentence": " ".join(words)
            })
    return pso_list

def process_lines(predictor, lines):
    for sent in lines:
        out = predictor.predict(sentence=sent)
        pso = extract_pso_from_srl(out)
        for item in pso:
            yield item

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--infile", required=True, help="Input text file (one bullet or paragraph per line)")
    ap.add_argument("--outfile", required=True, help="Output JSONL with PSO extractions")
    ap.add_argument("--model", default=SRL_MODEL_URL, help="AllenNLP SRL model URL or local path")
    args = ap.parse_args()

    predictor = load_predictor(args.model)
    with open(args.infile, "r", encoding="utf8") as fh, open(args.outfile, "w", encoding="utf8") as outfh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            # split into sentences heuristically
            sents = sentences_from_text(line)
            for item in process_lines(predictor, sents):
                outfh.write(json.dumps(item, ensure_ascii=False) + "\n")

if __name__ == "__main__":
    main()