"""Build ats_checker/data/taxonomy.sqlite from free public sources.

    python -m ats_checker taxonomy build [--source onet esco ...] [--raw DIR]

Each source module exposes NAME, LICENSE, URL and load(raw_dir: Path, w: Writer) -> version string. A source that
needs a download it cannot make (no API key, blocked URL) raises SourceUnavailable with instructions; the build
reports it and keeps going with the other sources.
"""
import datetime as _dt
import importlib
from pathlib import Path

from .db import connect, clear_source, DB_PATH
from .text import variants, CASED

# "approved" runs last: its broader links are resolved against the other sources
SOURCES = ["onet", "esco", "stackexchange", "nice", "ooh", "skills_gist", "unesco_gst", "careeronestop", "approved"]
RAW_DEFAULT = Path(__file__).resolve().parents[2] / "taxonomy_sources"


class SourceUnavailable(RuntimeError):
    pass


class Writer:
    """Collects one source's rows; flushed in bulk by build()."""

    def __init__(self, source: str):
        self.source = source
        self.concepts, self.aliases, self.broader, self.related, self.occ = {}, {}, set(), [], []
        self.ads = []

    def concept(self, cid: str, label: str, type_: str, hot: bool = False, descr: str = "",
                aliases=(), vendors: frozenset = frozenset(), title_case: bool = False) -> str:
        """title_case: the source capitalizes every label as a heading ("Leadership", "Critical Thinking"), so a
        capital letter says nothing about the term being a proper name; the alias is stored as a lowercase surface."""
        cid = f"{self.source}:{cid}"
        if cid not in self.concepts:
            self.concepts[cid] = (cid, label, type_, self.source, int(hot), descr[:500])
        elif hot:
            c = self.concepts[cid]
            self.concepts[cid] = c[:4] + (1,) + c[5:]
        for n, k in variants(label, "pref", vendors).items():
            self._alias(n, cid, label.lower() if title_case else label, k)
        for a in aliases:
            for n, k in variants(a, "alt", vendors).items():
                self._alias(n, cid, a, k)
        return cid

    def _alias(self, n: str, cid: str, surface: str, kind: str) -> None:
        old = self.aliases.get((n, cid))
        if old is None or old[4] in CASED and kind not in CASED:
            self.aliases[(n, cid)] = (n, cid, surface, self.source, kind)

    def alias(self, cid: str, surface: str, kind: str = "alt") -> None:
        """Every variant of surface, as aliases of an existing concept."""
        for n, k in variants(surface, kind).items():
            self._alias(n, cid, surface, k)

    def parent(self, child: str, parent: str) -> None:
        if child != parent:
            self.broader.add((child, parent, self.source))

    def relate(self, a: str, b: str, weight: float) -> None:
        self.related.append((a, b, weight, self.source))

    def occupation(self, cid: str, occupation: str, importance: str = "") -> None:
        self.occ.append((cid, occupation, importance, self.source))

    def occupation_ads(self, occupation: str, group: str, ads: int) -> None:
        """How many job ads an occupation had (the denominator for skill-demand shares)."""
        self.ads.append((occupation, group, ads, self.source))


def flush(con, w: Writer, version: str, license_: str = "", url: str = "") -> None:
    """Replace one source's rows with what the Writer collected."""
    with con:
        clear_source(con, w.source)
        con.executemany("INSERT INTO concept VALUES (?,?,?,?,?,?)", w.concepts.values())
        con.executemany("INSERT OR IGNORE INTO alias VALUES (?,?,?,?,?)", w.aliases.values())
        con.executemany("INSERT OR IGNORE INTO broader VALUES (?,?,?)", sorted(w.broader))
        con.executemany("INSERT OR IGNORE INTO related VALUES (?,?,?,?)", w.related)
        con.executemany("INSERT INTO occupation_link VALUES (?,?,?,?)", w.occ)
        con.executemany("INSERT INTO occupation_ads VALUES (?,?,?,?)", w.ads)
        con.execute("INSERT INTO meta VALUES (?,?,?,?,?,?,?)",
                    (w.source, version, _dt.date.today().isoformat(), len(w.concepts), len(w.aliases), license_, url))


def build(sources=None, raw: Path = RAW_DEFAULT, db: Path = DB_PATH, log=print) -> dict:
    con = connect(db)
    done = {}
    for name in sources or SOURCES:
        mod = importlib.import_module(f".sources.{name}", __package__)
        w = Writer(name)
        try:
            version = mod.load(raw / name, w)
        except SourceUnavailable as e:
            log(f"[{name}] skipped: {e}")
            done[name] = None
            continue
        flush(con, w, version, mod.LICENSE, mod.URL)
        log(f"[{name}] {version}: {len(w.concepts)} concepts, {len(w.aliases)} aliases, "
            f"{len(w.broader)} broader links, {len(w.related)} related, {len(w.occ)} occupation links")
        done[name] = version
    con.execute("VACUUM")
    con.close()
    return done
