"""SQLite store for the merged taxonomy. One row set per source, so each source can be rebuilt on its own."""
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "taxonomy.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS concept(
    id TEXT PRIMARY KEY, label TEXT NOT NULL, type TEXT NOT NULL, source TEXT NOT NULL,
    hot INTEGER DEFAULT 0, descr TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS alias(
    norm TEXT NOT NULL, concept_id TEXT NOT NULL, surface TEXT NOT NULL, source TEXT NOT NULL, kind TEXT NOT NULL,
    PRIMARY KEY(norm, concept_id));
CREATE INDEX IF NOT EXISTS alias_norm ON alias(norm);
CREATE TABLE IF NOT EXISTS broader(child TEXT NOT NULL, parent TEXT NOT NULL, source TEXT NOT NULL,
    PRIMARY KEY(child, parent));
CREATE INDEX IF NOT EXISTS broader_parent ON broader(parent);
CREATE TABLE IF NOT EXISTS related(a TEXT NOT NULL, b TEXT NOT NULL, weight REAL, source TEXT NOT NULL,
    PRIMARY KEY(a, b, source));
CREATE TABLE IF NOT EXISTS occupation_link(concept_id TEXT NOT NULL, occupation TEXT NOT NULL, importance TEXT,
    source TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS occupation_ads(occupation TEXT NOT NULL, grp TEXT, ads INTEGER NOT NULL,
    source TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta(source TEXT PRIMARY KEY, version TEXT, fetched TEXT, concepts INTEGER,
    aliases INTEGER, license TEXT, url TEXT);
"""


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.is_file():
        gz_path = path.with_name(path.name + ".gz")
        if gz_path.is_file():
            import gzip
            import shutil
            with gzip.open(gz_path, "rb") as f_in, open(path, "wb") as f_out:
                shutil.copyfileobj(f_in, f_out)
    con = sqlite3.connect(path, timeout=120)
    con.executescript(SCHEMA)
    return con


def clear_source(con: sqlite3.Connection, source: str) -> None:
    for t in ("alias", "broader", "related", "occupation_link", "occupation_ads", "concept"):
        con.execute(f"DELETE FROM {t} WHERE source = ?", (source,))
    con.execute("DELETE FROM meta WHERE source = ?", (source,))
