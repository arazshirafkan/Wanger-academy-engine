/* Sign-in, AI connection, plan, and installation settings. */
"use strict";
const AI_MODELS_HELP = () => L("نام دقیق مدل را از ارائه‌دهنده بردارید؛ دکمهٔ «آزمایش اتصال» مدل‌های در دسترس را نشان می‌دهد.", "Use the provider's exact model name. “Test connection” lists available models.");

function authForm(title, help, fields, submit, onSubmit, footer = "") {
  $("#heading").textContent = title;
  $("#eyebrow").textContent = "";
  const root = mount(`<section class="panel auth-panel"><h2>${title}</h2><p class="muted">${help}</p><form>${fields.map(field).join("")}<button class="primary">${submit}</button><p id="auth-error" role="alert" class="note bad" hidden></p></form>${footer}</section>`);
  const form = root.querySelector("form");
  form.onsubmit = async event => {
    event.preventDefault();
    const button = event.submitter, note = $("#auth-error");
    button.disabled = true; note.hidden = true;
    try { await onSubmit(values(form)); } catch (error) { note.textContent = explain(error); note.hidden = false; } finally { button.disabled = false; }
  };
  return root;
}
const emailField = () => ({ name: "email", type: "email", label: L("ایمیل", "Email"), required: true, max: 254, attrs: 'autocomplete="username" dir="ltr"' });
const passwordField = (fresh, name = "password", label) => ({ name, type: "password", label: label || (fresh ? L("گذرواژه (حداقل ۱۲ نویسه)", "Password (12+ characters)") : L("گذرواژه", "Password")), required: true, max: 1024, attrs: `minlength="12" autocomplete="${fresh ? "new-password" : "current-password"}" dir="ltr"` });

async function renderAuth() {
  dressPage();
  $("#nav").innerHTML = "";
  $("#project-switch").hidden = $("#bell").hidden = true;
  const query = new URLSearchParams(location.search), clean = () => history.replaceState(null, "", location.pathname);
  if (query.has("invite")) return authForm(L("پذیرش دعوت تیم", "Accept team invitation"), L("با همان ایمیلی که دعوت شده وارد شوید.", "Use the invited email address."), [emailField(), passwordField(true, "password", L("گذرواژهٔ جدید یا فعلی", "New or existing password"))], L("پذیرش دعوت", "Accept invitation"), async form => {
    const token = query.get("invite"), result = await send("POST", `/api/team/invitations/${enc(token)}/accept`, { token, ...form });
    activeWorkspace = result.workspace_id; clean(); await render();
  });
  if (query.has("reset")) return authForm(L("گذرواژهٔ جدید", "New password"), L("پس از ثبت، همهٔ نشست‌های قبلی بسته می‌شوند.", "All earlier sessions are signed out."), [passwordField(true, "new_password")], L("ثبت گذرواژه", "Save password"), async form => { await send("POST", "/api/auth/reset", { token: query.get("reset"), ...form }); clean(); showToast(L("گذرواژه عوض شد. وارد شوید.", "Password changed. Sign in.")); await render(); });
  const [status, options] = await Promise.all([api("/api/auth/bootstrap/status"), api("/api/auth/options")]);
  if (status.required) return authForm(L("ساخت حساب مالک", "Create owner account"), L("این اولین حساب و مدیر اصلی برنامه خواهد بود.", "This first account owns and administers the application."), [emailField(), passwordField(true), ...(status.code_required ? [{ name: "setup_code", label: L("کد راه‌اندازی (در پنجرهٔ سرور نوشته شده)", "Setup code (printed in the server window)"), required: true, max: 200, attrs: 'autocomplete="off" dir="ltr"' }] : [])], L("ایجاد حساب مالک", "Create owner account"), async form => { await send("POST", "/api/auth/bootstrap", form); await render(); });
  if (query.has("verify")) {
    const token = query.get("verify"); clean();
    try { await send("POST", "/api/auth/verify", { token }); showToast(L("حساب شما ساخته شد.", "Your account was created.")); return render(); }
    catch (error) { showToast(error, true); }
  }
  const root = authForm(L("ورود به وانگر آکادمی", "Sign in to Wanger Academy"), L("برای ادامه وارد حساب خود شوید.", "Sign in to continue."), [emailField(), passwordField(false)], L("ورود", "Sign in"), async form => { await send("POST", "/api/auth/login", form); await render(); },
    options.email ? `<div class="row">${btn("forgot", L("گذرواژه را فراموش کرده‌ام", "I forgot my password"))}${options.signup ? btn("signup", L("ساخت حساب جدید", "Create an account")) : ""}</div>` : `<p class="muted">${L("گذرواژه را فراموش کرده‌اید؟ از مدیر برنامه لینک بازیابی بگیرید. اگر خودتان مالک هستید، راهنمای بازیابی را در مستندات ببینید.", "Forgot your password? Ask the administrator for a recovery link. If you are the owner, see the recovery guide.")}</p>${options.signup ? btn("signup", L("ساخت حساب جدید", "Create an account")) : ""}`);
  const back = () => btn("back", L("بازگشت به ورود", "Back to sign in")), sent = message => { mount(card(L("ایمیل خود را ببینید", "Check your email"), `<p>${message}</p>${back()}`)); actions($("#content"), { back: renderAuth }); };
  actions(root, {
    signup: () => actions(authForm(L("ساخت حساب جدید", "Create an account"), "", [emailField(), passwordField(true)], L("ساخت حساب", "Create account"), async form => {
      const result = await send("POST", "/api/auth/signup", form);
      if (result.status === "check_email") sent(L("یک لینک برایتان فرستادیم. تا ۲۴ ساعت آن را باز کنید تا حساب ساخته شود. پوشهٔ هرزنامه را هم ببینید.", "We sent you a link. Open it within 24 hours to create the account. Check the spam folder too."));
      else await render();
    }, back()), { back: renderAuth }),
    forgot: () => actions(authForm(L("بازیابی گذرواژه", "Reset password"), L("اگر این ایمیل حساب داشته باشد، لینک بازیابی به آن فرستاده می‌شود.", "If this address has an account, a recovery link is sent to it."), [emailField()], L("فرستادن لینک", "Send the link"), async form => {
      await send("POST", "/api/auth/forgot", form);
      sent(L("اگر این ایمیل حساب داشته باشد، لینک بازیابی تا چند دقیقهٔ دیگر می‌رسد و ۶۰ دقیقه اعتبار دارد.", "If this address has an account, the recovery link arrives within minutes and works for 60 minutes."));
    }, back()), { back: renderAuth }),
  });
}

/* AI connection -------------------------------------------------------------- */

async function renderAIConnection(host) {
  const [status, catalog] = await Promise.all([api(P() + "/ai"), api("/api/ai/providers")]);
  const now = status.settings, usage = status.usage, find = id => catalog.providers.find(p => p.id === id);
  const names = { local_rules: L("بدون هوش مصنوعی (آفلاین)", "No AI (offline)"), local: L("مدل روی همین کامپیوتر (Ollama / LM Studio)", "Model on this computer (Ollama / LM Studio)"), openai_compatible: L("سرویس سازگار دیگر", "Other compatible service") };
  host.innerHTML = card(L("اتصال هوش مصنوعی", "AI connection"), `<p class="muted">${L("استفاده از هوش مصنوعی اختیاری است. کلید فقط روی سرور و رمزنگاری‌شده نگه‌داری می‌شود و هزینهٔ آن را خود ارائه‌دهنده از شما می‌گیرد.", "AI is optional. Your key stays encrypted on the server, and the provider bills you directly.")}</p>
    ${catalog.administrator_default ? `<p class="note">${L("پیش‌فرض مدیر: ", "Administrator default: ")}${esc(catalog.administrator_default.provider_id)} / ${esc(catalog.administrator_default.model_id)}</p>` : ""}
    <form data-form="save" id="ai-connection" class="stack">${field({ name: "provider_id", label: L("ارائه‌دهنده", "Provider"), options: catalog.providers.map(p => [p.id, names[p.id] || p.label]), value: now.provider_id })}<div id="ai-details" class="stack"></div>
    <div class="row"><button class="primary">${L("ذخیره", "Save")}</button>${btn("check", L("آزمایش اتصال", "Test connection"))}</div></form><div id="ai-check" aria-live="polite"></div>`);
  const form = host.querySelector("form");
  const details = () => {
    const p = find(form.elements.provider_id.value), same = p.id === now.provider_id;
    $("#ai-details").innerHTML = p.offline ? `<input type="hidden" name="model_id" value="${same ? esc(now.model_id) : "local-rules"}">` : field({ name: "model_id", label: L("نام مدل", "Model name"), required: true, max: 128, value: same ? now.model_id : "", help: AI_MODELS_HELP(), attrs: 'list="ai-models" dir="ltr"' }) + '<datalist id="ai-models"></datalist>' +
      (p.editable_url ? field({ name: "base_url", label: L("نشانی سرویس", "Service address"), type: "url", required: true, max: 500, value: same && now.base_url || p.base_url || "", attrs: 'dir="ltr"' }) : "") +
      (p.id !== "local" ? field({ name: "api_key", label: L("کلید API", "API key") + (same && now.api_key_configured ? L(" — ذخیره شده؛ فقط برای تعویض پر کنید", " — saved; fill in only to replace") : ""), type: "password", max: 4096, attrs: 'autocomplete="new-password" dir="ltr"' }) : "") +
      (p.help_url ? `<a href="${esc(p.help_url)}" target="_blank" rel="noopener noreferrer">${L("گرفتن کلید یا راهنما", "Get a key or help")}</a>` : "");
  };
  details();
  form.elements.provider_id.onchange = details;
  const save = async () => {
    const data = values(form);
    await send("PUT", P() + "/ai/provider", { provider_id: data.provider_id, model_id: data.model_id, base_url: data.base_url || null });
    if (data.api_key) await send("PUT", P() + "/ai/key", { api_key: data.api_key, provider_id: data.provider_id });
  };
  actions(host, {
    save: async () => { await save(); showToast(L("ذخیره شد", "Saved")); await renderAIConnection(host); },
    check: async () => {
      if (!form.reportValidity()) return;
      if (form.elements.provider_id.value === "local_rules") { $("#ai-check").innerHTML = `<p class="note">${L("حالت آفلاین به اتصال نیاز ندارد.", "Offline mode needs no connection.")}</p>`; return; }
      await save();
      const result = await send("POST", P() + "/ai/check");
      $("#ai-models").innerHTML = (result.models || []).map(m => `<option value="${esc(m)}">`).join("");
      $("#ai-check").innerHTML = `<p class="note ${result.ok ? "" : "bad"}">${result.ok ? L("اتصال برقرار است.", "Connected.") + (result.model_available === false ? " " + L("اما این نام مدل در فهرست ارائه‌دهنده نیست.", "But this model name is not in the provider's list.") : "") : esc(explain(result.detail))}${result.latency_ms ? ` (${num(result.latency_ms)} ms)` : ""}</p>${result.models?.length ? `<details><summary>${num(result.models.length)} ${L("مدل در دسترس", "models available")}</summary><p dir="ltr">${result.models.map(esc).join(", ")}</p></details>` : ""}`;
    },
  });
  host.insertAdjacentHTML("beforeend", `<div class="cards">${[["requests", L("درخواست این ماه", "Requests this month")], ["input_tokens", L("توکن ورودی", "Input tokens")], ["output_tokens", L("توکن خروجی", "Output tokens")]].map(([k, label]) => metric(label, num(usage.usage[k]))).join("")}</div>`);
}

/* Plan and usage -------------------------------------------------------------- */

const PLAN_NAMES = () => ({ free: L("رایگان", "Free"), student: L("دانشجویی", "Student"), professional: L("حرفه‌ای", "Professional"), studio: L("استودیو", "Studio"), enterprise: L("سازمانی", "Enterprise") });
const PLAN_ROWS = () => [["monthly_ai_credits", L("اعتبار هوش مصنوعی ماهانه", "Monthly AI credits")], ["max_projects", L("پروژه", "Projects")], ["max_members", L("عضو تیم", "Team members")], ["monthly_render_minutes", L("دقیقه رندر ماهانه", "Monthly render minutes")], ["storage_mb", L("فضا (MB)", "Storage (MB)")], ["max_publishing_accounts", L("حساب انتشار", "Publishing accounts")], ["max_render_height", L("حداکثر ارتفاع ویدیو", "Maximum video height")]];
async function renderPlans() {
  const [now, catalog, report, me] = await Promise.all([api("/api/economy"), api("/api/economy/plans"), api("/api/economy/financial-report"), api("/api/auth/me")]);
  const u = now.usage, bar = (label, used, limit) => `<div class="card"><div class="metric-label">${label}</div><b>${num(used)} / ${num(limit)}</b><div class="meter"><i style="width:${Math.min(100, used / Math.max(1, limit) * 100)}%"></i></div></div>`;
  const root = mount(card(`${L("پلن فعلی: ", "Current plan: ")}${esc(PLAN_NAMES()[now.plan_id] || now.plan_name)} ${pill(now.status)}`, `<div class="cards">${bar(L("اعتبار هوش مصنوعی", "AI credits"), u.ai_credits_used, now.limits.monthly_ai_credits)}${bar(L("دقیقهٔ رندر", "Render minutes"), u.render_minutes_used, now.limits.monthly_render_minutes)}${metric(L("هزینهٔ تخمینی این ماه", "Estimated cost this month"), "$" + Number(u.estimated_cost_usd || 0).toFixed(4))}</div>
    <p class="note">${L("پرداخت آنلاین فعال نیست و قیمتی تعیین نشده است. تغییر پلن را مالک برنامه دستی انجام می‌دهد.", "Online payment is not active and no prices are set. The application owner changes plans manually.")}</p>`) +
    card(L("مقایسهٔ پلن‌ها", "Compare plans"), `<div class="table-scroll"><table class="table"><thead><tr><th></th>${catalog.plans.map(p => `<th>${esc(PLAN_NAMES()[p.plan_id] || p.name)}</th>`).join("")}</tr></thead><tbody>${PLAN_ROWS().map(([key, label]) => `<tr><th>${label}</th>${catalog.plans.map(p => `<td>${num(p[key])}</td>`).join("")}</tr>`).join("")}<tr><th></th>${catalog.plans.map(p => `<td>${p.plan_id === now.plan_id ? pill("active", L("فعلی", "Current")) : p.plan_id === "free" ? "" : now.pending_plan_request?.requested_plan === p.plan_id ? pill("pending", L("درخواست شده", "Requested")) : btn("request", L("درخواست", "Request"), "", `data-plan="${p.plan_id}"`)}</td>`).join("")}</tr></tbody></table></div>`) +
    card(L("گزارش هزینهٔ ماه", "Monthly cost report"), `<p class="muted">${L("این گزارش تخمین از رویدادهای ثبت‌شده است، نه صورت‌حساب.", "An estimate from recorded events, not an invoice.")} ${report.cost_complete ? "" : L("برخی هزینه‌های هوش مصنوعی قیمت‌گذاری نشده‌اند.", "Some AI costs have no price set.")}</p>${(report.entries || []).map(x => `<div class="project"><span>${esc(x.category)} · ${esc(x.type)} · ${num(x.events)}</span><b>$${Number(x.estimated_cost_usd || 0).toFixed(6)}</b></div>`).join("") || nothing(L("رویدادی ثبت نشده است.", "No recorded events."))}
      <form data-form="cost" class="toolbar"><label>${L("ثبت هزینهٔ دستی: نوع", "Record a cost: category")}<input name="category" value="render" maxlength="80" required></label><label>${L("مدت (ثانیه)", "Seconds")}<input name="seconds" type="number" min="0" max="604800" value="0"></label><label>${L("هزینه (دلار)", "Cost (USD)")}<input name="cost_usd" type="number" min="0" step="0.000001" value="0"></label><button>${L("ثبت", "Record")}</button></form>`) +
    (["owner", "admin"].includes(me.role) ? '<div id="workspaces"></div>' : ""));
  if ($("#workspaces")) {
    const all = await api("/api/admin/workspaces");
    $("#workspaces").innerHTML = card(L("مدیریت پلن فضاهای کاری", "Workspace plan administration"), all.workspaces.map(w => `<form data-form="assign" class="project"><div><b>${esc(w.name)}</b><br><span class="muted">${num(w.member_count)} ${L("عضو", "members")} · ${num(w.projects)} ${L("پروژه", "projects")} · ${bytes(w.storage_bytes)}</span></div><div class="row"><input type="hidden" name="workspace" value="${w.workspace_id}"><select name="plan_id" aria-label="${L("پلن", "Plan")}">${choice(all.plans.map(p => [p, PLAN_NAMES()[p] || p]), w.plan.plan_id)}</select><select name="status" aria-label="${L("وضعیت", "Status")}">${choice(["active", "past_due", "cancelled"].map(k => [k, L(STATUS[k][0], STATUS[k][1])]), w.plan.status)}</select><button>${L("اعمال", "Apply")}</button></div></form>`).join(""));
  }
  actions(root, {
    request: async data => { await send("POST", "/api/economy/plan-requests", { plan_id: data.plan }); renderPlans(); },
    cost: async form => { await send("POST", "/api/economy/processing", form); renderPlans(); },
    assign: async form => { await send("PUT", `/api/admin/workspaces/${form.workspace}/plan`, { plan_id: form.plan_id, status: form.status }); showToast(L("پلن تغییر کرد.", "Plan updated.")); renderPlans(); },
  });
}

/* Backups: databases and media together -------------------------------------------- */

async function backupCard() {
  const state = await api("/api/admin/backups");
  const every = [["0", L("خاموش", "Off")], ["24", L("هر روز", "Every day")], ["168", L("هر هفته", "Every week")]];
  const waiting = state.restore_waiting ? `<p class="note" role="status">${L("یک بازیابی آماده است. برنامه را ببندید و دوباره اجرا کنید تا انجام شود.", "A restore is ready. Close the application and start it again to apply it.")}</p>` : "";
  const failed = state.last_error ? `<p class="note bad" role="alert">${L("آخرین پشتیبان‌گیری ناموفق بود", "The last backup failed")}: ${esc(state.last_error)}</p>` : "";
  const rows = state.backups.map(b => `<tr><td>${when(b.created_at)}</td><td>${bytes(b.size_bytes)}</td><td>${b.encrypted ? pill("done", L("رمزشده", "Encrypted")) : pill("", L("بدون رمز", "Not encrypted"))}</td><td class="row"><a class="button" href="/api/admin/backups/${b.name}" download>${L("دانلود", "Download")}</a>${btn("restore", L("بازیابی", "Restore"), "", `data-name="${b.name}" data-encrypted="${b.encrypted ? 1 : ""}"`)}${btn("dropBackup", L("حذف", "Delete"), "danger", `data-name="${b.name}"`)}</td></tr>`).join("");
  return card(L("پشتیبان‌گیری و بازیابی", "Backup and restore"), `${waiting}${failed}<p>${L("هر پشتیبان همهٔ پروژه‌ها، سندها، صداها، تصویرها و ویدیوها را دارد و پس از ساخت، درستی آن بررسی می‌شود. یک نسخه را روی دیسک یا رایانهٔ دیگری نگه دارید.", "Each backup contains all projects, documents, audio, images, and videos, and is checked after it is made. Keep a copy on another disk or computer.")}</p>
    ${rows ? `<table class="table"><tbody>${rows}</tbody></table>` : `<p class="empty">${L("هنوز پشتیبانی ساخته نشده است.", "No backup has been made yet.")}</p>`}
    <form data-form="schedule" class="toolbar"><label>${L("پشتیبان خودکار", "Automatic backup")}<select name="every_hours">${choice(every, String(state.every_hours))}</select></label><label>${L("تعداد نگه‌داری", "Copies to keep")}<input type="number" name="keep" min="1" max="60" value="${state.keep}" required></label><button>${L("ذخیره", "Save")}</button></form>
    <div class="row">${btn("passphrase", state.encrypted ? L("تغییر رمز پشتیبان‌ها", "Change the backup passphrase") : L("رمزگذاری پشتیبان‌ها", "Encrypt backups"))}${btn("upload", L("بارگذاری پشتیبان از رایانه", "Upload a backup from this computer"))}</div>
    <p class="muted">${state.encrypted ? L("پشتیبان‌ها با رمز شما قفل می‌شوند و کلیدهای ذخیره‌شده را هم دارند. بدون این رمز هیچ‌کس نمی‌تواند آن‌ها را باز کند.", "Backups are locked with your passphrase and include saved keys. Nobody can open them without it.") : L("پشتیبان بدون رمز، کلیدهای API و اتصال حساب‌ها را ندارد؛ پس از بازیابی روی رایانهٔ دیگر باید دوباره وارد شوند.", "An unencrypted backup leaves out API keys and account connections; enter them again after restoring on another computer.")} <span dir="ltr">${esc(state.folder)}</span></p>`, btn("backup", L("ساخت پشتیبان", "Make a backup"), "primary"));
}

const backupActions = {
  backup: async () => { await send("POST", "/api/admin/backups"); showToast(L("پشتیبان ساخته و بررسی شد.", "The backup was made and checked.")); renderSettings(); },
  schedule: async form => { await send("PUT", "/api/admin/backups/settings", { every_hours: Number(form.every_hours), keep: Number(form.keep) }); showToast(L("ذخیره شد", "Saved")); renderSettings(); },
  passphrase: async () => {
    const state = await api("/api/admin/backups");
    if (await ask({ title: L("رمز پشتیبان‌ها", "Backup passphrase"), intro: `<p>${L("حداقل ۱۲ نویسه. این رمز را جای امنی یادداشت کنید؛ اگر گم شود، پشتیبان‌ها باز نمی‌شوند. برای خاموش‌کردن رمزگذاری، خالی بگذارید.", "At least 12 characters. Write it down somewhere safe: without it the backups cannot be opened. Leave it empty to turn encryption off.")}</p>`, fields: [{ name: "passphrase", type: "password", label: L("رمز", "Passphrase"), attrs: 'minlength="12" autocomplete="new-password" dir="ltr"' }], onSubmit: form => send("PUT", "/api/admin/backups/settings", { every_hours: state.every_hours, keep: state.keep, passphrase: form.passphrase || "" }) })) renderSettings();
  },
  dropBackup: async data => { if (await sure(L("این پشتیبان برای همیشه حذف شود؟", "Delete this backup permanently?"))) { await send("DELETE", "/api/admin/backups/" + data.name); renderSettings(); } },
  restore: async data => {
    const done = await ask({ title: L("بازیابی پشتیبان", "Restore a backup"), intro: `<p>${L("همهٔ اطلاعات برنامه به زمان این پشتیبان برمی‌گردد. اطلاعات فعلی پاک نمی‌شود و در یک پوشهٔ جدا می‌ماند. جابه‌جایی هنگام اجرای بعدی برنامه انجام می‌شود.", "Everything returns to the time of this backup. Current data is not deleted; it is kept in a separate folder. The change happens the next time the application starts.")}</p>`, fields: data.encrypted ? [{ name: "passphrase", type: "password", label: L("رمز پشتیبان", "Backup passphrase"), required: true, attrs: 'autocomplete="off" dir="ltr"' }] : [], submit: L("آماده‌سازی بازیابی", "Prepare the restore"), onSubmit: form => send("POST", `/api/admin/backups/${data.name}/restore`, { passphrase: form.passphrase || "" }) });
    if (done) { if (done.file_key_matches === false) showToast(L("رسانهٔ این پشتیبان با کلید دیگری رمز شده است؛ همان WANGER_FILE_ENCRYPTION_KEY را تنظیم کنید.", "Media in this backup uses another key; set the same WANGER_FILE_ENCRYPTION_KEY.")); renderSettings(); }
  },
  upload: () => {
    const input = Object.assign(document.createElement("input"), { type: "file", accept: ".zip,.wbk" });
    input.onchange = async () => {
      const file = input.files[0]; if (!file) return;
      try { await api("/api/admin/backup-upload?encrypted=" + file.name.endsWith(".wbk"), { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file }); showToast(L("پشتیبان بارگذاری شد.", "The backup was uploaded.")); renderSettings(); }
      catch (error) { showToast(error.message); }
    };
    input.click();
  },
};

/* Settings --------------------------------------------------------------------- */

async function renderSettings() {
  const [settings, system] = await Promise.all([api("/api/settings"), api("/api/system/status")]), role = settings.account.role, admin = ["owner", "admin"].includes(role);
  const users = admin ? await api("/api/admin/users") : [];
  const roles = [["admin", L("مدیر", "Administrator")], ["editor", L("ویرایشگر", "Editor")], ["viewer", L("بیننده", "Viewer")]];
  const root = mount(card(L("حساب من", "My account"), `<p dir="ltr" style="text-align:start">${esc(settings.account.email)} ${pill("", role)}</p><form data-form="password" class="toolbar">${field(passwordField(false, "current_password", L("گذرواژهٔ فعلی", "Current password")))}${field(passwordField(true, "new_password", L("گذرواژهٔ جدید", "New password")))}<button class="primary">${L("تغییر گذرواژه", "Change password")}</button></form><p class="muted">${L("با تغییر گذرواژه، دستگاه‌های دیگر خارج می‌شوند.", "Changing the password signs out other devices.")}</p>${settings.email ? `<label class="check"><input type="checkbox" id="wants-email" ${settings.account.wants_email ? "checked" : ""}> ${L("پایان یا خطای ساخت ویدیو و انتشار را به من ایمیل کن", "Email me when a video or post finishes or fails")}</label>` : ""}`) +
    card(L("وضعیت برنامه", "System status"), `<div class="row">${[["FFmpeg", system.ffmpeg && system.ffprobe], [L("صدای فارسی", "Persian voice"), system.voices.fa], [L("صدای انگلیسی", "English voice"), system.voices.en], [L("انبار امن", "Secure storage"), system.secure_storage], [L("پردازشگر", "Worker"), system.worker_running]].map(([name, good]) => pill(good ? "done" : "failed", (good ? "✓ " : "✕ ") + name)).join("")}<span class="muted">${L("فضای آزاد", "Free space")}: ${bytes(system.free_disk_bytes)}</span></div>
      <p class="muted">${system.scanner.working ? L("فایل‌های بارگذاری‌شده با ضدبدافزار بررسی می‌شوند.", "Uploaded files are checked by a malware scanner.") : system.scanner.configured ? L("ضدبدافزار تنظیم شده ولی پاسخ نمی‌دهد.", "The malware scanner is configured but not answering.") : L("ضدبدافزاری تنظیم نشده است؛ فایل‌ها از نظر بدافزار بررسی نمی‌شوند.", "No malware scanner is configured; uploads are not checked for malware.")} ${system.email ? "" : L("ارسال ایمیل خاموش است.", "Email is off.")}</p>
      ${admin ? `<div class="row">${btn("diagnostics", L("گزارش عیب‌یابی", "Diagnostic report"))}${system.email ? btn("testEmail", L("ایمیل آزمایشی", "Send a test email")) : ""}</div>` : ""}`) +
    (admin ? card(L("کاربران", "Users"), `<table class="table"><tbody>${users.map(u => `<tr><td dir="ltr">${esc(u.email)}</td><td>${u.role === "owner" ? pill("", "owner") : `<select data-role="${u.user_id}" aria-label="${L("نقش", "Role")}">${choice(roles, u.role)}</select>`}</td><td>${pill(u.active === "true" ? "active" : "failed", u.active === "true" ? undefined : L("غیرفعال", "Disabled"))}</td><td class="row">${btn("recover", L("لینک بازیابی", "Recovery link"), "", `data-id="${u.user_id}"`)}${u.role !== "owner" && u.active === "true" ? btn("disable", L("غیرفعال‌کردن", "Disable"), "danger", `data-id="${u.user_id}"`) : ""}</td></tr>`).join("")}</tbody></table>`, btn("user", L("کاربر جدید", "New user"), "primary")) : "") +
    (role === "owner" ? await backupCard() : ""));
  const wants = $("#wants-email");
  if (wants) wants.onchange = () => busy(wants, async () => { await send("PUT", "/api/settings/email", { enabled: wants.checked }); showToast(L("ذخیره شد", "Saved")); });
  root.querySelectorAll("[data-role]").forEach(node => { node.onchange = () => busy(node, async () => { await send("PATCH", `/api/admin/users/${node.dataset.role}/role`, { role: node.value }); showToast(L("ذخیره شد", "Saved")); }); });
  actions(root, {
    password: async (form, node) => { await send("POST", "/api/auth/password", form); node.reset(); showToast(L("گذرواژه عوض شد.", "Password changed.")); },
    user: async () => await ask({ title: L("کاربر جدید", "New user"), fields: [emailField(), passwordField(true)], onSubmit: form => send("POST", "/api/admin/users", form) }) && renderSettings(),
    disable: async data => { if (await sure(L("این کاربر غیرفعال شود؟", "Disable this user?"))) { await send("POST", `/api/admin/users/${data.id}/disable`); renderSettings(); } },
    recover: async data => { const link = await send("POST", `/api/admin/users/${data.id}/recovery-link`); await ask({ title: L("لینک بازیابی", "Recovery link"), intro: `<p>${L("این لینک یک‌بارمصرف است و ۶۰ دقیقه اعتبار دارد. از راه امن برای خود کاربر بفرستید.", "This single-use link is valid for 60 minutes. Send it to the user privately.")}</p>`, fields: [{ name: "link", label: L("لینک", "Link"), value: location.origin + link.path, attrs: 'readonly dir="ltr"' }], submit: L("کپی", "Copy"), onSubmit: form => navigator.clipboard.writeText(form.link) }); },
    ...backupActions,
    diagnostics: () => download("/api/admin/diagnostics", "wanger-diagnostics.json"),
    testEmail: async () => { const state = await send("POST", "/api/admin/email/test"); showToast(state.delivers ? L("سرور ایمیل پیام را پذیرفت. صندوق خود را ببینید.", "The mail server accepted the message. Check your inbox.") : L("پیام فقط در پوشهٔ آزمایشی نوشته شد و فرستاده نشد.", "The message was only written to the development folder, not sent.")); },
  });
}

/* Project home ------------------------------------------------------------------- */

const STAGES = () => [["research", L("تحقیق", "Research")], ["writing", L("نگارش", "Writing")], ["production", L("تولید", "Production")], ["publishing", L("انتشار", "Publishing")]];
async function renderProject() {
  const project = await api(P()), flow = await api(P() + "/workflow"), stages = Object.fromEntries(STAGES());
  const root = mount(card(esc(project.title), `<p>${esc(project.summary || project.topic || "")}</p><form data-form="status" class="toolbar"><label>${L("وضعیت پروژه", "Project status")}<select name="status">${choice(["active", "on_hold", "completed"].map(k => [k, L(STATUS[k][0], STATUS[k][1])]), project.status)}</select></label><button>${L("ذخیره", "Save")}</button></form><div id="steps" class="muted">…</div>`, btn("projects", L("همهٔ پروژه‌ها", "All projects"))) +
    card(L("کارها", "Tasks"), `<form data-form="task" class="toolbar"><label>${L("مرحله", "Stage")}<select name="stage_type">${choice(STAGES())}</select></label><label>${L("عنوان کار", "Task")}<input name="title" required maxlength="200"></label><button class="primary">${L("افزودن", "Add")}</button></form>${flow.tasks.map(x => `<div class="project"><span><b>${esc(x.title)}</b> <span class="muted">${esc(stages[x.stage_type] || x.stage_type)}</span></span><div class="row">${x.status === "completed" ? pill("done", L("انجام شد", "Done")) : (x.status === "in_progress" ? pill("running", L("در حال انجام", "In progress")) : btn("task", L("شروع", "Start"), "", `data-id="${x.id}" data-status="in_progress"`)) + btn("task", L("انجام شد", "Done"), "", `data-id="${x.id}" data-status="completed"`)}</div></div>`).join("")}`) +
    card(L("موانع", "Blockers"), `<form data-form="blocker" class="toolbar"><label>${L("مرحله", "Stage")}<select name="stage_type">${choice(STAGES())}</select></label><label>${L("چه چیزی جلوی کار را گرفته؟", "What is blocking the work?")}<input name="description" required></label><button>${L("ثبت", "Add")}</button></form>${flow.blockers.map(b => `<div class="project"><span>${esc(b.description)}</span>${b.resolved ? pill("done", L("حل شد", "Resolved")) : btn("resolve", L("حل شد", "Resolve"), "", `data-id="${b.id}"`)}</div>`).join("")}`) +
    `<details class="panel"><summary>${L("تاریخچهٔ پروژه", "Project history")}</summary>${flow.events.map(e => `<div class="project"><span>${esc(e.event_type)} · ${esc(e.entity_type)}</span><span class="muted">${when(e.occurred_at)}</span></div>`).join("")}</details>`);
  const again = () => renderProject();
  actions(root, {
    projects: () => go("projects"), go: data => go(data.viewName),
    status: async form => { await send("PATCH", P(), form); showToast(L("ذخیره شد", "Saved")); },
    task: async data => { if (data.id) await send("PATCH", "/api/tasks/" + data.id, { status: data.status }); else await send("POST", P() + "/tasks", data); await again(); },
    blocker: async form => { await send("POST", P() + "/blockers", form); await again(); },
    resolve: async data => { await send("POST", `/api/blockers/${data.id}/resolve`, { resolution_note: L("از رابط وب حل شد", "Resolved in the web interface") }); await again(); },
  });
  $("#steps").outerHTML = stepList(await projectSteps());
}
