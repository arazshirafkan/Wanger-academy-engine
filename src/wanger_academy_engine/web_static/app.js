let lang="fa",view="dashboard",selectedProject=null,selectedDocument=null;
const $=s=>document.querySelector(s);
const words={
fa:{dashboard:"داشبورد",projects:"پروژه‌ها",project:"فضای کاری پروژه",research:"تحقیق",scripts:"اسکریپت",storyboard:"استوری‌بورد",media:"کتابخانه رسانه",narration:"نریشن",render:"رندر",settings:"تنظیمات",active:"پروژه فعال",archived:"بایگانی",completed:"تکمیل‌شده",progress:"پیشرفت میانگین",recent:"پروژه‌های اخیر",new:"پروژه جدید",empty:"موردی ثبت نشده است.",title:"عنوان",search:"جست‌وجو در منابع...",archive:"بایگانی",tasks:"وظایف",addTask:"افزودن وظیفه",blockers:"موانع",addBlocker:"ثبت مانع",events:"تاریخچه",taskTitle:"عنوان وظیفه",description:"شرح",resolve:"رفع مانع",back:"بازگشت",save:"ذخیره",status:"وضعیت",on_hold:"متوقف",on_holdStatus:"متوقف",documents:"اسناد و متن‌ها",createScript:"ساخت اسکریپت از طرح تأییدشده",plans:"طرح‌های آموزشی",scriptsList:"اسکریپت‌ها",boards:"استوری‌بوردها",assets:"دارایی‌های رسانه‌ای",tracks:"ترک‌های نریشن",open:"باز کردن",createBoard:"ساخت استوری‌بورد",createNarration:"ساخت نریشن از نسخه",revision:"ثبت نسخه جدید",quality:"کنترل کیفیت",doi:"شناسه DOI",importDoi:"دریافت اطلاعات DOI",jobs:"وضعیت صف رندر",manifest:"مسیر فایل manifest در فضای مدیریت‌شده",enqueue:"قرار دادن در صف",key:"کلید API",setKey:"ذخیره کلید",configured:"تنظیم شده",notConfigured:"تنظیم نشده",settingsNote:"کلیدها در keyring سیستم‌عامل ذخیره می‌شوند؛ مقدار آن‌ها نمایش داده نمی‌شود.",error:"خطا",projectStatus:"وضعیت پروژه",draft:"پیش‌نویس",in_review:"در بازبینی",approved:"تأییدشده",activeStatus:"فعال",completedStatus:"تکمیل‌شده",paused:"متوقف",emptySections:"بخش متنی ندارد.",revisionNote:"یادداشت نسخه",start:"شروع",done:"انجام شد"},
en:{dashboard:"Dashboard",projects:"Projects",project:"Project workspace",research:"Research",scripts:"Scripts",storyboard:"Storyboard",media:"Media library",narration:"Narration",render:"Rendering",settings:"Settings",active:"Active projects",archived:"Archived",completed:"Completed",progress:"Average progress",recent:"Recent projects",new:"New project",empty:"Nothing here yet.",title:"Title",search:"Search sources...",archive:"Archive",tasks:"Tasks",addTask:"Add task",blockers:"Blockers",addBlocker:"Add blocker",events:"History",taskTitle:"Task title",description:"Description",resolve:"Resolve",back:"Back",save:"Save",status:"Status",on_hold:"On hold",on_holdStatus:"On hold",documents:"Documents and scripts",createScript:"Create script from approved plan",plans:"Educational plans",scriptsList:"Scripts",boards:"Storyboards",assets:"Media assets",tracks:"Narration tracks",open:"Open",createBoard:"Create storyboard",createNarration:"Create narration from revision",revision:"Create revision",quality:"Quality review",doi:"DOI",importDoi:"Import DOI metadata",jobs:"Render queue",manifest:"Managed render manifest path",enqueue:"Queue render",key:"API key",setKey:"Save key",configured:"Configured",notConfigured:"Not configured",settingsNote:"Keys are stored in the operating-system keyring. Their values are never displayed.",error:"Error",projectStatus:"Project status",draft:"Draft",in_review:"In review",approved:"Approved",activeStatus:"Active",completedStatus:"Completed",paused:"Paused",emptySections:"No document sections.",revisionNote:"Revision note",start:"Start",done:"Done"}
};
const t=k=>words[lang][k]||k;
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
async function api(url,opts={}){const r=await fetch(url,{headers:{"Content-Type":"application/json",...(opts.headers||{})},...opts});if(!r.ok){let e={};try{e=await r.json()}catch{}const error=Error(e.detail||("HTTP "+r.status));error.status=r.status;throw error}return r.status===204?null:r.json()}
function panel(title,body){return '<section class="panel"><h2>'+esc(title)+'</h2>'+body+'</section>'}
function metric(a,b){return '<article class="card"><div class="metric-label">'+a+'</div><div class="metric">'+b+'</div></article>'}
function projectRows(items){if(!items.length)return '<div class="empty">'+t("empty")+'</div>';return '<div class="project-list">'+items.map(p=>'<article class="project"><div><h3>'+esc(p.title)+'</h3><div class="muted">'+esc(p.topic||"")+'</div></div><div class="meta"><span>'+p.progress+'%</span><div class="progress"><i style="width:'+p.progress+'%"></i></div><span>'+esc(t(p.status)||p.status)+'</span><button data-open="'+p.id+'">'+t("open")+'</button><button data-archive="'+p.id+'">'+t("archive")+'</button></div></article>').join("")+'</div>'}
function sourceRows(items){if(!items.length)return '<div class="empty">'+t("empty")+'</div>';return '<table class="table"><thead><tr><th>'+t("title")+'</th><th>DOI</th><th>Type</th></tr></thead><tbody>'+items.map(s=>'<tr><td>'+esc(s.title)+'</td><td>'+esc(s.doi||"")+'</td><td>'+esc(s.type)+'</td></tr>').join("")+'</tbody></table>'}
function stageOptions(){return '<option value="research">research</option><option value="writing">writing</option><option value="production">production</option><option value="review">review</option><option value="publication">publication</option>'}
function statusOptions(current){return ["active","on_hold","completed"].map(s=>'<option value="'+s+'" '+(current===s?"selected":"")+'>'+esc(t(s+"Status"))+'</option>').join("")}
async function renderAuth(){
 const status=await api("/api/auth/bootstrap/status");
 const heading=status.required?(lang==="fa"?"ساخت حساب مالک":"Create owner account"):(lang==="fa"?"ورود به وانگر آکادمی":"Sign in to Wanger Academy");
 const help=status.required?(lang==="fa"?"این اولین حساب و مدیر اصلی فضای کاری خواهد بود.":"This first account will own and administer this workspace."):(lang==="fa"?"برای ادامه وارد حساب خود شوید.":"Sign in to continue.");
 $("#heading").textContent=heading;
 $("#content").innerHTML='<section class="panel auth-panel"><h2>'+esc(heading)+'</h2><p class="muted">'+esc(help)+'</p><form id="auth-form"><label>Email<input name="email" type="email" autocomplete="username" required maxlength="254"></label><label>'+(lang==="fa"?"گذرواژه":"Password")+'<input name="password" type="password" autocomplete="'+(status.required?"new-password":"current-password")+'" minlength="12" maxlength="1024" required></label><button class="primary" type="submit">'+(status.required?(lang==="fa"?"ایجاد حساب مالک":"Create owner account"):(lang==="fa"?"ورود":"Sign in"))+'</button><p id="auth-error" role="alert"></p></form></section>';
 $("#auth-form").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{await api(status.required?"/api/auth/bootstrap":"/api/auth/login",{method:"POST",body:JSON.stringify({email:f.get("email"),password:f.get("password")})});render()}catch(error){$("#auth-error").textContent=error.message}};
}
async function ensureProject(){if(selectedProject)return selectedProject;const items=await api("/api/projects");if(items.length){selectedProject=items[0].id;return selectedProject}throw Error(lang==="fa"?"ابتدا یک پروژه بسازید.":"Create a project first.")}
async function render(){
 document.documentElement.lang=lang;document.documentElement.dir=lang==="fa"?"rtl":"ltr";$("#lang").textContent=lang==="fa"?"EN":"فا";$("#heading").textContent=t(view);
 document.querySelectorAll("nav button").forEach(b=>{b.classList.toggle("active",b.dataset.view===view);b.textContent=t(b.dataset.view)});
 const c=$("#content");
 try{const me=await api("/api/auth/me");$("#account").textContent=me.email;$("#logout").hidden=false;$("#logout").onclick=async()=>{await api("/api/auth/logout",{method:"POST"});render()}}catch(error){if(error.status===401){$("#account").textContent="";$("#logout").hidden=true;await renderAuth();return}throw error}
 try{
  if(view==="dashboard"){
   const d=await api("/api/dashboard");
   c.innerHTML='<div class="cards">'+metric(t("active"),d.active_projects)+metric(t("archived"),d.archived_projects)+metric(t("completed"),d.completed_projects)+metric(t("progress"),d.average_progress+"%")+'</div><section class="panel"><div class="panel-head"><h2>'+t("recent")+'</h2><button class="primary" id="add">'+t("new")+'</button></div>'+projectRows(d.recent_projects)+'</section>';
   $("#add").onclick=()=>$("#new-project").showModal();
  }else if(view==="projects"){
   const p=await api("/api/projects");
   c.innerHTML='<section class="panel"><div class="panel-head"><h2>'+t("projects")+'</h2><button class="primary" id="add">'+t("new")+'</button></div>'+projectRows(p)+'</section>';
   $("#add").onclick=()=>$("#new-project").showModal();
  }else if(view==="project"){
   await renderProject(c);
  }else if(view==="research"){
   const p=await api("/api/research/sources");
   c.innerHTML=panel(t("research"),'<form id="doi-form" class="toolbar"><input name="doi" placeholder="10.xxxx/xxxxx" required maxlength="300"><button class="primary">'+t("importDoi")+'</button></form><input id="q" class="search" placeholder="'+t("search")+'"><div id="sources">'+sourceRows(p)+'</div>');
   $("#q").oninput=async e=>$("#sources").innerHTML=sourceRows(await api("/api/research/sources?query="+encodeURIComponent(e.target.value)));
   $("#doi-form").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{const result=await api("/api/research/intake/doi",{method:"POST",body:JSON.stringify({doi:f.get("doi")})});showToast("Imported: "+result.provider);render()}catch(x){showToast(x.message)}};
  }else if(["scripts","storyboard","media","narration"].includes(view)){
   await renderModuleList(c,view);
  }else if(view==="render"){
   const d=await api("/api/render/jobs");
   c.innerHTML=panel(t("jobs"),'<pre>'+esc(JSON.stringify(d.counts,null,2))+'</pre><form id="render-form"><label>'+t("manifest")+'<input name="manifest_path" required maxlength="500" placeholder="renders/project.render.json"></label><button class="primary">'+t("enqueue")+'</button></form><p class="muted">'+(lang==="fa"?"فایل manifest باید قبلاً در فضای فایل مدیریت‌شده قرار گرفته باشد. Worker جداگانه باید فعال باشد.":"The manifest must already exist in managed storage. A separate worker process must be running.")+'</p>');
   $("#render-form").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{const j=await api("/api/render/jobs",{method:"POST",body:JSON.stringify({manifest_path:f.get("manifest_path")})});showToast("Queued: "+j.job_id);render()}catch(x){showToast(x.message)}};
  }else if(view==="settings"){
   await renderSettings(c);
  }else{
   c.innerHTML=panel(t(view),'<p>'+t("empty")+'</p>');
  }
 }catch(e){c.innerHTML='<div class="panel empty" role="alert"><strong>'+t("error")+':</strong> '+esc(e.message)+'</div>'}
}
async function renderProject(c){
 const [p,w,ws]=await Promise.all([api("/api/projects/"+selectedProject),api("/api/projects/"+selectedProject+"/workflow"),api("/api/projects/"+selectedProject+"/workspace")]);
 let html='<section class="panel"><div class="panel-head"><div><h2>'+esc(p.title)+'</h2><p class="muted">'+p.progress+'% · '+w.progress.total_tasks+' tasks · '+w.progress.open_blockers+' open blockers</p></div><button id="back">'+t("back")+'</button></div><form id="project-status" class="toolbar"><label>'+t("projectStatus")+'<select name="status">'+statusOptions(p.status)+'</select></label><button class="primary">'+t("save")+'</button></form><div class="project-list">';
 w.progress.stages.forEach(s=>{html+='<div class="project"><strong>'+esc(s.stage_type)+'</strong><span>'+s.progress_percent+'%</span><span class="muted">'+s.completed_tasks+'/'+s.total_tasks+'</span></div>'});
 html+='</div></section>';
 html+=panel(t("documents"),ws.documents.length?'<div class="project-list">'+ws.documents.map(d=>'<article class="project"><div><strong>'+esc(d.title)+'</strong><div class="muted">'+esc(d.language)+' · '+esc(d.type)+' · '+d.sections+' sections</div></div><button data-document="'+d.id+'">'+t("open")+'</button></article>').join("")+'</div>':'<div class="empty">'+t("empty")+'</div>');
 html+=panel(t("plans"),'<div class="project-list">'+ws.plans.map(p=>'<div class="project"><span>'+esc(p.title)+' · '+esc(p.language)+' · '+esc(p.status)+'</span></div>').join("")+'</div><form id="script-create" class="toolbar"><select name="plan_id">'+ws.plans.filter(p=>p.status==="approved").map(p=>'<option value="'+p.id+'">'+esc(p.title)+' ('+esc(p.language)+')</option>').join("")+'</select><button class="primary" '+(!ws.plans.some(p=>p.status==="approved")?'disabled':'')+'>'+t("createScript")+'</button></form>');
 html+=panel(t("scriptsList"),ws.scripts.length?'<div class="project-list">'+ws.scripts.map(s=>'<article class="project"><span>'+esc(s.status)+' · '+esc(s.id.slice(0,8))+'</span><button data-document="'+s.document_id+'">'+t("open")+'</button>'+(s.status==="draft"?'<button data-script="'+s.id+'" data-script-status="in_review">Review</button>':s.status==="in_review"?'<button data-script="'+s.id+'" data-script-status="approved">Approve</button>':'')+'</article>').join("")+'</div>':'<div class="empty">'+t("empty")+'</div>');
 html+=panel(t("boards"),'<div class="project-list">'+ws.storyboards.map(b=>'<div class="project"><span>'+esc(b.title)+' · '+esc(b.status)+'</span><button data-board="'+b.id+'">'+t("open")+'</button></div>').join("")+'</div><form id="board-create" class="toolbar"><select name="script_id">'+ws.scripts.filter(s=>s.status==="approved").map(s=>'<option value="'+s.id+'">'+esc(s.id.slice(0,8))+'</option>').join("")+'</select><input name="title" placeholder="'+t("title")+'" required><button class="primary" '+(!ws.scripts.some(s=>s.status==="approved")?'disabled':'')+'>'+t("createBoard")+'</button></form>');
 html+=panel(t("tracks"),'<div class="project-list">'+ws.narration_tracks.map(n=>'<div class="project"><span>'+esc(n.title)+' · '+esc(n.status)+' · '+esc(n.language)+'</span><button data-track="'+n.id+'">'+t("open")+'</button></div>').join("")+'</div><span class="muted">'+(lang==="fa"?"برای ساخت نریشن، ابتدا یک نسخه از سند ثبت کنید.":"Create a document revision before creating narration.")+'</span>');
 html+=panel(t("assets"),ws.assets.length?'<div class="project-list">'+ws.assets.map(a=>'<div class="project"><span>'+esc(a.title)+' · '+esc(a.type)+' · '+esc(a.rights_status)+'</span></div>').join("")+'</div>':'<div class="empty">'+t("empty")+'</div>');
 html+=panel(t("tasks"),'<form id="task-form" class="toolbar"><select name="stage_type">'+stageOptions()+'</select><input name="title" placeholder="'+t("taskTitle")+'" required maxlength="200"><button class="primary">'+t("addTask")+'</button></form><div class="project-list">'+w.tasks.map(x=>'<article class="project"><div><strong>'+esc(x.title)+'</strong><div class="muted">'+esc(x.stage_type)+' · '+esc(x.priority)+'</div></div><div class="meta"><span>'+esc(x.status)+'</span><button data-task="'+x.id+'" data-status="in_progress">'+t("start")+'</button><button data-task="'+x.id+'" data-status="completed">'+t("done")+'</button></div></article>').join("")+'</div>');
 html+=panel(t("blockers"),'<form id="blocker-form" class="toolbar"><select name="stage_type">'+stageOptions()+'</select><input name="description" placeholder="'+t("description")+'" required><button class="primary">'+t("addBlocker")+'</button></form>'+w.blockers.map(b=>'<div class="project"><span>'+esc(b.description)+' · '+esc(b.stage_type)+'</span>'+(b.resolved?'<span>Resolved</span>':'<button data-blocker="'+b.id+'">'+t("resolve")+'</button>')+'</div>').join(""));
 html+=panel(t("events"),w.events.map(e=>'<div class="project"><span>'+esc(e.event_type)+' · '+esc(e.entity_type)+'</span><span class="muted">'+esc(e.occurred_at)+'</span></div>').join(""));
 c.innerHTML=html;
 $("#back").onclick=()=>{view="projects";render()};
 $("#project-status").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{await api("/api/projects/"+selectedProject,{method:"PATCH",body:JSON.stringify({status:f.get("status")})});showToast(t("save"));render()}catch(x){showToast(x.message)}};
 $("#script-create").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{await api("/api/projects/"+selectedProject+"/scripts",{method:"POST",body:JSON.stringify({plan_id:f.get("plan_id")})});render()}catch(x){showToast(x.message)}};
 $("#board-create").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{await api("/api/projects/"+selectedProject+"/storyboards",{method:"POST",body:JSON.stringify({script_id:f.get("script_id"),title:f.get("title")})});render()}catch(x){showToast(x.message)}};
 $("#task-form").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{await api("/api/projects/"+selectedProject+"/tasks",{method:"POST",body:JSON.stringify({stage_type:f.get("stage_type"),title:f.get("title")})});render()}catch(x){showToast(x.message)}};
 $("#blocker-form").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{await api("/api/projects/"+selectedProject+"/blockers",{method:"POST",body:JSON.stringify({stage_type:f.get("stage_type"),description:f.get("description")})});render()}catch(x){showToast(x.message)}};
}
async function renderDocument(id){
 const d=await api("/api/documents/"+id);selectedDocument=id;
 let html='<section class="panel"><div class="panel-head"><h2>'+esc(d.document.title)+'</h2><button id="doc-back">'+t("back")+'</button></div>';
 if(!d.sections.length)html+='<p>'+t("emptySections")+'</p>';
 d.sections.forEach(s=>{html+='<form class="section-editor" data-section="'+s.id+'"><label>'+esc(s.title)+'<textarea name="body" rows="8" maxlength="200000">'+esc(s.body)+'</textarea></label><button class="primary">'+t("save")+'</button><small class="muted">'+s.citations.length+' citations</small></form>'});
 html+='<form id="revision-form" class="toolbar"><input name="change_note" placeholder="'+t("revisionNote")+'"><button class="primary">'+t("revision")+'</button></form><h3>'+t("revision")+'</h3>'+d.revisions.map(r=>'<div class="project"><span>#'+r.number+' · '+esc(r.change_note||"")+'</span><button data-quality="'+r.id+'">'+t("quality")+'</button></div>').join("")+'</section>';
 $("#content").innerHTML=html;$("#heading").textContent=d.document.title;$("#doc-back").onclick=()=>render();
 document.querySelectorAll(".section-editor").forEach(form=>form.onsubmit=async e=>{e.preventDefault();const fd=new FormData(form);try{await api("/api/sections/"+form.dataset.section,{method:"PATCH",body:JSON.stringify({body:fd.get("body")})});showToast(t("save"))}catch(x){showToast(x.message)}});
 $("#revision-form").onsubmit=async e=>{e.preventDefault();const fd=new FormData(e.target);try{await api("/api/documents/"+id+"/revisions",{method:"POST",body:JSON.stringify({change_note:fd.get("change_note")||null})});renderDocument(id)}catch(x){showToast(x.message)}};
}
async function renderModuleList(c,module){
 const projectId=await ensureProject();
 const path={scripts:"scripts",storyboard:"storyboards",media:"workspace",narration:"narration"}[module];
 const data=await api("/api/projects/"+projectId+"/"+path);
 const rows=module==="scripts"?data.map(x=>'<div class="project"><span>'+esc(x.status)+' · '+esc(x.id.slice(0,8))+'</span><button data-document="'+x.document_id+'">'+t("open")+'</button></div>'):module==="storyboard"?data.map(x=>'<div class="project"><span>'+esc(x.title)+' · '+esc(x.status)+'</span><button data-board="'+x.id+'">'+t("open")+'</button></div>'):module==="narration"?data.map(x=>'<div class="project"><span>'+esc(x.title)+' · '+esc(x.status)+' · '+x.segments+' segments</span><button data-track="'+x.id+'">'+t("open")+'</button></div>'):data.assets.map(x=>'<div class="project"><span>'+esc(x.title)+' · '+esc(x.type)+' · '+esc(x.rights_status)+'</span><span class="muted">'+esc(x.sha256||"")+'</span></div>');
 c.innerHTML=panel(t(module),rows.join("")||'<div class="empty">'+t("empty")+'</div>');
}
async function renderBoard(id){
 const b=await api("/api/storyboards/"+id);
 let html='<section class="panel"><div class="panel-head"><h2>'+esc(b.title)+'</h2><button id="board-back">'+t("back")+'</button></div><h3>Scenes</h3>'+b.scenes.map(s=>'<article class="project"><strong>'+esc(s.title)+'</strong><p>'+esc(s.visual_brief)+'</p><small>'+esc(s.key)+' · '+s.position+'</small></article>').join("")+'<form id="scene-form" class="toolbar"><select name="section_id">'+b.sections.map(s=>'<option value="'+s.id+'">'+esc(s.key)+' · '+esc(s.title)+'</option>').join("")+'</select><input name="scene_key" placeholder="scene-key" required maxlength="100"><input name="title" placeholder="'+t("title")+'" required maxlength="300"><input name="visual_brief" placeholder="Visual brief" required maxlength="4000"><input name="shot_type" value="medium" maxlength="100"><button class="primary">'+t("save")+'</button></form><h3>Readiness</h3>'+b.readiness.map(x=>'<p>'+esc(x.severity)+': '+esc(x.message||x.code)+'</p>').join("")+'</section>';
 $("#content").innerHTML=html;$("#board-back").onclick=()=>render();
 $("#scene-form").onsubmit=async e=>{e.preventDefault();const fd=new FormData(e.target);try{await api("/api/storyboards/"+id+"/scenes",{method:"POST",body:JSON.stringify({section_id:fd.get("section_id"),scene_key:fd.get("scene_key"),title:fd.get("title"),visual_brief:fd.get("visual_brief"),shot_type:fd.get("shot_type")||"medium",position:b.scenes.length})});renderBoard(id)}catch(x){showToast(x.message)}};
}
async function renderTrack(id){
 const n=await api("/api/narration/"+id);
 let html='<section class="panel"><div class="panel-head"><h2>'+esc(n.title)+'</h2><button id="track-back">'+t("back")+'</button></div>'+n.segments.map(s=>'<article class="project"><div><strong>'+esc(s.title)+'</strong><p>'+esc(s.text)+'</p></div><form class="timing-form" data-segment="'+s.id+'"><input type="number" name="start_ms" min="0" value="'+s.start_ms+'"><input type="number" name="end_ms" min="1" value="'+s.end_ms+'"><button>'+t("save")+'</button></form></article>').join("")+'<h3>Readiness</h3>'+n.readiness.map(x=>'<p>'+esc(x.severity)+': '+esc(x.message)+'</p>').join("")+'<button id="subtitles">SRT</button><pre id="subtitle-output"></pre></section>';
 $("#content").innerHTML=html;$("#track-back").onclick=()=>render();
 document.querySelectorAll("[data-track-status]").forEach(button=>button.onclick=async()=>{try{await api("/api/narration/"+id+"/status",{method:"PATCH",body:JSON.stringify({status:button.dataset.trackStatus})});renderTrack(id)}catch(x){showToast(x.message)}});
 document.querySelectorAll(".timing-form").forEach(form=>form.onsubmit=async e=>{e.preventDefault();const fd=new FormData(form);try{await api("/api/narration/"+id+"/segments/"+form.dataset.segment+"/timing",{method:"PATCH",body:JSON.stringify({start_ms:Number(fd.get("start_ms")),end_ms:Number(fd.get("end_ms"))})});showToast(t("save"))}catch(x){showToast(x.message)}});
 $("#subtitles").onclick=async()=>{try{const out=await api("/api/narration/"+id+"/subtitles?format=srt");$("#subtitle-output").textContent=out.content}catch(x){showToast(x.message)}};
}
async function renderSettings(c){
 const s=await api("/api/settings");
 let html='<p>'+esc(s.account.email)+' · '+esc(s.account.role)+'</p><p>'+esc(s.web.mode)+' · '+(s.files.encrypted_at_rest?"Encrypted":"Not encrypted")+'</p><pre>'+esc(JSON.stringify(s.jobs,null,2))+'</pre><p class="muted">'+t("settingsNote")+'</p><form id="key-form"><label>'+t("key")+'<input name="api_key" type="password" minlength="1" maxlength="4096" required autocomplete="off"></label><button class="primary">'+t("setKey")+'</button></form><p id="key-status"></p>';
 c.innerHTML=panel(t("settings"),html);
 try{const key=await api("/api/admin/api-keys/openai-compatible");$("#key-status").textContent=key.configured?t("configured"):t("notConfigured")}catch(e){$("#key-status").textContent=e.message}
 $("#key-form").onsubmit=async e=>{e.preventDefault();const fd=new FormData(e.target);try{await api("/api/admin/api-keys/openai-compatible",{method:"PUT",body:JSON.stringify({api_key:fd.get("api_key")})});e.target.reset();$("#key-status").textContent=t("configured");showToast(t("save"))}catch(x){showToast(x.message)}};
}
function showToast(message){$("#toast").textContent=message;$("#toast").classList.add("show");setTimeout(()=>$("#toast").classList.remove("show"),2600)}
$("#project-form").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{await api("/api/projects",{method:"POST",body:JSON.stringify({title:f.get("title"),topic:f.get("topic")||null,summary:f.get("summary")||null,languages:f.getAll("languages")})});$("#new-project").close();e.target.reset();render()}catch(x){showToast(x.message)}};
$("#cancel").onclick=()=>$("#new-project").close();
$("#content").addEventListener("click",async e=>{
 const scriptStatus=e.target.closest("[data-script]");if(scriptStatus){try{await api("/api/projects/"+selectedProject+"/scripts/"+scriptStatus.dataset.script,{method:"PATCH",body:JSON.stringify({status:scriptStatus.dataset.scriptStatus})});render()}catch(x){showToast(x.message)}return}
 const makeNarration=e.target.closest("[data-create-narration]");if(makeNarration){try{await api("/api/projects/"+selectedProject+"/narration",{method:"POST",body:JSON.stringify({revision_id:makeNarration.dataset.createNarration})});showToast(t("save"));render()}catch(x){showToast(x.message)}return}
 const open=e.target.closest("[data-open]");if(open){selectedProject=open.dataset.open;view="project";render();return}
 const doc=e.target.closest("[data-document]");if(doc){try{await renderDocument(doc.dataset.document)}catch(x){showToast(x.message)}return}
 const board=e.target.closest("[data-board]");if(board){try{await renderBoard(board.dataset.board)}catch(x){showToast(x.message)}return}
 const track=e.target.closest("[data-track]");if(track){try{await renderTrack(track.dataset.track)}catch(x){showToast(x.message)}return}
 const quality=e.target.closest("[data-quality]");if(quality){try{const q=await api("/api/revisions/"+quality.dataset.quality+"/quality");showToast(q.findings.length+" quality findings")}catch(x){showToast(x.message)}return}
 const task=e.target.closest("[data-task]");if(task){try{await api("/api/tasks/"+task.dataset.task,{method:"PATCH",body:JSON.stringify({status:task.dataset.status})});render()}catch(x){showToast(x.message)}return}
 const blocker=e.target.closest("[data-blocker]");if(blocker){try{await api("/api/blockers/"+blocker.dataset.blocker+"/resolve",{method:"POST",body:JSON.stringify({resolution_note:"Resolved from web interface"})});render()}catch(x){showToast(x.message)}return}
 const archive=e.target.closest("[data-archive]");if(archive){try{await api("/api/projects/"+archive.dataset.archive+"/archive",{method:"POST"});render()}catch(x){showToast(x.message)}}
});
document.querySelectorAll("nav button").forEach(b=>b.onclick=()=>{view=b.dataset.view;render()});
$("#lang").onclick=()=>{lang=lang==="fa"?"en":"fa";render()};
render();
