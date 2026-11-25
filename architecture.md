# Architecture: ATS checker

The system answers one question: does this resume show, with evidence, what this posting asks for, and is the file one an ATS can read? It scores a resume against a posting, explains every score, and renders the final DOCX and PDF. It never writes resume claims by itself.

Code lives in `E:\resumes\ats_checker\`. The word lists and the reviewed evidence layer live separately in `E:\pso\`.

## Pipeline

```
resume (.txt master)                         posting (.txt) + tag map (.tags.json)
        |                                              |
   parse.py  ->  sections, bullets, header             |  scoring.py: jd_body, jd_themes, jd_title
        |                                              |
        +--------------- scoring.py -------------------+
               |       |        |        |        |
               K       S        P        E        F
          exact    concept    problem-  evidence  format
          keywords  map      solution-  (numbers, hygiene
                              outcome   tools,
                                        scope,
                                        time)
               \       |        |        |        /
                Final = 100 * (0.25K + 0.25S + 0.20P + 0.20E + 0.10F)
                                   |
                  cli.py report + fixes.py (point-estimated fixes)
                                   |
                  render.py: master .txt -> DOCX (python-docx) -> PDF (Word COM)
                                   |
                  gates G1-G10 (render.py) + searchable.py (G9)
```

Targets: K at least .95, S .90, P .90, E .85, F .95. The target of about 80-85 overall is the user's. Sources say above 90 reads as stuffing.

## The five scores

**K, keywords (`scoring.py`, `canon.py`, `taxonomy/`).** Posting keywords come from the hand ontology in `data\ontology.json` plus every concept the public skill taxonomy finds in the posting (see below). A keyword counts when the resume uses the posting's exact wording, or when it names the same taxonomy concept (alias: k8s for Kubernetes) or a narrower one (SOC 2 for regulatory compliance, never the reverse). Taxonomy credits are listed separately because a recruiter's exact-wording search would still miss them; typo variants remain near-misses and are not counted. Pooled "some of these tools" lists use any-of coverage. The posting's role title counts here.

**S, semantic fit (`concepts.py`, `decoder.py`, `similarity.py`).** S is the concept map score, not prose similarity. Prose similarity (EmbeddingGemma plus MiniLM, late fusion) is kept for reference only, because it cannot connect a quality such as "questions established process" to a fact such as a founding story. See the next section.

**P, problem-solution-outcome (`pso.py`).** Per bullet, the fraction of problem, solution and outcome present. Regexes run first. `srl.py` and the lexicons then add credit only, never remove it.

**E, evidence (`pso.py`).** Per bullet: 0.4 for a metric, 0.2 for a named tool, 0.2 for scope, 0.2 for a timeframe, minus 0.1 per vague word, averaged over bullets. Standard names (SHA-256, RFC 3161, ISO 27001, GPT-4o) are stripped first so they are not read as numbers.

**F, format (`parse.py`, `scoring.py`).** Machine-readable layout, headline length, header block, no tables or images.

## Concept map and the evidence stack (how S is built)

`postings\<posting>.tags.json` holds each posting requirement as a short tag (three words or less). Each tag has a kind: skill needs evidence, trait is credited when evidenced and never penalised, tool is pooled breadth.

A tag is covered by any of three independent sources. They never overwrite each other, and the report shows which ones fired.

| Source | What it is | Report label |
|---|---|---|
| Keyword signals | wording in the tag file (`signals`, `all_of`, `implied_by`) | `keyword` |
| Decoded claims | the quality rewritten as concrete experience statements, judged by an NLI model | `example` |
| Reviewed evidence layer | rules the user accepted from mined candidates | `layer` |

Combined labels read for example `keyword+layer` or `both+layer` (keyword plus example).

**Decoder (`decoder.py`).** Each tag's `claims` are experience statements in problem, solution, outcome form, for example "The candidate replaced a manual task with an AI-based workflow." The NLI model (`MoritzLaurer/deberta-v3-base-zeroshot-v2.0`) returns an entailment probability for every resume line against each claim. A probability of 0.80 or more counts as an example. Abstract or contrastive claims ("built around AI rather than bolted on") score near zero, which is why claims must be concrete. It runs on ONNX Runtime by default (about 5x faster than torch on CPU, probabilities within 0.002); torch is the fallback. Every verdict is stored with its line and claim in SQLite, so a repeat scan is a lookup.

**Evidence layer (`E:\pso\mine_evidence.py`).** A separate tool with its own store, `E:\pso\evidence\`. It reads the NLI verdicts and proposes evidence words and phrases per quality. Nothing is used until the user accepts it:

```
propose  ->  candidates.tsv  ->  review / edit decision column  ->  accept  ->  accepted.json
                                                  add (reviewer-written phrase or regex) ----^
```

The checker calls only the layer's `lookup()`, through `concepts._evidence_layer()`. It never reads or writes the layer's files, and it behaves as before if the layer is absent. Every accept, reject and add is logged with reviewer and time in `decisions.jsonl`.

## PSO detection (P and E)

1. **Regex pass.** Problem words, solution verbs, a "by <gerund>" method clause, outcome verbs with a number, qualitative outcomes ("in minutes", "restoring"), and a problem-opener frame ("Removed X by building Y").
2. **SRL pass** (`srl.py`). Runs only for a part the regexes missed, and only on the bullet's opening verb. The model is the archived AllenNLP SRL (bert-base-uncased, OntoNotes 5.0), loaded with plain transformers and BIO-constrained decoding, no AllenNLP. A second backend loads the user's own checkpoint. It returns the verb, the thing acted on, the method (by <gerund> clause, carved out of the object when the model folds it in) and a short amount. Guards: bullets over 70 words are skipped, spans must be verbatim slices of the bullet, and an amount must be a short quantity.
3. **Lexicon pass.** The thing acted on counts as the problem if it contains a problem-lexicon word, or if the verb is an outcome verb (cut, lower, raise) with a method. The outcome verb with an explicit amount counts as an outcome.

Lexicons (`E:\pso\lexicons\`) are built by `E:\pso\build_lexicons.py` from WordNet senses, not from definition text. A word is kept only if its sense is close in meaning to a plain description of the category, it is one of the word's two commonest senses, and it belongs to one category. Every word has a `.why.tsv` line naming its seed and sense, and a gold check must pass.

## Rendering and gates

`render.py` builds the DOCX from the master text with python-docx, then exports the PDF through Microsoft Word (COM). The spec is in `docs\pdf_output_plan.md`: US Letter, 0.5 inch margins, Calibri 11, name 20 pt, headings 14 pt bold caps, bullets as a literal "•" and tab with a hanging indent, nothing in the header or footer.

| Gate | Checks |
|---|---|
| G1 | PDF and DOCX text matches the master |
| G2 | text layer on every page, no images |
| G3 | section order preserved |
| G4 | one approved font family, at least 10 pt |
| G5 | margins at least 0.45 in, at most 2 pages |
| G6 | text hygiene (no stray characters) |
| G7 | the PDF's score is not lower than the master's |
| G9 | searchable: real Unicode map, no spaced letters, clean extraction |
| G10 | name, headline and contact each on one line |

`searchable.py` classifies a PDF as native text, OCR layer or image-only. It can add an invisible text layer with Tesseract on an embedded TrueType font, ported from the C# design in `E:\claude\litex\Services\Ocr`.

## Skill taxonomy (`taxonomy/`)

Parser-based ATS map postings and resumes to skill IDs in a large taxonomy rather than matching words. `taxonomy build`
merges free public sources into `data\taxonomy.sqlite` (rebuild quarterly; each source refreshes on its own):

| Source | Adds | Access |
|---|---|---|
| O*NET (US DOL) | software products under 152 categories, hot technologies, knowledge/skills/work styles, 54k job titles | quarterly zip, CC BY 4.0 |
| ESCO (EU) | ~13.5k skills for all occupations, alt labels, skill hierarchy, essential/optional occupation links | public API |
| Stack Exchange | technical tags and community tag synonyms from 24 technical and professional sites | public API (set `SE_API_KEY` for more than 2,500 items per list) |
| NIST NICE | cybersecurity knowledge and skill statements, competency areas, work roles | JSON download |
| BLS OOH | duties, licenses, certifications per occupation | manual browser download (bls.gov blocks scripts) |
| CareerOneStop | certifications and licenses | needs free API credentials |
| approved | owner-approved new terms and missing broader links | `taxonomy_sources\approved\approved.json` |

Matching (`taxonomy/match.py`) is a longest-first lookup of normalized n-grams against all aliases. Ambiguity rules use
word frequency (wordfreq Zipf): a one-word alias that is a very common English word is not a mention; acronym aliases
must be written in capitals; a product name the taxonomy capitalizes ("React") is the English word when written in
lowercase. Satisfaction follows broader links upward two levels from the resume concept. `taxonomy unknown POSTING`
lists posting terms no source knows (public taxonomies lag the market) with Wikidata suggestions; nothing is added
without the owner's approval. `benchcompare` compares our keyword verdicts with an external checker's saved list.

## Other modules

| Module | Role |
|---|---|
| `parse.py` | text and PDF extraction (pdfplumber), sectioning, job headers, bullets |
| `canon.py` | ontology canonicalization for scoring only; original text always kept |
| `atomize.py`, `tighten.py` | split compound bullets conservatively; tie outcome verbs to the action |
| `copycheck.py` | detect verbatim copying of posting text |
| `rewrite.py` | rewrite guidance; missing numbers become placeholders the candidate confirms |
| `merge.py` | pick best-fit bullets across several resume files |
| `fixes.py` | prioritised fixes with point estimates |
| `evidence.py` | faiss index of resume statements for claim retrieval and duplicate detection |
| `ocr.py`, `env.py` | Tesseract lookup; `.env` loading |
| `benchcompare.py` | keyword verdicts vs an external ATS checker's saved missing-keyword list |
| `cli.py` | commands: `scan`, `merge`, `searchable`, `render`, `bestfit`, `taxonomy`, `benchcompare` |

## Where data lives

| Item | Path |
|---|---|
| Master resume text | `output\Leeor_Shapira_Accenture_Song_BestFit.txt` |
| Final DOCX and PDF | `output\` |
| Posting and tag map | `postings\Accenture1.txt`, `postings\Accenture1.tags.json` |
| NLI verdict lookup | `.nli_cache.sqlite` (readable export `.nli_cache.json`) |
| Skill taxonomy | `ats_checker\data\taxonomy.sqlite`; downloads in `taxonomy_sources\` |
| Models | `.hf_cache\` (Gemma in `.hf_cache\gemma`, ONNX judge in `.hf_cache\onnx\deberta-nli`), `srl\allennlp` |
| Lexicons and evidence layer | `E:\pso\lexicons\`, `E:\pso\evidence\` |

## Design rules

- Every layer is additive and can be turned off: `ATS_SRL=0`, `ATS_NLI=0`, `ATS_EVIDENCE=0`, `ATS_NLI_BACKEND=torch`.
- Nothing is merged across stores. The checker, the lexicons and the evidence layer each keep their own data, and the checker only reads their outputs.
- Nothing becomes evidence without a human decision. Mined rules wait for review, and the user's edits are logged.
- Every credit points to the resume line behind it, so any score can be audited.
- The system reports gaps. It does not invent claims; a missing number becomes a placeholder, never a guess.
