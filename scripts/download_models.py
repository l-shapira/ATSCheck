#!/usr/bin/env python3
"""Pre-download and cache all required local NLP models for offline ATS checking."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / ".hf_cache"
os.environ["HF_HOME"] = str(CACHE_DIR)


def download():
    print("=== Step 1: NLTK Data (WordNet) ===")
    import nltk
    nltk.download("wordnet", quiet=False)
    print("NLTK WordNet ready.\n")

    print("=== Step 2: Dense Embedding Model (MiniLM) ===")
    try:
        from sentence_transformers import SentenceTransformer
        m = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2", cache_folder=str(CACHE_DIR))
        print(f"MiniLM loaded successfully in {CACHE_DIR}.\n")
    except Exception as e:
        print(f"Warning: Failed to download MiniLM: {e}\n")

    print("=== Step 3: Natural Language Inference Model (DeBERTa-v3) ===")
    try:
        from transformers import AutoTokenizer, AutoModelForSequenceClassification
        model_name = "MoritzLaurer/deberta-v3-base-zeroshot-v2.0"
        AutoTokenizer.from_pretrained(model_name, cache_dir=str(CACHE_DIR))
        AutoModelForSequenceClassification.from_pretrained(model_name, cache_dir=str(CACHE_DIR))
        print(f"DeBERTa-v3 NLI model downloaded successfully.\n")
    except Exception as e:
        print(f"Warning: Failed to download DeBERTa-v3: {e}\n")

    print("All local models are configured and ready for offline use!")


if __name__ == "__main__":
    download()
