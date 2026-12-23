let lang="fa",view="dashboard",selectedProject=null;
const $=s=>document.querySelector(s);
const words={
fa:{dashboard:"داشبورد مرکزی",projects:"پروژه‌ها",project:"جزئیات پروژه",research:"منابع تحقیق",scripts:"اسکریپت‌ها",storyboard:"استوری‌بورد",media:"رسانه‌ها",publishing:"انتشار",reports:"گزارش‌ها",active:"پروژه‌های فعال",archived:"بایگانی‌شده",completed:"تکمیل‌شده",progress:"میانگین پیشرفت",recent:"پروژه‌های اخیر",new:"پروژه جدید",empty:"هنوز پروژه‌ای ایجاد نشده است.",soon:"این بخش در مراحل بعدی فاز ۱۲.۵ به قابلیت‌های عملیاتی متصل می‌شود.",title:"عنوان",search:"جست‌وجو در منابع...",archive:"بایگانی",tasks:"وظایف",addTask:"افزودن وظیفه",blockers:"موانع",addBlocker:"ثبت مانع",events:"تاریخچه",stage:"مرحله",taskTitle:"عنوان وظیفه",description:"شرح",resolve:"رفع شد",back:"بازگشت"},
en:{dashboard:"Dashboard",projects:"Projects",project:"Project details",research:"Research",scripts:"Scripts",storyboard:"Storyboard",media:"Media",publishing:"Publishing",reports:"Reports",active:"Active projects",archived:"Archived",completed:"Completed",progress:"Average progress",recent:"Recent projects",new:"New project",empty:"No projects yet.",soon:"This area will be connected in later Phase 12.5 increments.",title:"Title",search:"Search sources...",archive:"Archive",tasks:"Tasks",addTask:"Add task",blockers:"Blockers",addBlocker:"Add blocker",events:"History",stage:"Stage",taskTitle:"Task title",description:"Description",resolve:"Resolve",back:"Back"}
};
const t=k=>words[lang][k]||k;
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
async function api(url,opts={}){const r=await fetch(url,{headers:{"Content-Type":"application/json",...(opts.headers||{})},...opts});if(!r.ok){let e={};try{e=await r.json()}catch{}const error=Error(e.detail||"Request failed");error.status=r.status;throw error}return r.json()}
function metric(a,b){return '<article class="card"><div class="metric-label">'+a+'</div><div class="metric">'+b+'</div></article>'}
function projectRows(items){if(!items.length)return '<div class="empty">'+t("empty")+'</div>';return '<div class="project-list">'+items.map(p=>'<article class="project"><div><h3>'+esc(p.title)+'</h3><div class="muted">'+esc(p.topic||"")+'</div></div><div class="meta"><span>'+p.progress+'%</span><div class="progress"><i style="width:'+p.progress+'%"></i></div><span>'+esc(p.status)+'</span><button data-open="'+p.id+'">Open</button><button data-archive="'+p.id+'">'+t("archive")+'</button></div></article>').join("")+'</div>'}
function sourceRows(items){if(!items.length)return '<div class="empty">No sources found.</div>';return '<table class="table"><thead><tr><th>'+t("title")+'</th><th>DOI</th><th>Type</th></tr></thead><tbody>'+items.map(s=>'<tr><td>'+esc(s.title)+'</td><td>'+esc(s.doi||"—")+'</td><td>'+esc(s.type)+'</td></tr>').join("")+'</tbody></table>'}
function stageOptions(){return '<option value="research">research</option><option value="writing">writing</option><option value="production">production</option><option value="review">review</option><option value="publication">publication</option>'}
async function renderAuth(){
 const status=await api("/api/auth/bootstrap/status");
 const heading=status.required?(lang==="fa"?"ساخت حساب مالک":"Create owner account"):(lang==="fa"?"ورود به وانگر آکادمی":"Sign in to Wanger Academy");
 const help=status.required?(lang==="fa"?"این اولین حساب و مدیر اصلی فضای کاری خواهد بود.":"This first account will own and administer this workspace."):(lang==="fa"?"برای ادامه وارد حساب خود شوید.":"Sign in to continue.");
 $("#heading").textContent=heading;
 $("#content").innerHTML='<section class="panel auth-panel"><h2>'+esc(heading)+'</h2><p class="muted">'+esc(help)+'</p><form id="auth-form"><label>Email<input name="email" type="email" autocomplete="username" required maxlength="254"></label><label>'+(lang==="fa"?"گذرواژه":"Password")+'<input name="password" type="password" autocomplete="'+(status.required?"new-password":"current-password")+'" minlength="12" maxlength="1024" required></label><button class="primary" type="submit">'+(status.required?(lang==="fa"?"ایجاد حساب مالک":"Create owner account"):(lang==="fa"?"ورود":"Sign in"))+'</button><p id="auth-error" role="alert"></p></form></section>';
 $("#auth-form").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{await api(status.required?"/api/auth/bootstrap":"/api/auth/login",{method:"POST",body:JSON.stringify({email:f.get("email"),password:f.get("password")})});render()}catch(error){$("#auth-error").textContent=error.message}};
}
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
   c.innerHTML='<section class="panel"><div class="panel-head"><h2>'+t("research")+'</h2><input id="q" class="search" placeholder="'+t("search")+'"></div><div id="sources">'+sourceRows(p)+'</div></section>';
   $("#q").oninput=async e=>$("#sources").innerHTML=sourceRows(await api("/api/research/sources?query="+encodeURIComponent(e.target.value)));
  }else{
   c.innerHTML='<section class="panel placeholder"><h2>'+t(view)+'</h2><p>'+t("soon")+'</p></section>';
  }
 }catch(e){c.innerHTML='<div class="panel empty">'+esc(e.message)+'</div>'}
}
async function renderProject(c){
 const p=await api("/api/projects/"+selectedProject);
 const w=await api("/api/projects/"+selectedProject+"/workflow");
 let html='<section class="panel"><div class="panel-head"><div><h2>'+esc(p.title)+'</h2><p class="muted">'+p.progress+'% · '+w.progress.total_tasks+' tasks · '+w.progress.open_blockers+' open blockers</p></div><button id="back">'+t("back")+'</button></div><div class="project-list">';
 w.progress.stages.forEach(s=>{html+='<div class="project"><strong>'+esc(s.stage_type)+'</strong><span>'+s.progress_percent+'%</span><span class="muted">'+s.completed_tasks+'/'+s.total_tasks+'</span></div>'});
 html+='</div></section><section class="panel"><h2>'+t("tasks")+'</h2><form id="task-form" class="toolbar"><select name="stage_type">'+stageOptions()+'</select><input name="title" placeholder="'+t("taskTitle")+'" required maxlength="200"><button class="primary">'+t("addTask")+'</button></form><div class="project-list">';
 if(!w.tasks.length)html+='<div class="empty">No tasks yet.</div>';
 w.tasks.forEach(x=>{html+='<article class="project"><div><strong>'+esc(x.title)+'</strong><div class="muted">'+esc(x.stage_type)+' · '+esc(x.priority)+'</div></div><div class="meta"><span>'+esc(x.status)+'</span><button data-task="'+x.id+'" data-status="in_progress">Start</button><button data-task="'+x.id+'" data-status="completed">Done</button></div></article>'});
 html+='</div></section><section class="panel"><h2>'+t("blockers")+'</h2><form id="blocker-form" class="toolbar"><select name="stage_type">'+stageOptions()+'</select><input name="description" placeholder="'+t("description")+'" required><button class="primary">'+t("addBlocker")+'</button></form>';
 if(!w.blockers.length)html+='<div class="empty">No blockers.</div>';
 w.blockers.forEach(b=>{html+='<div class="project"><span>'+esc(b.description)+' · '+esc(b.stage_type)+'</span>'+(b.resolved?'<span>Resolved</span>':'<button data-blocker="'+b.id+'">'+t("resolve")+'</button>')+'</div>'});
 html+='</section><section class="panel"><h2>'+t("events")+'</h2>';
 if(!w.events.length)html+='<div class="empty">No activity yet.</div>';
 w.events.forEach(e=>{html+='<div class="project"><span>'+esc(e.event_type)+' · '+esc(e.entity_type)+'</span><span class="muted">'+esc(e.occurred_at)+'</span></div>'});
 html+='</section>';c.innerHTML=html;
 $("#back").onclick=()=>{view="projects";render()};
 $("#task-form").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);await api("/api/projects/"+selectedProject+"/tasks",{method:"POST",body:JSON.stringify({stage_type:f.get("stage_type"),title:f.get("title")})});render()};
 $("#blocker-form").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);await api("/api/projects/"+selectedProject+"/blockers",{method:"POST",body:JSON.stringify({stage_type:f.get("stage_type"),description:f.get("description")})});render()};
}
function showToast(message){$("#toast").textContent=message;$("#toast").classList.add("show");setTimeout(()=>$("#toast").classList.remove("show"),2200)}
$("#project-form").onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);try{await api("/api/projects",{method:"POST",body:JSON.stringify({title:f.get("title"),topic:f.get("topic")||null,summary:f.get("summary")||null,languages:f.getAll("languages")})});$("#new-project").close();e.target.reset();render()}catch(x){showToast(x.message)}};
$("#cancel").onclick=()=>$("#new-project").close();
$("#content").addEventListener("click",async e=>{
 const open=e.target.closest("[data-open]");if(open){selectedProject=open.dataset.open;view="project";render();return}
 const task=e.target.closest("[data-task]");if(task){await api("/api/tasks/"+task.dataset.task,{method:"PATCH",body:JSON.stringify({status:task.dataset.status})});render();return}
 const blocker=e.target.closest("[data-blocker]");if(blocker){await api("/api/blockers/"+blocker.dataset.blocker+"/resolve",{method:"POST",body:JSON.stringify({resolution_note:"Resolved from web interface"})});render();return}
 const archive=e.target.closest("[data-archive]");if(archive){await api("/api/projects/"+archive.dataset.archive+"/archive",{method:"POST"});render()}
});
document.querySelectorAll("nav button").forEach(b=>b.onclick=()=>{view=b.dataset.view;render()});
$("#lang").onclick=()=>{lang=lang==="fa"?"en":"fa";render()};
render();