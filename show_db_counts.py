#!/usr/bin/env python3
import json
import sqlite3
from collections import Counter
from pathlib import Path

db = Path(__file__).resolve().parent / "data" / "issues.db"
con = sqlite3.connect(db)
rows = con.execute("SELECT id, query_names FROM issues").fetchall()
con.close()

counter = Counter()
for _, query_names in rows:
    try:
        classes = json.loads(query_names or "[]")
    except Exception:
        classes = []
    for class_name in classes:
        counter[class_name] += 1

print(f"Total unique issue IDs: {len(rows)}")
for class_name, count in sorted(counter.items()):
    print(f"{count:6d}  {class_name}")
