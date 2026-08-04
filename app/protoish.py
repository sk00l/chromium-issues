"""Lossless helpers for Buganizer's JSON-encoded proto arrays.

The API frequently returns positional arrays. This module never discards them:
raw responses are retained verbatim, while these helpers recursively extract
human text, likely issue IDs, URLs, timestamps, priorities and statuses.
"""
from __future__ import annotations
import json, re
from typing import Any, Iterable

ISSUE_ID = re.compile(r'(?<!\d)([3-9]\d{7,8})(?!\d)')
PRIORITY = re.compile(r'^P[0-4]$')
STATUS = {'NEW','ASSIGNED','ACCEPTED','FIXED','VERIFIED','DUPLICATE','INACTIVE','INFEASIBLE','OBSOLETE','WAI'}

def parse_body(text: str) -> Any:
    text = text.strip()
    if text.startswith(")]}'"):
        text = text.split('\n', 1)[1] if '\n' in text else text[4:]
    try: return json.loads(text)
    except Exception: return {'_unparsed_text': text}

def walk(v: Any, path=()):
    yield path, v
    if isinstance(v, list):
        for i, x in enumerate(v): yield from walk(x, path+(i,))
    elif isinstance(v, dict):
        for k, x in v.items(): yield from walk(x, path+(k,))

def strings(v: Any) -> list[str]:
    return [x for _,x in walk(v) if isinstance(x,str) and x.strip()]

def integers(v: Any) -> list[int]:
    return [x for _,x in walk(v) if isinstance(x,int) and x > 0]

def likely_issue_ids(v: Any) -> list[int]:
    found=set()
    for n in integers(v):
        if 30_000_000 <= n <= 999_999_999: found.add(n)
    for s in strings(v):
        for m in ISSUE_ID.findall(s): found.add(int(m))
    return sorted(found)

def summarize(v: Any, max_chars=30000) -> str:
    useful=[]
    for s in strings(v):
        if len(s) >= 4 and not s.startswith('http') and s not in useful:
            useful.append(s)
    return '\n'.join(useful)[:max_chars]
