from __future__ import annotations
import json, sqlite3
from pathlib import Path

SCHEMA = r'''
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS issues (
  id INTEGER PRIMARY KEY,
  title TEXT,
  issue_type TEXT,
  status TEXT,
  priority TEXT,
  component TEXT,
  created TEXT,
  modified TEXT,
  url TEXT NOT NULL,
  labels_json TEXT NOT NULL DEFAULT '[]',
  query_ids_json TEXT NOT NULL DEFAULT '[]',
  summary_text TEXT,
  raw_issue_path TEXT,
  raw_comments_path TEXT,
  raw_updates_path TEXT,
  raw_relationships_path TEXT,
  fetched_at TEXT
);
CREATE VIRTUAL TABLE IF NOT EXISTS issues_fts USING fts5(
  id UNINDEXED, title, summary_text, labels, component, content=''
);
CREATE TABLE IF NOT EXISTS captures (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  issue_id INTEGER,
  kind TEXT NOT NULL,
  url TEXT NOT NULL,
  method TEXT,
  status INTEGER,
  path TEXT NOT NULL,
  captured_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS query_runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  query_id TEXT NOT NULL,
  query_text TEXT NOT NULL,
  result_count INTEGER NOT NULL DEFAULT 0,
  started_at TEXT,
  completed_at TEXT
);
'''

def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db

def upsert_issue(db, item: dict) -> None:
    fields = {
      'id': int(item['id']), 'title': item.get('title'), 'issue_type': item.get('issue_type'),
      'status': item.get('status'), 'priority': item.get('priority'), 'component': item.get('component'),
      'created': item.get('created'), 'modified': item.get('modified'),
      'url': item.get('url') or f"https://issues.chromium.org/issues/{item['id']}",
      'labels_json': json.dumps(sorted(set(item.get('labels', [])))),
      'query_ids_json': json.dumps(sorted(set(item.get('query_ids', [])))),
      'summary_text': item.get('summary_text'), 'raw_issue_path': item.get('raw_issue_path'),
      'raw_comments_path': item.get('raw_comments_path'), 'raw_updates_path': item.get('raw_updates_path'),
      'raw_relationships_path': item.get('raw_relationships_path'), 'fetched_at': item.get('fetched_at')
    }
    db.execute('''INSERT INTO issues(id,title,issue_type,status,priority,component,created,modified,url,
      labels_json,query_ids_json,summary_text,raw_issue_path,raw_comments_path,raw_updates_path,
      raw_relationships_path,fetched_at)
      VALUES(:id,:title,:issue_type,:status,:priority,:component,:created,:modified,:url,
      :labels_json,:query_ids_json,:summary_text,:raw_issue_path,:raw_comments_path,:raw_updates_path,
      :raw_relationships_path,:fetched_at)
      ON CONFLICT(id) DO UPDATE SET
      title=COALESCE(excluded.title,issues.title), issue_type=COALESCE(excluded.issue_type,issues.issue_type),
      status=COALESCE(excluded.status,issues.status), priority=COALESCE(excluded.priority,issues.priority),
      component=COALESCE(excluded.component,issues.component), modified=COALESCE(excluded.modified,issues.modified),
      labels_json=excluded.labels_json, query_ids_json=excluded.query_ids_json,
      summary_text=COALESCE(excluded.summary_text,issues.summary_text),
      raw_issue_path=COALESCE(excluded.raw_issue_path,issues.raw_issue_path),
      raw_comments_path=COALESCE(excluded.raw_comments_path,issues.raw_comments_path),
      raw_updates_path=COALESCE(excluded.raw_updates_path,issues.raw_updates_path),
      raw_relationships_path=COALESCE(excluded.raw_relationships_path,issues.raw_relationships_path),
      fetched_at=COALESCE(excluded.fetched_at,issues.fetched_at)''', fields)
    db.execute('DELETE FROM issues_fts WHERE id=?', (str(fields['id']),))
    db.execute('INSERT INTO issues_fts(id,title,summary_text,labels,component) VALUES(?,?,?,?,?)',
      (str(fields['id']), fields['title'] or '', fields['summary_text'] or '', fields['labels_json'], fields['component'] or ''))
    db.commit()
