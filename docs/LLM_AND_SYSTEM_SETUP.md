# Machine Learning Models, Architecture & System Setup Guide

This guide explains how machine learning models and applicant tracking system (ATS) algorithms operate within this system, how the software functions with and without local model weights, and how to set up the local environment.

---

## 1. Does the Executable Work Alone?

### The Tiered Architecture (Graceful Fallbacks)
Yes, the executable is engineered to be operational immediately out-of-the-box, but it uses a **two-tier architecture**:

#### Tier 1: Deterministic Engine (Zero Model Downloads Required)
Even without downloading large neural network weights, the executable performs:
- **Exact & Canonical Keyword Scoring (K)**: Powered by the bundled, offline SQLite skill taxonomy (`taxonomy.sqlite.gz`), recognizing over 50,000 skills, aliases, and parent-child hierarchies from O*NET and ESCO.
- **Fact Gate G11 Auditing**: Verifies that every number, percentage, product name, and job title in the resume exists verbatim in your master bullet list.
- **Best-Fit Resume Assembly**: Solves the combinatorial selection problem to pick the highest-scoring combination of master bullets that fit within a 2-page layout budget.
- **TF-IDF Semantic Cosine (S fallback)**: Computes lexical vector similarity between resume content and job descriptions.
- **Rule-Based PSO & Evidence (P & E)**: Audits bullet structure using regex patterns and audited WordNet lemma sets.

#### Tier 2: Deep NLP & NLI Scoring (With Local Models Cached)
When local models are downloaded to the `.hf_cache/` directory:
- **Semantic Fit via Natural Language Inference (NLI)**: Replaces TF-IDF with `DeBERTa-v3`, evaluating whether resume bullets logically entail the job's required experience statements.
- **Dense Phrase Adjacency**: Uses `all-MiniLM-L6-v2` dense vector embeddings to give credit when a candidate describes an experience in equivalent industry phrasing.
- **Semantic Role Labeling (SRL)**: Uses `bert-base-uncased` to parse sentence structures into action verbs, objects acted on, and gerund method clauses.

---

## 2. Models Used & Upstream Licensing

| Model | Checkpoint | Primary Role | Size | License |
|---|---|---|---|---|
| **DeBERTa-v3 Base** | `MoritzLaurer/deberta-v3-base-zeroshot-v2.0` | Zero-shot Natural Language Inference for semantic fit | ~380 MB | MIT License |
| **All-MiniLM-L6-v2** | `sentence-transformers/all-MiniLM-L6-v2` | Dense sentence embeddings for phrase adjacency | ~90 MB | Apache 2.0 |
| **BGE-M3** | `BAAI/bge-m3` | Multi-vector multilingual semantic fit (optional) | ~1.1 GB | MIT License |
| **BERT SRL** | `bert-base-uncased` (OntoNotes 5.0) | PropBank semantic role labeling for action verbs & arguments | ~440 MB | Apache 2.0 |

---

## 3. Why Local Discriminative Models Instead of Generative Chatbots?

1. **Zero Hallucination**: Generative LLMs frequently invent plausible-sounding accomplishments or hallucinate job titles. Discriminative NLI models output strict probability scores (`0.00` to `1.00`), guaranteeing that no fake text is generated.
2. **Complete Data Privacy**: Your employment history, phone numbers, and compensation metrics are processed exclusively in local RAM and CPU. Nothing is transmitted over the internet or logged by third-party APIs.
3. **Reproducibility**: Repeated scans on identical resumes yield identical score distributions.
4. **Cost & Latency**: After initial local caching, local ONNX Runtime execution scores a resume in milliseconds on CPU without API tokens or subscription costs.

---

## 4. Step-by-Step Setup Instructions

### Prerequisites
- Python 3.10+ (if running from source or customizing models).
- Windows 10/11 (for the `.exe` standalone releases).
- Internet connection for the initial one-time model cache download.

### Step 1: Environment Configuration
Copy `.env.example` to `.env`:
```bash
copy .env.example .env
```
The default `.env` settings:
```ini
# Cache directory for Hugging Face weights
HF_HOME=.hf_cache

# Active embedding model
ATS_EMBED_MODELS=minilm

# NLI engine settings (onnx is recommended for fast CPU inference)
ATS_NLI=1
ATS_NLI_BACKEND=onnx
ATS_NLI_THRESH=0.80

# SRL engine settings
ATS_SRL=1
ATS_SRL_BACKEND=allen
```

### Step 2: One-Click Model Download
Run the automated pre-caching script:
```bash
python scripts/download_models.py
```
This script downloads:
1. NLTK `wordnet` corpus.
2. `sentence-transformers/all-MiniLM-L6-v2` dense embedding weights.
3. `MoritzLaurer/deberta-v3-base-zeroshot-v2.0` tokenizer and classification head.

Once completed, the system can run completely offline without an active internet connection.

### Step 3: Running the Application

- **Double-Click GUI**: Run `run_ats_checker.bat` and select Option 1, or launch `dist\ATSChecker.exe`.
- **Interactive Console Wizard**: Run `run_ats_checker.bat` and select Option 2, or execute `python ats_app.py`.
- **Direct CLI**:
  ```bash
  # Scan a folder of resumes against a job description
  ats scan path/to/resume.pdf --jd path/to/posting.txt

  # Generate a best-fit resume from master bullets
  ats bestfit --master sample_master/MASTER_Bullet_List.md --jd path/to/posting.txt --headline "AI Lead" --name MyTailoredResume
  ```
