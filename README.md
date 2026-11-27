# ATS Resume Review & Optimization Engine

An automated, evidence-based applicant tracking system (ATS) verification and resume optimization platform. The system scores candidate resumes against target job postings using deterministic NLP and discriminative language models, guaranteeing verifiable evidence without generative hallucinations or slop.

---

## Key Capabilities

1. **Dual Evaluation Workflows**:
   - **Folder Mode**: Point the system to a folder of existing resumes (`.pdf`, `.docx`, `.txt`) to batch-score and compare candidate fit across all files against a target job posting.
   - **Master Bullets Mode**: Provide a Master Resume Bullets file (`.md`) containing your verified career history. The engine runs a constrained optimization algorithm (`bestfit`) to select the highest-scoring combination of bullets that fit within a 2-page budget, verified against Fact Gate G11.

2. **Five-Dimension Scoring Rubric (100 Points Total)**:
   - **K - Exact & Taxonomy Keywords (25%)**: Canonical skill matching against public ontologies (O*NET, ESCO, NIST NICE, StackExchange). Identifies exact keyword hits, taxonomical synonyms, and missing requirements categorized by importance (*stated*, *structural*, *mentioned*).
   - **S - Semantic Fit & Decoded Claims (25%)**: Evaluates whether resume statements logically entail job requirements using Natural Language Inference (NLI via DeBERTa-v3) rather than shallow keyword stuffing.
   - **P - Problem-Solution-Outcome Structure (20%)**: Audits each bullet for structured impact (problem context, action taken, and measurable outcome) via Semantic Role Labeling (SRL).
   - **E - Quantified Evidence & Metrics (20%)**: Measures data density (metrics, tool names, scope indicators, timeframes) and flags vague filler words.
   - **F - Format & ATS Hygiene (10%)**: Checks layout structure, font consistency, contact headers, and searchability layers.

3. **Fact Gate G11 (Truthfulness Guarantee)**:
   - Verifies that every number, percentage, tool, and role title in a generated or targeted resume traces directly to the candidate source of truth.
   - Flags attribution drift (e.g. claiming direct build work when the master record notes vendor coordination).

---

## Standalone Executable & Quickstart

You can run this application completely independently without an AI agent, Python installation, or command-line experience:

### Option 1: Standalone Windows Executable
- Launch `dist\ATSChecker.exe` for the full graphical interface (GUI).
- Or run `run_ats_checker.bat` to launch either the GUI or the interactive console wizard.

### Option 2: Interactive Console Wizard
Run the interactive wizard from your terminal:
```bash
python ats_app.py
```
The interactive runner prompts you directly:
1. Choose whether to scan a **folder of existing resumes** or provide a **master resume bullets file**.
2. Select or paste your target job description.
3. Automatically computes ATS scores, runs Fact Gate verification, and exports comprehensive audit reports to the `output/` directory.

### Option 3: Graphical User Interface (GUI)
```bash
python ats_checker_gui.py
```
- **Step 1**: Paste job URLs, load a job posting file, or click **Paste text...** to input any job description directly.
- **Step 2**: Click **Add Folder...** to load an entire directory of resumes, or **Select Master Bullets...** to load a master bullet catalog.
- **Actions**: Click **Scan Resumes vs Job**, **Generate Best-Fit from Master**, or **Fact-Gate Audit**.

---

## LLM & NLP Model Architecture

Unlike generative chatbots that risk inventing false qualifications, this engine uses discriminative, local machine learning models:

| Model | Purpose | Upstream Checkpoint | License |
|---|---|---|---|
| **DeBERTa-v3 Base** | Natural Language Inference (NLI) judging whether resume statements entail target job requirements | `MoritzLaurer/deberta-v3-base-zeroshot-v2.0` (ONNX / PyTorch) | MIT License |
| **All-MiniLM-L6-v2** | Dense sentence embeddings for phrase adjacency and semantic coverage | `sentence-transformers/all-MiniLM-L6-v2` | Apache 2.0 |
| **BGE-M3** | Multilingual dense and sparse retrieval (optional backend) | `BAAI/bge-m3` | MIT License |
| **BERT SRL (OntoNotes 5.0)** | Semantic Role Labeling for Problem-Solution-Outcome extraction | `bert-base-uncased` (AllenNLP structured prediction) | Apache 2.0 |

### Local & Private by Design
- All model inference runs locally on CPU via ONNX Runtime or PyTorch.
- Candidate resumes and job descriptions are never transmitted over the internet or sent to external LLM APIs.

---

## Taxonomy Sources & Licensing

The skill ontology integrates validated public data sources:
- **O\*NET 31.0**: U.S. Department of Labor (Creative Commons Attribution 4.0 International).
- **ESCO v1.1**: European Commission (Open reuse under Commission Decision 2011/833/EU).
- **NIST NICE Framework**: National Institute of Standards and Technology (U.S. Government Public Domain).
- **BLS Occupational Outlook Handbook**: U.S. Bureau of Labor Statistics (U.S. Government Public Domain).
- **Stack Exchange Tag Synonyms**: Stack Exchange Inc. (Creative Commons Attribution-ShareAlike 4.0).
- **UNESCO-UNEVOC Global Skills Tracker**: Open Educational Dataset.

### Core Software License
This project is licensed under the **MIT License**. See `LICENSE` for the core software terms and `THIRD_PARTY_LICENSES.md` for upstream model and taxonomy dataset attributions.
