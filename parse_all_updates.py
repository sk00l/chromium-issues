#!/usr/bin/env python3
from __future__ import annotations
import argparse, json, re, sqlite3, sys, time
from pathlib import Path
from app.updates_parser import parse_updates_file

ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'
RAW=DATA/'direct-raw'
PARSED=DATA/'parsed'
CODEX=DATA/'codex'
DB=DATA/'parsed.db'

SCHEMA="""
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS issues(
 id INTEGER PRIMARY KEY, title TEXT, issue_type TEXT, priority TEXT, severity TEXT,
 status TEXT, reporter TEXT, assignee TEXT, component_id TEXT, classes_json TEXT,
 description TEXT, created_at TEXT, modified_at TEXT, update_count INTEGER,
 meaningful_update_count INTEGER, parsed_json_path TEXT, markdown_path TEXT,
 raw_updates_path TEXT, indexed_at INTEGER
);
CREATE TABLE IF NOT EXISTS updates(
 issue_id INTEGER, sequence INTEGER, actor TEXT, timestamp INTEGER, timestamp_iso TEXT,
 comment_number INTEGER, text TEXT, is_empty_migration INTEGER, changes_json TEXT,
 PRIMARY KEY(issue_id,sequence)
);
CREATE VIRTUAL TABLE IF NOT EXISTS issues_fts USING fts5(
 issue_id UNINDEXED,title,description,timeline,classes
);
"""

def slug(s):
    s=re.sub(r'[^a-zA-Z0-9._-]+','-',s or '').strip('-').lower()
    return s[:100] or 'untitled'

def load_old_meta():
    p=DATA/'issues.db'; out={}
    if not p.exists(): return out
    con=sqlite3.connect(p); con.row_factory=sqlite3.Row
    for r in con.execute('select * from issues'):
        d=dict(r); classes=[]
        for key in ('query_names','query_ids_json','query_names_json'):
            if key in d and d.get(key):
                try: classes=json.loads(d[key])
                except Exception: pass
        out[int(d['id'])]={
            'id':int(d['id']),'title':d.get('title'),'issue_type':d.get('issue_type'),
            'priority':d.get('priority'),'status':d.get('status'),'classes':classes,
        }
    con.close(); return out

def display(v):
    if v is None: return ''
    if isinstance(v,str): return v
    return json.dumps(v,ensure_ascii=False,sort_keys=True)

def markdown(issue):
    lines=['---',f"id: {issue['id']}",f"title: {json.dumps(issue.get('title') or '',ensure_ascii=False)}",
      f"type: {issue.get('issue_type') or ''}",f"priority: {issue.get('priority') or ''}",
      f"severity: {issue.get('severity') or ''}",f"status: {issue.get('status') or ''}",
      f"created: {issue.get('created_at') or ''}",f"modified: {issue.get('modified_at') or ''}",
      f"classes: {json.dumps(issue.get('classes') or [],ensure_ascii=False)}",
      f"source: {issue['url']}",'---','',f"# {issue.get('title') or 'Untitled issue'}",'',
      f"- **Issue:** [{issue['id']}]({issue['url']})",
      f"- **Type / priority / severity:** {issue.get('issue_type') or '?'} / {issue.get('priority') or '?'} / {issue.get('severity') or '?'}",
      f"- **Status:** {issue.get('status') or '?'}",
      f"- **Reporter:** {issue.get('reporter') or '?'}",
      f"- **Assignee:** {issue.get('assignee') or '?'}",
      f"- **Research classes:** {', '.join(issue.get('classes') or []) or 'unclassified'}",'',
      '## Description','',issue.get('description') or '_No description extracted._','',
      '## Timeline','']
    for u in issue['updates']:
        c=u.get('comment'); changes=u.get('changes') or []
        if c and c.get('is_empty_migration') and not changes: continue
        lines += [f"### #{u.get('sequence') or '?'} · {u.get('timestamp_iso') or '?'} · {u.get('actor') or 'unknown'}",'']
        if c and c.get('text') and not c.get('is_empty_migration'):
            lines += [c['text'],'']
        if changes:
            lines += ['**Field changes**','']
            for ch in changes:
                old=display(ch.get('old')); new=display(ch.get('new'))
                if old and new: lines.append(f"- **{ch['label']}:** `{old}` → `{new}`")
                elif new: lines.append(f"- **{ch['label']}:** set to `{new}`")
                elif old: lines.append(f"- **{ch['label']}:** removed `{old}`")
            lines.append('')
    lines += ['## Parser provenance','',f"- Raw response: `{issue['raw_source']}`",
      f"- Parsed schema version: {issue['schema_version']}",
      f"- Total updates: {issue['update_count']}",
      f"- Meaningful updates: {issue['meaningful_update_count']}",'']
    return '\n'.join(lines)

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--limit',type=int); ap.add_argument('--force',action='store_true'); ap.add_argument('--verbose',action='store_true')
    args=ap.parse_args()
    PARSED.mkdir(parents=True,exist_ok=True); (CODEX/'issues').mkdir(parents=True,exist_ok=True); (CODEX/'classes').mkdir(parents=True,exist_ok=True)
    meta=load_old_meta(); files=sorted(RAW.glob('*/updates.json'))
    if args.limit: files=files[:args.limit]
    con=sqlite3.connect(DB); con.executescript(SCHEMA)
    ok=bad=0
    for n,path in enumerate(files,1):
        try:
            iid=int(path.parent.name); parsed_path=PARSED/str(iid)/'issue.json'
            prior_title=(meta.get(iid) or {}).get('title')
            existing=list((CODEX/'issues').glob(f'{iid}-*.md'))
            if parsed_path.exists() and existing and not args.force:
                if args.verbose: print(f'[{n}/{len(files)}] skip {iid}',flush=True)
                continue
            issue=parse_updates_file(path,meta.get(iid))
            md_path=CODEX/'issues'/f"{iid}-{slug(issue.get('title') or prior_title)}.md"
            parsed_path.parent.mkdir(parents=True,exist_ok=True)
            parsed_path.write_text(json.dumps(issue,ensure_ascii=False,indent=2),encoding='utf-8')
            md_path.write_text(markdown(issue),encoding='utf-8')
            timeline='\n\n'.join((u.get('comment') or {}).get('text') or '' for u in issue['updates'])
            con.execute('''insert into issues values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
              on conflict(id) do update set title=excluded.title,issue_type=excluded.issue_type,priority=excluded.priority,
              severity=excluded.severity,status=excluded.status,reporter=excluded.reporter,assignee=excluded.assignee,
              component_id=excluded.component_id,classes_json=excluded.classes_json,description=excluded.description,
              created_at=excluded.created_at,modified_at=excluded.modified_at,update_count=excluded.update_count,
              meaningful_update_count=excluded.meaningful_update_count,parsed_json_path=excluded.parsed_json_path,
              markdown_path=excluded.markdown_path,raw_updates_path=excluded.raw_updates_path,indexed_at=excluded.indexed_at''',
              (issue['id'],issue.get('title'),issue.get('issue_type'),issue.get('priority'),issue.get('severity'),
               issue.get('status'),issue.get('reporter'),issue.get('assignee'),display(issue.get('component_id')),
               json.dumps(issue.get('classes') or []),issue.get('description'),issue.get('created_at'),issue.get('modified_at'),
               issue.get('update_count'),issue.get('meaningful_update_count'),str(parsed_path.relative_to(ROOT)),
               str(md_path.relative_to(ROOT)),str(path.relative_to(ROOT)),int(time.time())))
            con.execute('delete from updates where issue_id=?',(iid,))
            for u in issue['updates']:
                c=u.get('comment') or {}
                con.execute('insert or replace into updates values(?,?,?,?,?,?,?,?,?)',
                  (iid,u.get('sequence'),u.get('actor'),u.get('timestamp'),u.get('timestamp_iso'),c.get('number'),
                   c.get('text'),1 if c.get('is_empty_migration') else 0,json.dumps(u.get('changes') or [],ensure_ascii=False)))
            con.execute('delete from issues_fts where issue_id=?',(str(iid),))
            con.execute('insert into issues_fts values(?,?,?,?,?)',(str(iid),issue.get('title') or '',issue.get('description') or '',timeline,json.dumps(issue.get('classes') or [])))
            for cls in issue.get('classes') or ['unclassified']:
                d=CODEX/'classes'/cls; d.mkdir(parents=True,exist_ok=True)
                (d/f'{iid}.md').write_text(f'# {issue.get("title") or iid}\n\nCanonical report: `../../issues/{md_path.name}`\n',encoding='utf-8')
            con.commit(); ok+=1
            if args.verbose or n%25==0: print(f'[{n}/{len(files)}] parsed {iid}: {issue.get("title")}',flush=True)
        except Exception as e:
            bad+=1; print(f'ERROR {path}: {type(e).__name__}: {e}',file=sys.stderr,flush=True)
    con.close(); print(f'Done. parsed={ok} failed={bad} database={DB}',flush=True)
    return 1 if bad else 0
if __name__=='__main__': raise SystemExit(main())
