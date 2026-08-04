const $=s=>document.querySelector(s);
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const issueId=document.body.dataset.issueId;

function unwrapProto(v){
  if(v===null||v===undefined)return v;
  if(Array.isArray(v))return v.map(unwrapProto);
  if(typeof v==='object'){
    if(typeof v.type==='string'&&v.type.includes('BoolValue')&&!('value' in v))return false;
    if('value' in v&&Object.keys(v).every(k=>['type','value'].includes(k)))return unwrapProto(v.value);
    const out={}; for(const [k,x] of Object.entries(v))out[k]=unwrapProto(x); return out;
  }
  return v;
}
function textValue(value){
  const v=unwrapProto(value);
  if(v===null||v===undefined||v===''||(Array.isArray(v)&&!v.length))return '—';
  if(typeof v==='boolean')return v?'Yes':'No';
  if(typeof v==='string'||typeof v==='number')return String(v);
  return JSON.stringify(v,null,2);
}
function smartValue(value){
  const v=unwrapProto(value);
  if(v===null||v===undefined||v===''||(Array.isArray(v)&&!v.length))return '<span class="empty-value">—</span>';
  const vals=Array.isArray(v)?v:[v];
  return `<div class="value-list">${vals.map(renderValue).join('')}</div>`;
}
function renderValue(v){
  v=unwrapProto(v);
  if(typeof v==='string'){
    if(/^https?:\/\//.test(v))return `<a href="${esc(v)}" target="_blank" rel="noopener noreferrer">${esc(v)}</a>`;
    return `<span>${esc(v)}</span>`;
  }
  if(typeof v==='number'||typeof v==='boolean')return `<span>${esc(textValue(v))}</span>`;
  if(v&&typeof v==='object'&&v.type==='google.devtools.issuetracker.v1.GerritChange'&&Array.isArray(v.value)){
    const [,project,change,patch,branch]=v.value;
    const url=`https://chromium-review.googlesource.com/c/${project}/+/${change}`;
    return `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">CL ${esc(change)} · patchset ${esc(patch)} · ${esc(branch||'')}</a>`;
  }
  return `<pre class="metadata-json">${esc(JSON.stringify(v,null,2))}</pre>`;
}
function fieldRow(label,value,cls=''){return `<div class="field-row ${cls}"><div class="field-label">${esc(label)}</div><div class="field-value">${smartValue(value)}</div></div>`;}
function changeHtml(c){
  const old=unwrapProto(c.old), neu=unwrapProto(c.new);
  const oldHtml=old===null||old===undefined||old===''?'':`<span class="change-old">${esc(textValue(old))}</span><span class="arrow">→</span>`;
  const newHtml=neu===null||neu===undefined||neu===''?'<span class="removed">removed</span>':`<span class="change-new">${esc(textValue(neu))}</span>`;
  return `<div class="change"><b>${esc(c.label)}</b><div class="change-values">${oldHtml}${newHtml}</div></div>`;
}
function normalizeFields(i){
  const f={...(i.current_fields||{})};
  f.reporter=i.reporter||f.reporter; f.type=i.issue_type||f.type; f.priority=i.priority||f.priority;
  f.severity=i.severity||f.severity; f.status=i.status||f.status; f.assignee=i.assignee||f.assignee;
  return f;
}
function sidebar(i){
  const f=normalizeFields(i);
  const standard=[
    ['Reporter',f.reporter],['Type',f.type],['Priority',f.priority],['Severity',f.severity],['Status',f.status],
    ['Story points',f.story_points],['Access',f.access_limit],['View',f.view],['Assignee',f.assignee],['Verifier',f.verifier],
    ['Collaborators',f.collaborators],['CC',f.ccs],['Code Changes',f.gerrit_changes||f.code_changes],
    ['Pending Code Changes',f.pending_code_changes],['Backlog-Rank',f.backlog_rank],['BuildNumber',f.build_number],
    ['Chromium Labels',f.labels||f.chromium_labels],['Component Tags',f.component_tags||f.component_id],['CVE',f.cve],
    ['CWE ID',f.cwe_id],['Design-Doc (Deprecated)',f.design_doc],['Design-TLDR-Summary (Deprecated)',f.design_tldr_summary],
    ['EstimatedDays',f.estimated_days],['Flaky-Test',f.flaky_test],['Merge',f.merge],['Merge-Request',f.merge_request],
    ['Milestone',f.milestone],['NextAction',f.next_action],['Notice',f.notice],['OS',f.os],['ReleaseBlock',f.release_block],
    ['Respin',f.respin],['IRM Link',f.irm_link],['Security_Release',f.security_release],['vrp-reward',f.vrp_reward],
    ['Fixed By Code Changes',f.fixed_by_code_changes],['End Date',f.end_date],['Introduced In',f.introduced_in],
    ['KR Score',f.kr_score],['Found In',f.found_in_versions||f.found_in],['Targeted To',f.targeted_to],
    ['Verified In',f.verified_in],['In Prod',f.in_prod]
  ];
  const used=new Set(['reporter','type','priority','severity','status','story_points','access_limit','view','assignee','verifier','collaborators','ccs','gerrit_changes','code_changes','pending_code_changes','backlog_rank','build_number','labels','chromium_labels','component_tags','component_id','cve','cwe_id','design_doc','design_tldr_summary','estimated_days','flaky_test','merge','merge_request','milestone','next_action','notice','os','release_block','respin','irm_link','security_release','vrp_reward','fixed_by_code_changes','end_date','introduced_in','kr_score','found_in_versions','found_in','targeted_to','verified_in','in_prod','title','custom_fields']);
  const extras=Object.entries(f).filter(([k,v])=>!used.has(k)&&v!==null&&v!==undefined&&v!==''&&!(/^is_/.test(k)&&v===false));
  return `<div class="sidebar-title">Issue metadata</div>${standard.map(([l,v])=>fieldRow(l,v)).join('')}`+
    (f.custom_fields?`<details class="extra-fields"><summary>Custom field values</summary>${fieldRow('Values',f.custom_fields)}</details>`:'')+
    (extras.length?`<details class="extra-fields"><summary>Additional parsed fields (${extras.length})</summary>${extras.map(([k,v])=>fieldRow(k.replaceAll('_',' ').replace(/\b\w/g,m=>m.toUpperCase()),v)).join('')}</details>`:'');
}
async function loadIssue(){
  const r=await fetch('/api/issues/'+issueId); if(!r.ok){$('#issue-main').innerHTML='<h1>Issue not found</h1>';return}
  const i=await r.json(); document.title=`${i.id} · ${i.title||'Chromium issue'}`;
  $('#source-link').href=`https://issues.chromium.org/issues/${i.id}`;
  const timeline=i.updates.filter(u=>!u.is_empty_migration||u.changes.length).map(u=>`<article class="update"><div class="update-head"><span class="avatar">${esc((u.actor||'?').slice(0,1).toUpperCase())}</span><div><b>${esc(u.actor||'unknown')}</b><div>#${u.comment_number||u.sequence||'?'} · ${esc(u.timestamp_iso||'')}</div></div></div>${u.text&&!u.is_empty_migration?`<div class="markdown-body comment-body">${u.text_html||`<p>${esc(u.text)}</p>`}</div>`:''}${u.changes.length?`<div class="changes">${u.changes.map(changeHtml).join('')}</div>`:''}</article>`).join('');
  $('#issue-main').innerHTML=`<section class="issue-heading"><div class="crumbs">Chromium ${i.classes.length?'› '+esc(i.classes[0]):''}</div><div class="issue-number">${i.id}</div><h1>${esc(i.title||'(untitled)')}</h1><div class="issue-chips"><span>${esc(i.status||'Unknown')}</span><span>${esc(i.issue_type||'Unknown')}</span><span>${esc(i.priority||'')}</span>${i.severity?`<span>${esc(i.severity)}</span>`:''}</div><div class="class-badges">${i.classes.map(c=>`<span class="badge">${esc(c)}</span>`).join('')}</div><div class="links"><a href="/file/${esc(i.markdown_path)}" target="_blank">Codex Markdown</a><a href="/file/${esc(i.parsed_json_path)}" target="_blank">Parsed JSON</a><a href="/file/${esc(i.raw_updates_path)}" target="_blank">Raw response</a></div></section><section class="description-card"><h2>Description</h2><div class="markdown-body">${i.description_html||'<p class="empty-value">No description extracted.</p>'}</div></section><section class="timeline-section"><h2>Comments <span>${i.meaningful_update_count}</span></h2>${timeline||'<div class="empty-value">No meaningful timeline entries.</div>'}</section>`;
  $('#metadata-sidebar').innerHTML=sidebar(i);
}
loadIssue();
