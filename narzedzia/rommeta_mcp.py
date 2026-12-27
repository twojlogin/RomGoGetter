#!/usr/bin/env python3
"""Minimal MCP (stdio JSON-RPC) server for local RomGoGetter metadata DB.

Tools:
  - rommeta_stats()
  - rommeta_sources(limit)
  - rommeta_search(query, limit)

Run:
  python3 narzedzia/rommeta_mcp.py
"""
from __future__ import annotations
import json, os, sqlite3, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / 'dane' / 'rommeta.db'


def db_conn():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    return con


def tool_stats(_args):
    if not DB.exists():
        return {"error": "DB not found. Run: python3 narzedzia/rommeta_index.py"}
    con = db_conn()
    out = {
        'db': str(DB),
        'sources': con.execute('SELECT COUNT(*) FROM sources').fetchone()[0],
        'entries': con.execute('SELECT COUNT(*) FROM entries').fetchone()[0],
    }
    rows = con.execute('SELECT page_title, url, entries_count FROM sources ORDER BY entries_count DESC LIMIT 10').fetchall()
    out['top_sources'] = [dict(r) for r in rows]
    con.close()
    return out


def tool_sources(args):
    if not DB.exists():
        return {"error": "DB not found. Run: python3 narzedzia/rommeta_index.py"}
    limit = max(1, min(int(args.get('limit', 50)), 500))
    con = db_conn()
    rows = con.execute('SELECT page_title, url, ts, entries_count FROM sources ORDER BY ts DESC LIMIT ?', (limit,)).fetchall()
    con.close()
    return {'sources': [dict(r) for r in rows]}


def tool_search(args):
    if not DB.exists():
        return {"error": "DB not found. Run: python3 narzedzia/rommeta_index.py"}
    q = (args.get('query') or '').strip()
    limit = max(1, min(int(args.get('limit', 20)), 200))
    if not q:
        return {'error': 'query is required'}
    con = db_conn()
    # try FTS first
    rows = []
    try:
        rows = con.execute(
            """SELECT e.filename, e.size, e.url, e.title_hint, s.url as source_url
               FROM entries_fts f
               JOIN entries e ON e.filename=f.filename AND e.title_hint=f.title_hint
               JOIN sources s ON s.key=e.source_key
               WHERE entries_fts MATCH ?
               LIMIT ?""",
            (q, limit),
        ).fetchall()
    except Exception:
        rows = []
    if not rows:
        like = f'%{q}%'
        rows = con.execute(
            """SELECT e.filename, e.size, e.url, e.title_hint, s.url as source_url
               FROM entries e JOIN sources s ON s.key=e.source_key
               WHERE e.filename LIKE ? OR e.title_hint LIKE ?
               LIMIT ?""",
            (like, like, limit),
        ).fetchall()
    con.close()
    return {'query': q, 'count': len(rows), 'results': [dict(r) for r in rows]}


TOOLS = [
    {
        'name': 'rommeta_stats',
        'description': 'Show local ROM metadata DB stats (sources/entries).',
        'inputSchema': {'type': 'object', 'properties': {}, 'additionalProperties': False},
    },
    {
        'name': 'rommeta_sources',
        'description': 'List indexed metadata sources from local DB.',
        'inputSchema': {
            'type': 'object',
            'properties': {'limit': {'type': 'integer', 'minimum': 1, 'maximum': 500}},
            'additionalProperties': False,
        },
    },
    {
        'name': 'rommeta_search',
        'description': 'Search ROM metadata entries locally (no network).',
        'inputSchema': {
            'type': 'object',
            'properties': {
                'query': {'type': 'string'},
                'limit': {'type': 'integer', 'minimum': 1, 'maximum': 200},
            },
            'required': ['query'],
            'additionalProperties': False,
        },
    },
]

HANDLERS = {
    'rommeta_stats': tool_stats,
    'rommeta_sources': tool_sources,
    'rommeta_search': tool_search,
}


def send(msg):
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + '\n')
    sys.stdout.flush()


def handle(msg):
    method = msg.get('method')
    id_ = msg.get('id')
    if method == 'initialize':
        return {
            'jsonrpc': '2.0', 'id': id_,
            'result': {
                'protocolVersion': '2024-11-05',
                'capabilities': {'tools': {}},
                'serverInfo': {'name': 'rommeta-local', 'version': '0.1.0'},
            }
        }
    if method == 'notifications/initialized':
        return None
    if method == 'tools/list':
        return {'jsonrpc': '2.0', 'id': id_, 'result': {'tools': TOOLS}}
    if method == 'tools/call':
        params = msg.get('params') or {}
        name = params.get('name')
        args = params.get('arguments') or {}
        handler = HANDLERS.get(name)
        if not handler:
            result = {'content': [{'type': 'text', 'text': f'Unknown tool: {name}'}], 'isError': True}
        else:
            try:
                out = handler(args)
                result = {'content': [{'type': 'text', 'text': json.dumps(out, ensure_ascii=False, indent=2)}]}
            except Exception as e:
                result = {'content': [{'type': 'text', 'text': f'Error: {e}'}], 'isError': True}
        return {'jsonrpc': '2.0', 'id': id_, 'result': result}
    if id_ is not None:
        return {'jsonrpc': '2.0', 'id': id_, 'error': {'code': -32601, 'message': f'Method not found: {method}'}}
    return None


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        resp = handle(msg)
        if resp is not None:
            send(resp)


if __name__ == '__main__':
    main()
