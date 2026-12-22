"use strict";
const $ = id => document.getElementById(id);
const pages = {
  queue: ["Work queue", "Register samples, follow test instructions and review analytical results.", "▤"],
  workflows: ["Workflow designer", "Build and version a test procedure without changing application code.", "▦"],
  specifications: ["Specifications", "Configure acceptance limits and result calculations for each product and test.", "≋"],
  changes: ["Change control", "Review proposals, record test evidence and activate approved revisions.", "◫"],
  reports: ["SQL reports", "Inspect the saved queries, their results and CSV exports.", "▥"]
};
const state = {page:"queue", data:null, actor:1, test:null, change:null, workflow:null, draftSteps:[], spec:null, reportKey:"test-register", report:null, batch:null, sampleCode:"", query:"", busy:false};
const esc = value => String(value ?? "—").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const role = () => state.data.users.find(u=>u.id===state.actor)?.role;
const disabled = (valid=true) => state.busy || !valid ? "disabled" : "";
const badge = (s,c="") => '<span class="badge '+c+'">'+esc(s)+'</span>';
const outcome = s=>s==="WITHIN"?badge("Within limits","green"):s==="OUTSIDE"?badge("Outside limits","amber"):"—";
const status = s=>badge(s,["Reviewed","implemented","active","approved","pass"].includes(s)?"green":["Awaiting review","submitted","draft","fail","rejected"].includes(s)?"amber":"blue");
const input = (label,name,value="",opts="")=>'<label class="field">'+label+'<input name="'+name+'" value="'+esc(value??"")+'" '+opts+'></label>';
const area = (label,name,value="",opts="")=>'<label class="field full">'+label+'<textarea name="'+name+'" '+opts+'>'+esc(value)+'</textarea></label>';
const panel = (title,desc,body,action="")=>'<section class="panel"><div class="panel-head"><div><h2>'+title+'</h2>'+(desc?'<p>'+desc+'</p>':'')+'</div>'+action+'</div>'+body+'</section>';
const table = (headers,rows)=>'<div class="table-wrap"><table><thead><tr>'+headers.map(x=>'<th>'+esc(x)+'</th>').join("")+'</tr></thead><tbody>'+(rows.length?rows.map(cells=>'<tr>'+cells.map(c=>'<td>'+c+'</td>').join("")+'</tr>').join(""):'<tr><td colspan="'+headers.length+'" class="empty">No matching records.</td></tr>')+'</tbody></table></div>';
const options = (list,value,label)=>list.map(x=>'<option value="'+x.id+'" '+(x.id===value?"selected":"")+'>'+esc(label(x))+'</option>').join("");
const specRange = s => (s.lower_limit==null?"No lower limit":esc(s.lower_limit))+" – "+(s.upper_limit==null?"No upper limit":esc(s.upper_limit))+" "+esc(s.unit);
const btn = (label,act,id="",cls="secondary",valid=true)=>'<button type="button" class="'+cls+'" data-action="'+act+'" data-id="'+id+'" '+disabled(valid)+'>'+label+'</button>';
const noteRole = r => role()===r?"":'<div class="notice">Switch to the '+esc(r)+' demo user to perform this action.</div>';
function message(msg,error=false){$("feedback").textContent=msg;$("feedback").classList.toggle("error",error);$("feedback").hidden=!msg;}
async function get(path){const r=await fetch(path);const d=await r.json();if(!r.ok)throw Error(d.error||"Request failed.");return d;}
async function post(path,body){
 const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({...body,actor_id:state.actor})});
 const d=await r.json();if(!r.ok)throw Error(d.error||"Request failed.");return d;
}
async function load(){
 state.data=await get("/api/overview");
 if(!state.batch)state.batch=state.data.batches[0]?.id;
 if(!state.workflow)chooseWorkflow(state.data.workflows[0]?.id);
 if(state.data.workflows.find(x=>x.id===state.workflow)?.active_id!==state.workflowVersion)chooseWorkflow(state.workflow);
 if(!state.spec)state.spec=state.data.specifications[0]?.id;
 $("actor").innerHTML=options(state.data.users,state.actor,u=>u.name);
}
function chooseWorkflow(id){
 state.workflow=id;const w=state.data.workflows.find(x=>x.id===id);state.workflowVersion=w?.active_id;
 state.draftSteps=w?w.steps.map(({kind,label,instructions})=>({kind,label,instructions})):[];
}
async function navigate(page){
 state.page=page;state.test=null;state.change=null;message("");
 if(page==="reports"){try{state.report=await get("/api/reports/"+state.reportKey);}catch(e){message(e.message,true);}}
 render();
}
function render(){
 if(!state.data)return;
 $("navigation").innerHTML=Object.entries(pages).map(([id,[name,_,icon]])=>'<button class="nav '+(state.page===id?"active":"")+'" data-nav="'+id+'"><span aria-hidden="true">'+icon+'</span>'+name+'</button>').join("");
 $("title").textContent=pages[state.page][0];$("subtitle").textContent=pages[state.page][1];$("crumb").textContent=pages[state.page][0];
 $("page").innerHTML=({queue:queueView,workflows:workflowView,specifications:specView,changes:changesView,reports:reportsView}[state.page])();
}
function queueView(){
 if(state.test)return testView();
 const tests=state.data.tests;
 const count = s=>tests.filter(x=>x.status===s).length;
 const metrics='<div class="metrics">'+[
 ["Assigned",tests.length,""],["In progress",count("In progress"),""],["Awaiting review",count("Awaiting review"),"warn"],["Reviewed",count("Reviewed"),"pass"]
 ].map(([l,n,c])=>'<div class="metric '+c+'"><small>'+l+'</small><strong>'+n+'</strong></div>').join("")+'</div>';
 const batch=state.data.batches.find(b=>b.id===state.batch);
 const available=state.data.specifications.filter(s=>s.product_id===batch?.product_id);
 const reg=noteRole("analyst")+'<form id="register"><div class="field-grid">'+input("Sample code","code",state.sampleCode,'required maxlength="50" placeholder="S-004"')+'<label class="field">Production batch<select id="batch" name="batch_id">'+options(state.data.batches,state.batch,b=>b.code+" · "+b.product)+'</select></label><div class="field full">Assign tests<div class="checks">'+available.map((s,i)=>'<label class="check"><input name="methods" type="checkbox" value="'+s.method_id+'" '+(i===0?"checked":"")+'>'+esc(s.method)+'</label>').join("")+'</div></div></div><div class="controls"><button class="primary" '+disabled(role()==="analyst")+'>Register sample</button></div></form>';
 const list=table(["Sample","Batch / product","Test","Progress","Spec. version","Status","Result",""],tests.map(t=>[
 '<strong>'+esc(t.sample)+'</strong>',esc(t.batch)+'<div class="sub">'+esc(t.product)+'</div>',esc(t.method),
 t.steps_done+"/"+t.steps_total+'<div class="progress"><i style="width:'+100*t.steps_done/t.steps_total+'%"></i></div>',
 "v"+t.spec_version,status(t.status),t.result==null?"—":esc(t.result+" "+t.unit)+"<div>"+outcome(t.outcome)+"</div>",btn("Open →","test",t.run_id,"link")
 ]));
 return metrics+'<div class="stack">'+panel("Test register","Open a test to see its pinned procedure and specification.",list)+panel("Register a sample","The active workflow and specification versions are captured at registration.",reg)+'</div>';
}
function testView(){
 const {info,steps,spec,result}=state.test;
 const current=steps.find(s=>!s.completed_at);
 const needed=current?.kind==="review"?"qa":"analyst";
 const header=panel(esc(info.sample)+" · "+esc(info.method),esc(info.product)+" — "+esc(info.batch),
 '<dl class="details">'+[["Workflow version","v"+info.workflow_version],["Specification version","v"+info.spec_version],["Acceptance limits",specRange(spec)],["Status",status(info.status)],["Measured result",result?esc(result.calculated_value+" "+spec.unit):"Not recorded"],["Evaluation",outcome(info.outcome)]].map(([k,v])=>'<div><dt>'+k+'</dt><dd>'+v+'</dd></div>').join("")+'</dl>',btn("← Test register","back-test"));
 const stepsHtml='<div class="workflow-list">'+steps.map((s,i)=>'<div class="step '+(s.completed_at?"done":s.id===current?.id?"current":"")+'"><span class="step-number">'+(s.completed_at?"✓":i+1)+'</span><div><h3>'+esc(s.label)+'</h3><p>'+esc(s.instructions)+'</p>'+(s.completed_at?'<p><strong>'+esc(s.completed_by)+'</strong> · '+esc(s.note)+(s.instrument?" · "+esc(s.instrument):"")+'</p>':'')+'</div>'+badge(s.completed_at?"Complete":s.id===current?.id?"Next":"Pending",s.completed_at?"green":s.id===current?.id?"blue":"")+'</div>').join("")+'</div>';
 let form;
 if(current){
  let extra="";
  if(current.kind==="equipment")extra='<label class="field full">Equipment<select name="instrument_id" required>'+state.data.instruments.map(i=>'<option value="'+i.id+'" '+(i.status==="Overdue"?"disabled":"")+'>'+esc(i.name+" · "+i.status)+'</option>').join("")+'</select></label>';
  if(current.kind==="measurement")extra=input("Raw measurement","raw_value","",'type="number" step="any" required')+'<div class="spec-card"><div class="caption">Calculation</div><strong>raw × '+esc(spec.factor)+' + '+esc(spec.offset)+'</strong><div class="sub">Compared with '+specRange(spec)+'</div></div>';
  if(current.kind==="review"&&info.outcome==="OUTSIDE")extra='<div class="notice warning">Result is outside specification. Acknowledge the flag and record a review note. This does not release the batch.</div><label class="check"><input name="acknowledge_oos" type="checkbox" required> I acknowledge the outside-specification result.</label>';
  form=panel("Next: "+esc(current.label),esc(current.instructions),noteRole(needed)+'<form id="finish-step"><div class="field-grid">'+extra+area("Observation / review note","note","",'required maxlength="500"')+'</div><div class="controls"><button class="primary" '+disabled(role()===needed)+'>Complete step</button></div></form>');
 }else form=panel("Reviewed test","The execution record and specification version remain linked to this result.",'<div class="notice">No further steps are required. This report is not a batch release decision.</div><div class="controls"><a class="primary" target="_blank" rel="noopener" href="/reports/test/'+info.run_id+'">Open printable test summary ↗</a></div>');
 return '<div class="stack">'+header+'<div class="two-col">'+panel("Execution sequence","The next pending step is determined by the saved procedure.",stepsHtml)+form+'</div></div>';
}
function changeFields(){
 return '<div class="field-grid">'+area("Reason for change","reason","",'required maxlength="500" placeholder="Describe the problem being addressed."')+area("Impact assessment","impact","",'required maxlength="500" placeholder="Which samples, calculations or reports could be affected?"')+'<label class="field">Risk level<select name="risk"><option>low</option><option selected>medium</option><option>high</option></select></label></div>';
}
function history(versions){return '<div class="history">'+versions.map(v=>badge("v"+v.version+" · "+v.state,v.state==="active"?"green":"")).join("")+'</div>';}
function workflowView(){
 const w=state.data.workflows.find(x=>x.id===state.workflow);
 const kinds=[["check","Checklist"],["equipment","Equipment"],["measurement","Measurement"],["review","Review"]];
 const select='<label class="field">Workflow<select id="workflow-select">'+options(state.data.workflows,state.workflow,x=>x.name)+'</select></label>';
 const items=state.draftSteps.map((s,i)=>'<div class="step"><span class="step-number">'+(i+1)+'</span><div class="step-body"><div class="field-grid"><label class="field">Step type<select data-step-field="kind" data-index="'+i+'">'+kinds.map(([k,l])=>'<option value="'+k+'" '+(k===s.kind?"selected":"")+'>'+l+'</option>').join("")+'</select></label><label class="field">Name<input data-step-field="label" data-index="'+i+'" maxlength="80" value="'+esc(s.label)+'"></label></div><label class="field" style="margin-top:8px">Instructions<textarea data-step-field="instructions" data-index="'+i+'" maxlength="500">'+esc(s.instructions)+'</textarea></label><div class="step-actions">'+btn("↑","move-up",i,"secondary",i>0)+btn("↓","move-down",i,"secondary",i<state.draftSteps.length-1)+btn("Remove","remove-step",i,"danger")+'</div></div></div>').join("");
 return '<div class="stack">'+panel("Select a procedure","Current versions are not edited directly.",select+'<div class="badge-line">'+history(w.versions)+'</div>')+'<div class="two-col">'+panel("Draft workflow · from v"+w.version,"Add, remove or reorder steps. One measurement and a final review are required.",'<div class="step-editor">'+items+'</div><div class="controls">'+btn("+ Add step","add-step")+btn("Reset draft","reset-workflow")+'</div>')+panel("Submit a change","The draft stays inactive until validation and QA review are complete.",noteRole("configurator")+'<form id="workflow-change">'+changeFields()+'<div class="controls"><button class="primary" '+disabled(role()==="configurator")+'>Submit workflow change</button></div></form>')+'</div></div>';
}
function specView(){
 const s=state.data.specifications.find(x=>x.id===state.spec);
 const select='<label class="field">Product / test<select id="spec-select">'+options(state.data.specifications,state.spec,x=>x.product+" · "+x.method)+'</select></label>';
 const versions=table(["Version","Status","Lower","Upper","Unit","Factor","Offset"],s.versions.map(v=>["v"+v.version,status(v.state),esc(v.lower_limit),esc(v.upper_limit),esc(v.unit),esc(v.factor),esc(v.offset)]));
 const form='<form id="spec-change"><div class="field-grid">'+input("Lower limit","lower_limit",s.lower_limit??"",'type="number" step="any"')+input("Upper limit","upper_limit",s.upper_limit??"",'type="number" step="any"')+input("Unit","unit",s.unit,'maxlength="20" required')+input("Calculation factor","factor",s.factor,'type="number" step="any" required')+input("Calculation offset","offset",s.offset,'type="number" step="any" required')+'</div><p class="helper">Blank limit means unbounded on that side. Formula: raw × factor + offset.</p>'+changeFields()+'<div class="controls"><button class="primary" '+disabled(role()==="configurator")+'>Submit specification change</button></div></form>';
 return '<div class="stack">'+panel("Select specification","Acceptance rules are associated with a product and test method.",select+'<div class="badge-line">'+badge("Active v"+s.version,"green")+'</div>')+'<div class="two-col">'+panel("Propose a revision","Fictional demonstration limits. Existing tests retain the configuration they started with.",noteRole("configurator")+form)+panel("Version history","Configuration revisions are kept rather than overwritten.",versions)+'</div></div>';
}
function changesView(){
 if(state.change)return changeView();
 return panel("Change register","Submitted changes need passing validation evidence, independent QA review and controlled implementation.",table(["Change","Type","Risk","Requester","Validation","Status",""],state.data.changes.map(c=>["CC-"+c.id,esc(c.kind),badge(c.risk,c.risk==="high"?"amber":""),esc(c.requester),c.checks_passed+"/"+c.checks_required,status(c.status),btn("Open →","change",c.id,"link")])));
}
function versionSummary(v,kind){
 if(kind==="workflow")return '<div class="workflow-list">'+v.steps.map(s=>'<div class="spec-card"><h3>'+s.position+'. '+esc(s.label)+'</h3><div class="sub">'+esc(s.kind)+" · "+esc(s.instructions)+'</div></div>').join("")+'</div>';
 return '<div class="spec-card"><div class="caption">Limits</div><strong>'+specRange(v)+'</strong><div class="sub">raw × '+esc(v.factor)+' + '+esc(v.offset)+'</div></div>';
}
function changeView(){
 const c=state.change;
 const top=panel("CC-"+c.id+" · "+esc(c.kind),esc(c.reason),'<dl class="details">'+[["Status",status(c.status)],["Risk",badge(c.risk)],["Requested by",esc(c.requester)],["Reviewed by",esc(c.reviewer)],["Impact",esc(c.impact)],["Review note",esc(c.review_note)]].map(([k,v])=>'<div><dt>'+k+'</dt><dd>'+v+'</dd></div>').join("")+'</dl>',btn("← Change register","back-change"));
 const comparison=panel("Proposed configuration","Compare the version in use at submission with the draft.",'<div class="comparison"><div><h3>Base v'+c.before.version+'</h3><div class="spacer"></div>'+versionSummary(c.before,c.kind)+'</div><div><h3>Proposed v'+c.after.version+'</h3><div class="spacer"></div>'+versionSummary(c.after,c.kind)+'</div></div>');
 const checks=panel("Validation evidence","These are manual example test records, not certification of a validated system.",'<div class="stack">'+c.checks.map(v=>'<div class="case"><div class="panel-head"><h3>'+esc(v.title)+'</h3>'+status(v.outcome||"Pending")+'</div><p>Expected: '+esc(v.expected)+'</p>'+(c.status==="submitted"?'<form class="validation" data-check="'+v.id+'"><label class="field">Outcome<select name="outcome"><option value="pass" '+(v.outcome==="pass"?"selected":"")+'>Pass</option><option value="fail" '+(v.outcome==="fail"?"selected":"")+'>Fail</option></select></label>'+input("Evidence","evidence",v.evidence??"",'required maxlength="500" placeholder="Record actual observations"')+'<button class="secondary" '+disabled(["analyst","configurator"].includes(role()))+'>Save evidence</button></form>':'<p>'+esc(v.evidence||"No evidence recorded")+' · '+esc(v.tester)+'</p>')+'</div>').join("")+'</div>');
 let action="";
 if(c.status==="submitted")action=panel("Independent review","All validation checks must pass before approval.",noteRole("qa")+'<form id="review-change"><div class="field-grid"><label class="field">Decision<select name="decision"><option value="approved">Approve</option><option value="rejected">Reject</option></select></label>'+area("Review note","note","",'required maxlength="500"')+'</div><div class="controls"><button class="primary" '+disabled(role()==="qa")+'>Record review</button></div></form>');
 else if(c.status==="approved")action=panel("Implementation","Activation retires the old version for future tests. Already registered tests are unaffected.",noteRole("configurator")+'<div class="controls">'+btn("Activate approved version","implement",c.id,"primary",role()==="configurator")+'</div>');
 else action=panel("Change closed",c.status==="implemented"?"The revision is active for new tests; older test records still reference their original configuration.":"The rejected draft was not activated.",'<div class="notice">'+esc(c.status)+'</div>');
 return '<div class="stack">'+top+comparison+checks+action+'</div>';
}
function reportsView(){
 const r=state.report;
 const select='<label class="field">Saved report<select id="report-select">'+state.data.reports.map(x=>'<option value="'+x.id+'" '+(x.id===state.reportKey?"selected":"")+'>'+esc(x.name)+'</option>').join("")+'</select></label>';
 return '<div class="stack">'+panel("Available reports","Queries run directly against the relational database.",select)+(r?panel(esc(r.name),r.rows.length+" records",'<pre class="sql">'+esc(r.sql)+'</pre>'+table(r.columns,r.rows.map(row=>r.columns.map(c=>esc(row[c])))),'<a class="secondary" href="/reports/'+state.reportKey+'.csv">Export CSV ↓</a>'):"")+'</div>';
}
async function perform(fn,success){
 if(state.busy)return;
 state.busy=true;message("");
 try{await fn();await load();message(success||"Saved.");}
 catch(e){message(e.message,true);}finally{state.busy=false;render();}
}
$("actor").addEventListener("change",e=>{state.actor=Number(e.target.value);message("");render();});
$("navigation").addEventListener("click",e=>{const b=e.target.closest("[data-nav]");if(b&&!state.busy)navigate(b.dataset.nav);});
$("page").addEventListener("change",async e=>{
 const t=e.target;
 if(t.dataset.stepField)state.draftSteps[Number(t.dataset.index)][t.dataset.stepField]=t.value;
 if(t.id==="batch"){state.batch=Number(t.value);render();}
 if(t.id==="workflow-select"){chooseWorkflow(Number(t.value));render();}
 if(t.id==="spec-select"){state.spec=Number(t.value);render();}
 if(t.id==="report-select"){
  state.reportKey=t.value;try{state.report=await get("/api/reports/"+state.reportKey);render();}catch(err){message(err.message,true);}
 }
});
$("page").addEventListener("input",e=>{
 const t=e.target;
 if(t.name==="code")state.sampleCode=t.value;
 if(t.dataset.stepField)state.draftSteps[Number(t.dataset.index)][t.dataset.stepField]=t.value;
});
$("page").addEventListener("click",async e=>{
 const b=e.target.closest("[data-action]");if(!b||state.busy)return;
 const i=Number(b.dataset.id);
 try{
  switch(b.dataset.action){
  case "test":state.test=await get("/api/tests/"+i);render();break;
  case "back-test":state.test=null;render();break;
  case "change":state.change=await get("/api/changes/"+i);render();break;
  case "back-change":state.change=null;render();break;
  case "add-step":state.draftSteps.splice(Math.max(0,state.draftSteps.length-1),0,{kind:"check",label:"New check",instructions:"Enter instruction"});render();break;
  case "remove-step":state.draftSteps.splice(i,1);render();break;
  case "move-up":if(i>0){[state.draftSteps[i-1],state.draftSteps[i]]=[state.draftSteps[i],state.draftSteps[i-1]];render();}break;
  case "move-down":if(i<state.draftSteps.length-1){[state.draftSteps[i+1],state.draftSteps[i]]=[state.draftSteps[i],state.draftSteps[i+1]];render();}break;
  case "reset-workflow":chooseWorkflow(state.workflow);render();break;
  case "implement":await perform(async()=>{state.change=await post("/api/changes/"+i+"/implement",{});},"Approved version activated.");break;
  }
 }catch(err){message(err.message,true);}
});
$("page").addEventListener("submit",async e=>{
 e.preventDefault();if(state.busy)return;
 const form=e.target,f=new FormData(form),d=Object.fromEntries(f.entries());
 if(form.id==="register")await perform(async()=>{await post("/api/samples",{code:d.code,batch_id:Number(d.batch_id),methods:f.getAll("methods").map(Number)});state.sampleCode="";},"Sample registered.");
 else if(form.id==="finish-step")await perform(async()=>{const step=state.test.steps.find(s=>!s.completed_at);state.test=await post("/api/tests/"+state.test.info.run_id+"/step",{...d,step_id:step.id,instrument_id:d.instrument_id?Number(d.instrument_id):null,acknowledge_oos:f.has("acknowledge_oos")});},"Step completed.");
 else if(form.id==="workflow-change"||form.id==="spec-change")await perform(async()=>{
  const workflow=form.id==="workflow-change";const r=await post("/api/changes",{...d,kind:workflow?"workflow":"specification",target_id:workflow?state.workflow:state.spec,base_id:workflow?state.workflowVersion:state.data.specifications.find(s=>s.id===state.spec).active_id,steps:workflow?state.draftSteps:undefined});
  state.page="changes";state.change=await get("/api/changes/"+r.id);
 },"Change submitted for validation.");
 else if(form.classList.contains("validation"))await perform(async()=>{state.change=await post("/api/changes/"+state.change.id+"/validate",{...d,check_id:Number(form.dataset.check)});},"Validation evidence saved.");
 else if(form.id==="review-change")await perform(async()=>{state.change=await post("/api/changes/"+state.change.id+"/review",d);},"Review recorded.");
});
load().then(render).catch(e=>message(e.message,true));
