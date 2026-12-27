#!/usr/bin/env python3
"""Index RomGoGetter metadata cache (.cache/ + metadata/) into local SQLite DB.

Usage:
  python3 narzedzia/rommeta_index.py
  python3 narzedzia/rommeta_index.py --db dane/rommeta.db
"""
from __future__ import annotations
import argparse, json, os, sqlite3, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = ROOT / 'dane' / 'rommeta.db'

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
  key TEXT PRIMARY KEY,
  url TEXT NOT NULL,
  page_title TEXT,
  ts INTEGER,
  entries_count INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS entries (
  source_key TEXT NOT NULL,
  filename TEXT,
  size TEXT,
  url TEXT,
  title_hint TEXT,
  PRIMARY KEY (source_key, filename, url)
);
CREATE INDEX IF NOT EXISTS idx_entries_filename ON entries(filename);
CREATE INDEX IF NOT EXISTS idx_entries_source ON entries(source_key);
CREATE VIRTUAL TABLE IF NOT EXISTS entries_fts USING fts5(
  filename, title_hint, source_url UNINDEXED, content=''
);
"""


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except Exception:
        return None


def iter_cache_files():
    for name in ('metadata', '.cache'):
        d = ROOT / name
        if not d.is_dir():
            continue
        for p in sorted(d.glob('*.json')):
            obj = load_json(p)
            if isinstance(obj, dict) and obj.get('url') and isinstance(obj.get('entries'), list):
                yield name, p, obj


def index_one(con: sqlite3.Connection, source_kind: str, path: Path, obj: dict):
    url = obj.get('url') or ''
    key = path.stem
    ts = int(obj.get('ts') or 0)
    page_title = obj.get('page_title')
    entries = obj.get('entries') or []
    con.execute(
        """INSERT INTO sources(key,url,page_title,ts,entries_count)
           VALUES(?,?,?,?,?)
           ON CONFLICT(key) DO UPDATE SET
             url=excluded.url, page_title=excluded.page_title,
             ts=CASE WHEN excluded.ts>=sources.ts THEN excluded.ts ELSE sources.ts END,
             entries_count=excluded.entries_count""",
        (key, url, page_title, ts, len(entries)),
    )
    rows = []
    for e in entries:
        if not isinstance(e, (list, tuple)) or len(e) < 1:
            continue
        filename = str(e[0] or '')
        size = str(e[1] or '') if len(e) > 1 else ''
        file_url = str(e[2] or '') if len(e) > 2 else ''
        title_hint = (page_title or '')[:200]
        rows.append((key, filename, size, file_url, title_hint))
    if rows:
        con.executemany(
            """INSERT OR REPLACE INTO entries(source_key,filename,size,url,title_hint)
               VALUES(?,?,?,?,?)""",
            rows,
        )
        # FTS: rebuild-lite per source
        con.execute("DELETE FROM entries_fts WHERE source_url=?", (url,))
        con.executemany(
            "INSERT INTO entries_fts(filename,title_hint,source_url) VALUES(?,?,?)",
            [(r[1], r[4], url) for r in rows],
        )
    return len(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', default=str(DEFAULT_DB))
    args = ap.parse_args()
    db = Path(args.db)
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db)
    con.execute('PRAGMA journal_mode=WAL')
    con.executescript(SCHEMA)
    total_sources = 0
    total_entries = 0
    for kind, path, obj in iter_cache_files():
        total_sources += 1
        total_entries += index_one(con, kind, path, obj)
    con.commit()
    # stats
    n_sources = con.execute('SELECT COUNT(*) FROM sources').fetchone()[0]
    n_entries = con.execute('SELECT COUNT(*) FROM entries').fetchone()[0]
    con.close()
    print(f'indexed_sources={total_sources} db_sources={n_sources} indexed_rows={total_entries} db_entries={n_entries} db={db}')


if __name__ == '__main__':
    main()
