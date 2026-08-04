#!/usr/bin/env python3
from __future__ import annotations
import html, json, re, sqlite3
from pathlib import Path
from flask import Flask, abort, jsonify, render_template, request, send_file

try:
    import markdown
    import bleach
except ImportError:
    markdown = None
    bleach = None

ROOT=Path(__file__).resolve().parent
DB=ROOT/'data/parsed.db'
app=Flask(__name__,template_folder='app/templates',static_folder='app/static')

ALLOWED_TAGS = [
    'p','br','hr','h1','h2','h3','h4','h5','h6','strong','em','del','blockquote',
    'ul','ol','li','pre','code','a','table','thead','tbody','tr','th','td','details','summary'
]
ALLOWED_ATTRIBUTES = {
    'a':['href','title','target','rel'],
    'code':['class'],
    'th':['align'],
    'td':['align'],
}


def rows(sql,args=()):
    con=sqlite3.connect(DB); con.row_factory=sqlite3.Row
    out=[dict(r) for r in con.execute(sql,args)]; con.close(); return out


def load_json_file(relative_path):
    if not relative_path: return {}
    target=(ROOT/relative_path).resolve()
    if not str(target).startswith(str(ROOT.resolve())) or not target.exists(): return {}
    try: return json.loads(target.read_text(encoding='utf-8'))
    except Exception: return {}


def render_markdown(value):
    text=str(value or '')
    if not text: return ''
    if markdown is None or bleach is None:
        return '<div class="plain-fallback">'+html.escape(text).replace('\n','<br>')+'</div>'
    rendered=markdown.markdown(
        text,
        extensions=['fenced_code','tables','sane_lists','nl2br'],
        output_format='html5',
    )
    clean=bleach.clean(
        rendered,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        protocols=['http','https','mailto'],
        strip=True,
    )
    clean=bleach.linkify(clean, callbacks=[bleach.callbacks.nofollow, _external_link])
    return clean


def _external_link(attrs, new=False):
    href=attrs.get((None,'href'),'')
    if href.startswith(('http://','https://')):
        attrs[(None,'target')]='_blank'
        attrs[(None,'rel')]='noopener noreferrer nofollow'
    return attrs


@app.get('/')
def index(): return render_template('parsed.html')

@app.get('/issue/<int:iid>')
def issue_page(iid):
    if not DB.exists() or not rows('select id from issues where id=?',(iid,)): abort(404)
    return render_template('issue.html',issue_id=iid)

@app.get('/api/stats')
def stats():
    total=rows('select count(*) n from issues')[0]['n'] if DB.exists() else 0
    by_priority=rows("select coalesce(priority,'Unknown') k,count(*) n from issues group by k order by k")
    by_class={}
    for r in rows('select classes_json from issues'):
        for c in json.loads(r['classes_json'] or '[]'): by_class[c]=by_class.get(c,0)+1
    return jsonify(total=total,by_priority=by_priority,classes=sorted(by_class.items(),key=lambda x:(-x[1],x[0])))

@app.get('/api/issues')
def issues():
    q=request.args.get('q','').strip(); cls=request.args.get('class','').strip(); priority=request.args.get('priority','').strip()
    limit=min(max(int(request.args.get('limit',100)),1),500); offset=max(int(request.args.get('offset',0)),0)
    where=[]; args=[]
    if q:
        where.append('(title like ? or description like ? or cast(id as text)=?)'); args += [f'%{q}%',f'%{q}%',q]
    if cls: where.append('classes_json like ?'); args.append(f'%"{cls}"%')
    if priority: where.append('priority=?'); args.append(priority)
    sql='select id,title,issue_type,priority,severity,status,reporter,modified_at,update_count,meaningful_update_count,classes_json from issues'
    if where: sql+=' where '+' and '.join(where)
    sql+=' order by case priority when "P0" then 0 when "P1" then 1 when "P2" then 2 when "P3" then 3 when "P4" then 4 else 9 end, modified_at desc limit ? offset ?'
    args += [limit,offset]
    out=rows(sql,args)
    for r in out: r['classes']=json.loads(r.pop('classes_json') or '[]')
    return jsonify(out)

@app.get('/api/issues/<int:iid>')
def issue(iid):
    out=rows('select * from issues where id=?',(iid,))
    if not out: abort(404)
    item=out[0]; item['classes']=json.loads(item.pop('classes_json') or '[]')
    parsed=load_json_file(item.get('parsed_json_path'))
    item['current_fields']=parsed.get('current_fields') or {}
    item['initial_fields']=parsed.get('initial_fields') or {}
    item['response_meta']=parsed.get('response') or {}
    item['description_html']=render_markdown(item.get('description'))
    item['updates']=rows('select sequence,actor,timestamp_iso,comment_number,text,is_empty_migration,changes_json from updates where issue_id=? order by sequence',(iid,))
    for u in item['updates']:
        u['changes']=json.loads(u.pop('changes_json') or '[]')
        u['text_html']=render_markdown(u.get('text')) if u.get('text') else ''
    return jsonify(item)

@app.get('/file/<path:p>')
def file(p):
    target=(ROOT/p).resolve()
    if not str(target).startswith(str(ROOT.resolve())) or not target.exists(): abort(404)
    return send_file(target)

if __name__=='__main__': app.run('127.0.0.1',8787,debug=False)
