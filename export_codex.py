from __future__ import annotations
import json, re
from pathlib import Path
from app.db import connect
ROOT=Path(__file__).resolve().parent; OUT=ROOT/'data/exports/codex-corpus'; OUT.mkdir(parents=True,exist_ok=True)
db=connect(ROOT/'data/issues.db')
for r in db.execute('SELECT * FROM issues ORDER BY id'):
 d=dict(r); labels=json.loads(d['labels_json']); folder=OUT/(labels[0] if labels else 'unclassified'); folder.mkdir(parents=True,exist_ok=True)
 slug=re.sub(r'[^a-z0-9]+','-',(d['title'] or 'untitled').lower()).strip('-')[:70]
 p=folder/f"{d['id']}-{slug}.md"
 p.write_text(f"""---
id: {d['id']}
type: {d['issue_type'] or 'Unknown'}
priority: {d['priority'] or 'Unknown'}
status: {d['status'] or 'Unknown'}
labels: {json.dumps(labels)}
source: {d['url']}
---
# {d['title'] or 'Untitled'}

{d['summary_text'] or ''}
""",errors='replace')
print(OUT)
