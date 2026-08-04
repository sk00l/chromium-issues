from __future__ import annotations
import json, sqlite3
from pathlib import Path
from flask import Flask, jsonify, render_template, request, send_file, abort
from app.db import connect

ROOT=Path(__file__).resolve().parent
DB=ROOT/'data/issues.db'
app=Flask(__name__,template_folder='app/templates',static_folder='app/static')

def rows(sql,args=()):
    db=connect(DB); out=[dict(x) for x in db.execute(sql,args)]; db.close(); return out

@app.get('/')
def index(): return render_template('index.html')

@app.get('/api/stats')
def stats():
    total=rows('SELECT count(*) n FROM issues')[0]['n']
    by_type=rows("SELECT COALESCE(issue_type,'Unknown') k,count(*) n FROM issues GROUP BY k ORDER BY n DESC")
    by_priority=rows("SELECT COALESCE(priority,'Unknown') k,count(*) n FROM issues GROUP BY k ORDER BY k")
    labels={}
    for r in rows('SELECT labels_json FROM issues'):
      for x in json.loads(r['labels_json']): labels[x]=labels.get(x,0)+1
    return jsonify(total=total,by_type=by_type,by_priority=by_priority,labels=sorted(labels.items(),key=lambda x:-x[1]))

@app.get('/api/issues')
def issues():
    q=request.args.get('q','').strip(); label=request.args.get('label','').strip(); typ=request.args.get('type','').strip()
    limit=min(int(request.args.get('limit',100)),500); offset=max(int(request.args.get('offset',0)),0)
    where=[]; args=[]
    if q:
      where.append('(title LIKE ? OR summary_text LIKE ?)'); args += [f'%{q}%',f'%{q}%']
    if label: where.append('labels_json LIKE ?'); args.append(f'%"{label}"%')
    if typ: where.append('issue_type=?'); args.append(typ)
    sql='SELECT id,title,issue_type,status,priority,component,modified,url,labels_json,query_ids_json FROM issues'
    if where: sql+=' WHERE '+' AND '.join(where)
    sql+=' ORDER BY CASE priority WHEN "P0" THEN 0 WHEN "P1" THEN 1 WHEN "P2" THEN 2 WHEN "P3" THEN 3 ELSE 9 END, modified DESC LIMIT ? OFFSET ?'
    args += [limit,offset]
    out=rows(sql,args)
    for r in out: r['labels']=json.loads(r.pop('labels_json')); r['query_ids']=json.loads(r.pop('query_ids_json'))
    return jsonify(out)

@app.get('/api/issues/<int:iid>')
def issue(iid):
    out=rows('SELECT * FROM issues WHERE id=?',(iid,))
    if not out: abort(404)
    r=out[0]; r['labels']=json.loads(r.pop('labels_json')); r['query_ids']=json.loads(r.pop('query_ids_json'))
    r['captures']=rows('SELECT kind,url,status,path,captured_at FROM captures WHERE issue_id=? ORDER BY id',(iid,))
    return jsonify(r)

@app.get('/raw/<path:p>')
def raw(p):
    target=(ROOT/p).resolve()
    if not str(target).startswith(str(ROOT.resolve())) or not target.exists(): abort(404)
    return send_file(target)

if __name__=='__main__': app.run('127.0.0.1',8787,debug=False)
