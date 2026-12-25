/* Shared interface helpers. app.js owns session state and the router. */
"use strict";
const L = (fa, en) => (lang === "fa" ? fa : en);
const enc = encodeURIComponent;

const NAV = [
  ["", [["dashboard", "🏠", "خانه", "Home"], ["projects", "📁", "پروژه‌ها", "Projects"], ["guide", "🧭", "راهنمای شروع", "Getting started"]]],
  [["تولید محتوا", "Create content"], [
    ["research", "🔎", "تحقیق", "Research"], ["planning", "🗂", "طرح آموزشی", "Planning"], ["scripts", "✍️", "متن و اسکریپت", "Scripts"],
    ["narration", "🎙", "نریشن", "Narration"], ["media", "🖼", "کتابخانه رسانه", "Media library"], ["storyboard", "🎞", "استوری‌بورد", "Storyboard"],
    ["documents", "📄", "اسناد", "Documents"]]],
  [["ساخت ویدیو", "Make video"], [
    ["editor", "🎬", "تدوین", "Video editor"], ["render", "⚙️", "ویدیوها و رندر", "Videos & rendering"],
    ["motion", "🏗", "موشن‌گرافیک", "Motion graphics"], ["studio", "🧰", "رندر مستقیم استوری‌بورد", "Direct storyboard render"]]],
  [["انتشار", "Publish"], [
    ["publishing", "📡", "مرکز انتشار", "Publishing center"], ["repurpose", "♻️", "بازتولید محتوا", "Repurpose content"],
    ["release", "📦", "بسته یوتیوب", "YouTube package"], ["distribution", "🧾", "نسخه‌های خروجی", "Export versions"], ["analytics", "📈", "گزارش و تحلیل", "Analytics"]]],
  [["مدیریت", "Manage"], [
    ["ai", "🤖", "هوش مصنوعی", "AI assistant"], ["team", "👥", "تیم", "Team"], ["templates", "🧩", "قالب‌ها", "Templates"],
    ["economy", "💳", "پلن و مصرف", "Plan & usage"], ["settings", "🔧", "تنظیمات", "Settings"]]],
];
const VIEW_TITLES = Object.fromEntries(NAV.flatMap(([, items]) => items.map(([id, , fa, en]) => [id, [fa, en]])));
const NO_PROJECT = new Set(["dashboard", "projects", "project", "guide", "publishing", "team", "economy", "settings"]);

function drawNav() {
  $("#nav").setAttribute("aria-label", L("منوی اصلی", "Main menu"));
  $("#nav").innerHTML = NAV.map(([group, items]) =>
    (group ? `<h2>${L(...group)}</h2>` : "") + items.map(([id, icon, fa, en]) =>
      `<button data-view="${id}" class="${view === id ? "active" : ""}" ${view === id ? 'aria-current="page"' : ""}><span aria-hidden="true">${icon}</span>${L(fa, en)}</button>`
    ).join("")).join("");
}
function go(name) {
  view = name;
  document.body.classList.remove("menu-open");
  $("#menu").setAttribute("aria-expanded", "false");
  return Promise.resolve(render()).then(() => { scrollTo(0, 0); $("#content").focus({ preventScroll: true }); });
}
function dressPage() {
  drawNav();
  document.querySelectorAll("[data-fa]").forEach(node => { node.textContent = node.dataset[lang]; });
  $("#skip").textContent = L("رفتن به محتوا", "Skip to content");
  const dark = document.documentElement.dataset.theme === "dark";
  const label = dark ? L("تم روشن", "Light theme") : L("تم تیره", "Dark theme");
  Object.assign($("#theme"), { textContent: dark ? "☀" : "☾", title: label, ariaLabel: label });
  $("#bell").ariaLabel = L("اعلان‌ها", "Notifications");
  $("#menu").ariaLabel = L("منو", "Menu");
  $("#lang").ariaLabel = L("Switch to English", "تغییر به فارسی");
}
async function drawProjectSwitch() {
  const box = $("#project-switch"), projects = await api("/api/projects");
  if (selectedProject && !projects.some(p => p.id === selectedProject)) selectedProject = null;
  selectedProject ||= sessionStorage.getItem("wanger_project");
  if (!projects.some(p => p.id === selectedProject)) selectedProject = projects[0]?.id || null;
  if (selectedProject) sessionStorage.setItem("wanger_project", selectedProject);
  box.hidden = !projects.length || NO_PROJECT.has(view);
  box.firstElementChild.textContent = L("پروژه فعال", "Active project");
  $("#current-project").innerHTML = projects.map(p => `<option value="${p.id}" ${p.id === selectedProject ? "selected" : ""}>${esc(p.title)}</option>`).join("");
}
async function drawBell() {
  const data = await api("/api/notifications");
  $("#bell").hidden = false;
  $("#bell-count").hidden = !data.unread;
  $("#bell-count").textContent = data.unread;
  return data.items;
}

const STATUS = {
  draft: ["پیش‌نویس", "Draft", ""], in_review: ["در حال بررسی", "In review", "warn"], approved: ["تأییدشده", "Approved", "ok"],
  pending: ["در انتظار بررسی", "Needs review", "warn"], needs_review: ["در انتظار بررسی", "Needs review", "warn"], accepted: ["پذیرفته", "Accepted", "ok"], rejected: ["ردشده", "Rejected", "bad"],
  cleared: ["مجوز تأییدشده", "Rights cleared", "ok"], restricted: ["استفاده ممنوع", "Restricted", "bad"], unknown: ["مجوز نامشخص", "Rights unknown", "warn"],
  supported: ["دارای شواهد", "Supported", "ok"], unsupported: ["بدون شواهد", "Unsupported", "warn"], disputed: ["دارای تناقض", "Disputed", "bad"],
  high: ["اعتبار بالا", "High reliability", "ok"], medium: ["اعتبار متوسط", "Medium reliability", "info"], low: ["اعتبار پایین", "Low reliability", "bad"], unrated: ["ارزیابی‌نشده", "Not rated", ""],
  queued: ["در صف", "Queued", "info"], running: ["در حال ساخت", "Rendering", "info"], done: ["آماده", "Ready", "ok"], failed: ["ناموفق", "Failed", "bad"],
  scheduled: ["زمان‌بندی‌شده", "Scheduled", "info"], uploading: ["در حال آپلود", "Uploading", "info"], processing: ["پردازش در پلتفرم", "Platform processing", "info"],
  published: ["منتشرشده", "Published", "ok"], delivered: ["تحویل به پلتفرم", "Sent to platform inbox", "ok"], cancelled: ["لغوشده", "Cancelled", ""],
  connected: ["متصل", "Connected", "ok"], expired: ["نیاز به اتصال دوباره", "Reconnect needed", "bad"], reconnect: ["نیاز به اتصال دوباره", "Reconnect needed", "bad"],
  supports: ["تأیید می‌کند", "Supports", "ok"], contradicts: ["رد می‌کند", "Contradicts", "bad"], contextual: ["زمینه", "Context", ""], context: ["زمینه", "Context", ""],
  active: ["فعال", "Active", "ok"], on_hold: ["متوقف", "On hold", "warn"], completed: ["تکمیل‌شده", "Completed", "ok"], past_due: ["معوق", "Past due", "bad"],
};
const pill = (status, text) => {
  const [fa, en, tone] = STATUS[status] || [status, status, ""];
  return `<span class="pill ${tone}">${esc(text ?? L(fa, en))}</span>`;
};
const num = value => Number(value || 0).toLocaleString(lang === "fa" ? "fa-IR" : "en-US");
const bytes = value => `<bdi>${value > 1e9 ? num((value / 1e9).toFixed(1)) + " GB" : value > 1e6 ? num((value / 1e6).toFixed(1)) + " MB" : num(Math.ceil((value || 0) / 1000)) + " KB"}</bdi>`;
const clock = ms => { const s = Math.max(0, ms) / 1000; return `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`; };
const when = value => value ? new Date(typeof value === "number" ? value * 1000 : value).toLocaleString(lang === "fa" ? "fa-IR" : "en-GB", { dateStyle: "medium", timeStyle: "short" }) : "";
const dims = (width, height) => `<bdi dir="ltr">${width}×${height}</bdi>`;
const nothing = (text, action = "") => `<div class="empty"><p>${text}</p>${action}</div>`;
const card = (title, body, tools = "") => `<section class="panel"><div class="panel-head"><h2>${title}</h2><div class="row">${tools}</div></div>${body}</section>`;
const btn = (action, label, cls = "", extra = "") => `<button type="button" data-do="${action}" class="${cls}" ${extra}>${label}</button>`;
const mediaUrl = id => `/api/projects/${selectedProject}/media/${id}/content`;
const pathUrl = path => "/api/render/preview/" + path.split("/").map(enc).join("/");
const send = (method, url, body) => api(url, { method, body: body === undefined ? undefined : JSON.stringify(body) });

/* The server answers in English; frequent messages are shown in Persian too. */
const FA_ERRORS = [
  [/older version|newer version/i, "نسخهٔ جدیدتری ذخیره شده است. صفحه را تازه کنید."],
  [/plan does not include 4K/i, "پلن فعلی خروجی 4K ندارد."], [/plan does not include/i, "پلن فعلی این قابلیت را ندارد."],
  [/storage limit/i, "فضای ذخیره‌سازی پلن پر شده است."], [/quota|limit reached|exceeds.*allowance/i, "سقف مصرف پلن شما پر شده است."],
  [/size limit/i, "حجم فایل بیشتر از حد مجاز است."], [/Choose an AI provider/i, "ابتدا در صفحهٔ هوش مصنوعی یک ارائه‌دهنده انتخاب کنید."],
  [/Save an API key/i, "ابتدا کلید API این ارائه‌دهنده را در صفحهٔ هوش مصنوعی ذخیره کنید."], [/key was rejected/i, "کلید API پذیرفته نشد."],
  [/unreachable/i, "سرویس در دسترس نیست."], [/permission|not allowed|required role/i, "شما اجازهٔ این کار را ندارید."],
  [/readiness blockers/i, "پیش از تأیید باید موارد مسدودکننده برطرف شوند."], [/Usage rights expired for: (.*)/i, "مجوز استفاده منقضی شده است: $1"],
  [/rights/i, "مجوز استفاده از یک رسانه هنوز تأیید نشده است."], [/Explain why this source/i, "دلیل امتیاز اعتبار منبع را بنویسید."],
  [/ISBN/i, "شابک معتبر نیست."], [/FFmpeg is not/i, "برنامهٔ FFmpeg نصب نیست."], [/eSpeak NG is not/i, "برنامهٔ eSpeak NG برای تولید صدا نصب نیست."],
  [/Too many/i, "درخواست‌ها زیاد است؛ یک دقیقه صبر کنید."], [/Another narration/i, "یک صداسازی دیگر در حال اجراست."],
  [/Invalid credentials/i, "ایمیل یا گذرواژه درست نیست، یا حساب موقتاً قفل شده است."], [/Approve the script/i, "ابتدا متن را تأیید کنید."],
  [/approve the article/i, "ابتدا متن مقاله را بررسی و تأیید کنید."], [/must be approved|needs approval|approval/i, "این مورد ابتدا باید تأیید شود."],
  [/already exists|duplicat/i, "این مورد قبلاً ثبت شده است."], [/current password/i, "گذرواژهٔ فعلی درست نیست."],
  [/cleared|no media|primary/i, "برای همهٔ صحنه‌ها رسانهٔ دارای مجوز لازم است."], [/keyring|WANGER_SECRETS_KEY/i, "انبار امن کلیدها در این دستگاه آماده نیست؛ متغیر WANGER_SECRETS_KEY را تنظیم کنید."],
];
function explain(error) {
  let text = error?.message || String(error);
  if (Array.isArray(text)) text = text.map(item => item.msg).join("; ");
  if (lang === "fa") for (const [pattern, fa] of FA_ERRORS) {
    const match = pattern.exec(text);
    if (match) return fa.replace("$1", match[1] || "") + (/[$]1/.test(fa) ? "" : ` (${text})`);
  }
  return text;
}
const fail = error => showToast(explain(error), true);

/** Run one action from a button: no double clicks, visible progress and errors. */
async function busy(button, action) {
  if (button?.disabled) return;
  if (button) { button.disabled = true; button.ariaBusy = "true"; button.setAttribute("aria-busy", "true"); }
  try { return await action(); } catch (error) { fail(error); } finally {
    if (button) { button.disabled = false; button.removeAttribute("aria-busy"); }
  }
}
/** Bind every [data-do] button inside a freshly rendered root. */
function actions(root, handlers) {
  root.addEventListener("click", event => {
    const button = event.target.closest("[data-do]");
    if (!button || !root.contains(button)) return;
    const handler = handlers[button.dataset.do];
    if (handler) { event.stopPropagation(); busy(button, () => handler(button.dataset, button)); }
  });
  root.querySelectorAll("form[data-form]").forEach(form => {
    form.onsubmit = event => {
      event.preventDefault();
      busy(event.submitter, () => handlers[form.dataset.form](values(form), form));
    };
  });
}
/** Give each render its own element, so old listeners never fire twice. */
function mount(html) {
  const root = document.createElement("div");
  root.innerHTML = html;
  $("#content").replaceChildren(root);
  return root;
}
const values = form => {
  const result = {};
  for (const field of form.elements) {
    if (!field.name || field.disabled) continue;
    if (field.type === "checkbox") result[field.name] = field.checked;
    else if (field.type === "number" || field.type === "range") result[field.name] = field.value === "" ? null : Number(field.value);
    else if (field.type !== "radio" || field.checked) result[field.name] = field.value;
  }
  return result;
};
const choice = (options, current) => options.map(([value, label]) => `<option value="${esc(value)}" ${String(value) === String(current ?? "") ? "selected" : ""}>${esc(label)}</option>`).join("");
function field(item) {
  const { name, label, type = "text", value = "", options, rows, required, help, min, max, step, attrs = "" } = item;
  const common = `name="${name}" ${required ? "required" : ""} ${attrs}`;
  if (type === "checkbox") return `<label class="check"><input type="checkbox" ${common} ${value ? "checked" : ""}> ${label}</label>`;
  let control;
  if (options) control = `<select ${common}>${choice(options, value)}</select>`;
  else if (rows) control = `<textarea ${common} rows="${rows}" maxlength="${max || 4000}">${esc(value)}</textarea>`;
  else control = `<input type="${type}" ${common} value="${esc(value)}" ${min !== undefined ? `min="${min}"` : ""} ${step ? `step="${step}"` : ""} ${max !== undefined ? (type === "number" ? `max="${max}"` : `maxlength="${max}"`) : ""}>`;
  return `<label>${label}${control}${help ? `<small class="muted">${help}</small>` : ""}</label>`;
}
/** Modal form. onSubmit may throw: the dialog stays open and shows the reason. */
function ask({ title, intro = "", fields = [], submit, danger, onSubmit }) {
  return new Promise(resolve => {
    const dialog = $("#ask");
    dialog.innerHTML = `<form><h2>${title}</h2>${intro}${fields.map(field).join("")}<p role="alert" class="note bad" hidden></p>
      <div class="row"><button type="submit" class="${danger ? "danger" : "primary"}">${submit || L("ذخیره", "Save")}</button><button type="button" data-close>${L("انصراف", "Cancel")}</button></div></form>`;
    const form = dialog.firstElementChild;
    let result = null;
    form.querySelector("[data-close]").onclick = () => dialog.close();
    dialog.onclose = () => resolve(result);
    form.onsubmit = async event => {
      event.preventDefault();
      const button = event.submitter, note = form.querySelector("[role=alert]");
      button.disabled = true; note.hidden = true;
      try {
        const data = values(form);
        result = (onSubmit ? await onSubmit(data) : data) ?? data;
        dialog.close();
      } catch (error) { note.textContent = explain(error); note.hidden = false; } finally { button.disabled = false; }
    };
    dialog.showModal();
  });
}
const sure = (title, text = "") => ask({ title, intro: text ? `<p>${text}</p>` : "", submit: L("بله، انجام شود", "Yes, continue"), danger: true });
/** Upload one file with visible progress. */
function upload(url, file, onProgress) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", url);
    request.setRequestHeader("Content-Type", file.type || "application/octet-stream");
    if (activeWorkspace) request.setRequestHeader("X-Wanger-Workspace", activeWorkspace);
    request.upload.onprogress = event => event.lengthComputable && onProgress(Math.round(event.loaded / event.total * 100));
    request.onerror = () => reject(Error(L("ارتباط قطع شد.", "The connection was lost.")));
    request.onload = () => {
      let data = {};
      try { data = JSON.parse(request.responseText); } catch { /* plain-text error */ }
      if (request.status < 300) resolve(data); else reject(Error(data.detail || request.responseText || "HTTP " + request.status));
    };
    request.send(file);
  });
}
async function download(url, name, options = {}) {
  const response = await fetch(url, { ...options, headers: { "X-Wanger-Workspace": activeWorkspace, "Content-Type": "application/json" } });
  if (!response.ok) { let detail = "HTTP " + response.status; try { detail = (await response.json()).detail; } catch { /* keep status */ } throw Error(detail); }
  const link = document.createElement("a");
  link.href = URL.createObjectURL(await response.blob());
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
}
/** Repeat a check while its element is still on screen. */
function poll(root, seconds, action) {
  const timer = setInterval(async () => {
    if (!root.isConnected) return clearInterval(timer);
    try { if (await action() === false) clearInterval(timer); } catch { /* try again on the next tick */ }
  }, seconds * 1000);
}
/** Ask the project's AI provider for a draft the person must accept. */
async function aiDraft(task, text, language, context = "") {
  const answer = await send("POST", `/api/projects/${selectedProject}/ai/tasks`, { task, text, language, context });
  return ask({
    title: L("پیش‌نویس هوش مصنوعی", "AI draft"),
    intro: `<p class="note warn">${L("این متن تأیید علمی نیست؛ هر ادعا را با منابع خودتان بررسی کنید.", "This is not verified. Check every fact against your own sources.")}</p><p class="muted">${esc(answer.provider)}</p>`,
    fields: [{ name: "text", label: L("متن را پیش از استفاده ویرایش کنید", "Edit before using"), rows: 12, max: 60000, value: answer.text }],
    submit: L("استفاده از این متن", "Use this text"),
  });
}

$("#menu").onclick = () => {
  const open = document.body.classList.toggle("menu-open");
  $("#menu").setAttribute("aria-expanded", open);
};
$("#nav").addEventListener("click", event => { const button = event.target.closest("[data-view]"); if (button) go(button.dataset.view); });
$("#theme").onclick = () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  localStorage.setItem("wanger_theme", next);
  dressPage();
};
$("#current-project").onchange = event => {
  selectedProject = event.target.value;
  sessionStorage.setItem("wanger_project", selectedProject);
  render();
};
$("#bell").onclick = () => busy(null, async () => {
  const box = $("#inbox");
  if (!box.hidden) { box.hidden = true; return; }
  const items = await drawBell();
  box.innerHTML = `<h3>${L("اعلان‌ها", "Notifications")}</h3>` + (items.map(item =>
    `<article>${item.read_at ? "" : "● "}${esc(item.message)}<br><small class="muted">${when(item.created_at)}</small></article>`).join("") || nothing(L("اعلانی نیست.", "No notifications.")));
  box.hidden = false;
  await send("POST", "/api/notifications/read");
  $("#bell-count").hidden = true;
});
document.addEventListener("click", event => { if (!event.target.closest("#inbox,#bell")) $("#inbox").hidden = true; });
document.addEventListener("keydown", event => {
  if (event.key !== "Escape") return;
  $("#inbox").hidden = true;
  document.body.classList.remove("menu-open");
});
