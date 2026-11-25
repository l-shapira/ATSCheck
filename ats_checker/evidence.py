"""faiss-backed evidence index: retrieve the resume statements that best support a claim or
requirement, and detect near-duplicate statements across resume versions."""
from .similarity import embed


class EvidenceIndex:
    def __init__(self, statements: list, sources: list = None):
        import faiss
        self.statements = list(statements)
        self.sources = sources or [""] * len(self.statements)
        self._vecs = embed(self.statements) if self.statements else None
        # width comes from the active model (MiniLM 384, ...), never hard-coded
        self.index = faiss.IndexFlatIP(self._vecs.shape[1] if self.statements else 1)
        if self.statements:
            self.index.add(self._vecs)

    def search(self, query: str, k: int = 3) -> list:
        """[(statement, source, cosine)] best first."""
        if not self.statements:
            return []
        scores, ids = self.index.search(embed([query]), min(k, len(self.statements)))
        return [(self.statements[i], self.sources[i], float(s)) for s, i in zip(scores[0], ids[0]) if i >= 0]

    def near_duplicates(self, threshold: float = 0.9) -> list:
        """[(i, j, cosine)] statement pairs that say the same thing."""
        if len(self.statements) < 2:
            return []
        scores, ids = self.index.search(self._vecs, min(5, len(self.statements)))
        pairs = set()
        for i, (row_s, row_i) in enumerate(zip(scores, ids)):
            for s, j in zip(row_s, row_i):
                if j > i and s >= threshold:
                    pairs.add((i, int(j), float(s)))
        return sorted(pairs)
