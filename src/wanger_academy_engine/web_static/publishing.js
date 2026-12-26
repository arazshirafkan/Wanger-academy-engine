/* Content repurposing and the multi-platform publishing center. */
"use strict";
let clipSource = null, postDraft = null, publishTab = "posts", calendarShift = 0;
const DRAFT_KINDS = () => ({ titles: L("پیشنهاد عنوان", "Title ideas"), description: L("توضیحات ویدیو", "Video description"), hashtags: L("هشتگ‌ها", "Hashtags"), social_caption: L("کپشن شبکه‌های اجتماعی", "Social caption"), summary: L("خلاصه", "Summary"), blog: L("مقالهٔ وبلاگ", "Blog article") });
const SHAPES = () => [["portrait_fhd", L("عمودی 9:16", "Vertical 9:16")], ["square", L("مربع 1:1", "Square 1:1")], ["landscape_fhd", L("افقی 16:9", "Wide 16:9")]];

async function renderRepurpose() {
  if (!selectedProject) needProject();
  const [{ renders }, { drafts }, scripts, media] = await Promise.all([api(P() + "/renders"), api(P() + "/drafts"), api(P() + "/scripts"), api(P() + "/media")]);
  const approved = scripts.filter(s => s.status === "approved"), source = renders.find(r => r.path === clipSource) || renders[0];
  clipSource = source?.path || null;
  const highlights = source ? (await api(`${P()}/renders/highlights?path=${enc(source.path)}`).catch(() => ({ highlights: [] }))) : { highlights: [] };
  const ideas = highlights.highlights || highlights, kinds = DRAFT_KINDS(), images = media.assets.filter(a => a.type === "image" && a.has_file && a.rights_status === "cleared");
  const root = mount((source ? card(L("ویدیوی کوتاه از ویدیوی آماده", "Short clips from a finished video"), `
      <label>${L("ویدیوی مبدأ", "Source video")} <select id="source">${choice(renders.map(r => [r.path, r.name]), source.path)}</select></label>
      <video class="studio-video" id="source-video" controls preload="metadata" src="${pathUrl(source.path)}"></video>
      <form data-form="clip" id="clip" class="toolbar"><label>${L("شروع (ثانیه)", "Start (s)")}<input name="start" type="number" min="0" step="0.1" value="0" required></label><button type="button" data-do="mark" data-field="start">${L("از محل پخش", "From player")}</button><label>${L("پایان (ثانیه)", "End (s)")}<input name="end" type="number" min="1" step="0.1" value="${Math.min(30, (source.duration_ms || 30000) / 1000).toFixed(1)}" required></label><button type="button" data-do="mark" data-field="end">${L("از محل پخش", "From player")}</button>
      <label>${L("شکل", "Shape")}<select name="format">${choice(SHAPES())}</select></label><label>${L("جای‌گیری", "Fit")}<select name="fit">${choice([["blur", L("زمینهٔ محو", "Blurred sides")], ["cover", L("پرکردن کادر", "Fill frame")], ["contain", L("کامل", "Fit whole")]])}</select></label><label>${L("عنوان روی ویدیو", "Title on the video")}<input name="title" maxlength="200"></label><button class="primary">${L("ساخت و باز کردن در تدوین", "Create and open in editor")}</button>${btn("thumb", L("ساخت تصویر بندانگشتی از این لحظه", "Make thumbnail from this moment"))}</form>
      ${ideas.length ? `<h3>${L("بخش‌های پیشنهادی (بر اساس مرز بخش‌های نریشن)", "Suggested parts (from narration section boundaries)")}</h3><div class="grid two">${ideas.map((h, i) => `<article class="item"><b dir="auto">${esc(h.title)}</b><span class="muted">${clock(h.start_ms)} – ${clock(h.end_ms)}</span><p dir="auto">${esc(h.preview)}</p>${btn("useIdea", L("استفاده", "Use"), "", `data-index="${i}"`)}</article>`).join("")}</div>` : ""}`)
    : card(L("ویدیوی کوتاه", "Short clips"), nothing(L("ابتدا یک ویدیو بسازید.", "Create a video first."), btn("editor", L("رفتن به تدوین", "Open editor"), "primary")))) +
    card(L("متن‌های انتشار", "Publishing texts"), `${approved.length ? `<form data-form="draft" class="toolbar"><label>${L("نوع متن", "Text type")}<select name="kind">${choice(Object.entries(kinds))}</select></label><label>${L("از متن", "From script")}<select name="script_id">${choice(approved.map((s, i) => [s.id, `${i + 1} · ${s.id.slice(0, 8)}`]))}</select></label><label class="check"><input type="checkbox" name="use_ai"> ${L("با هوش مصنوعی", "Use AI")}</label><button class="primary">${L("ساخت پیش‌نویس", "Create draft")}</button></form>` : nothing(L("ابتدا متن ویدیو را تأیید کنید.", "Approve the script first."))}
      <div class="stack">${drafts.map(d => `<article class="item"><div class="row"><b>${esc(kinds[d.kind] || d.kind)}</b>${pill(d.status)}<span class="pill">${d.origin === "ai" ? "AI" : L("از متن", "From script")}</span></div><textarea dir="auto" rows="${d.kind === "blog" ? 14 : 5}" data-body="${d.id}" aria-label="${esc(kinds[d.kind] || d.kind)}">${esc(d.body)}</textarea><div class="row">${btn("saveDraft", L("ذخیره", "Save"), "", `data-id="${d.id}"`)}${d.status === "approved" ? "" : btn("approveDraft", L("بررسی کردم؛ تأیید", "Reviewed; approve"), "primary", `data-id="${d.id}"`)}${btn("copyDraft", L("کپی", "Copy"), "", `data-id="${d.id}"`)}${d.kind === "blog" && d.status === "approved" && source ? btn("website", L("بستهٔ وب‌سایت", "Website package"), "", `data-id="${d.id}"`) : ""}${btn("dropDraft", L("حذف", "Delete"), "danger", `data-id="${d.id}"`)}</div></article>`).join("")}</div>`));
  const again = () => renderRepurpose(), body = id => root.querySelector(`[data-body="${id}"]`).value;
  const saveDraft = async id => { if (body(id) !== drafts.find(d => d.id === id).body) await send("PATCH", `${P()}/drafts/${id}`, { body: body(id) }); };
  if ($("#source")) $("#source").onchange = event => { clipSource = event.target.value; again(); };
  actions(root, {
    editor: () => go("editor"),
    mark: data => { $("#clip").elements[data.field].value = $("#source-video").currentTime.toFixed(1); },
    useIdea: data => { const h = ideas[data.index], form = $("#clip").elements; form.start.value = h.start_ms / 1000; form.end.value = h.end_ms / 1000; form.title.value = h.title; $("#source-video").currentTime = h.start_ms / 1000; $("#clip").scrollIntoView({ block: "center" }); },
    clip: async form => { openTimeline = (await send("POST", P() + "/clips", { render_path: source.path, start_ms: Math.round(form.start * 1000), end_ms: Math.round(form.end * 1000), format: form.format, fit: form.fit, title: form.title })).id; await go("editor"); },
    thumb: async () => { await ask({ title: L("تصویر بندانگشتی", "Thumbnail"), fields: [{ name: "text", label: L("متن روی تصویر (اختیاری)", "Text on the image (optional)"), max: 120 }, { name: "format", label: L("شکل", "Shape"), options: SHAPES(), value: "landscape_fhd" }], onSubmit: form => send("POST", P() + "/thumbnails", { ...form, render_path: source.path, at_ms: Math.round($("#source-video").currentTime * 1000) }) }) && showToast(L("تصویر در کتابخانهٔ رسانه ذخیره شد.", "Saved to the media library.")); },
    draft: async form => { await send("POST", P() + "/drafts", form); await again(); },
    saveDraft: async data => { await saveDraft(data.id); await again(); },
    approveDraft: async data => { await saveDraft(data.id); await send("POST", `${P()}/drafts/${data.id}/approvals`); await again(); },
    copyDraft: async data => { await navigator.clipboard.writeText(body(data.id)); showToast(L("کپی شد", "Copied")); },
    dropDraft: async data => { if (await sure(L("این پیش‌نویس حذف شود؟", "Delete this draft?"))) { await send("DELETE", `${P()}/drafts/${data.id}`); await again(); } },
    website: data => ask({ title: L("بستهٔ آمادهٔ وب‌سایت", "Website package"), intro: `<p class="muted">${L("یک فایل ZIP شامل صفحهٔ HTML، ویدیو، زیرنویس و مقاله.", "A ZIP with an HTML page, video, subtitles, and the article.")}</p>`, fields: [{ name: "title", label: L("عنوان صفحه", "Page title"), required: true, max: 300 }, { name: "thumbnail_asset_id", label: L("تصویر", "Image"), options: [["", "—"], ...images.map(a => [a.id, a.title])] }], submit: L("دانلود", "Download"), onSubmit: form => download(P() + "/website-package", "website-package.zip", { method: "POST", body: JSON.stringify({ render_path: source.path, draft_id: data.id, title: form.title, thumbnail_asset_id: form.thumbnail_asset_id || null }) }) }),
  });
}

/* Publishing center ---------------------------------------------------------- */

const PRIVACY = { youtube: [["private", "خصوصی", "Private"], ["unlisted", "فهرست‌نشده", "Unlisted"], ["public", "عمومی", "Public"]], linkedin: [["PUBLIC", "عمومی", "Public"], ["CONNECTIONS", "فقط ارتباط‌ها", "Connections only"]] };
const TIKTOK_PRIVACY = { PUBLIC_TO_EVERYONE: ["همه", "Everyone"], MUTUAL_FOLLOW_FRIENDS: ["دوستان", "Friends"], FOLLOWER_OF_CREATOR: ["دنبال‌کنندگان", "Followers"], SELF_ONLY: ["فقط خودم", "Only me"] };
const zone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
const DAYS = () => [L("دوشنبه", "Monday"), L("سه‌شنبه", "Tuesday"), L("چهارشنبه", "Wednesday"), L("پنجشنبه", "Thursday"), L("جمعه", "Friday"), L("شنبه", "Saturday"), L("یکشنبه", "Sunday")];

async function renderPublishing() {
  const query = new URLSearchParams(location.search);
  if (query.has("connected") || query.has("connect_error")) {
    showToast(query.has("connected") ? L("حساب متصل شد.", "Account connected.") : L("اتصال ناموفق بود: ", "Connection failed: ") + query.get("connect_error"));
    history.replaceState(null, "", location.pathname);
    publishTab = "accounts";
  }
  if (postDraft && !postDraft.shown) return renderComposer();
  const [center, { posts }, projects] = await Promise.all([api("/api/publishing"), api("/api/publishing/posts"), api("/api/projects")]);
  const tabs = { posts: L("پست‌ها", "Posts"), calendar: L("تقویم", "Calendar"), accounts: L("حساب‌ها و پلتفرم‌ها", "Accounts and platforms"), rules: L("قوانین و زمان‌های ثابت", "Rules and weekly times") };
  const groups = [["draft", L("پیش‌نویس", "Drafts")], ["scheduled", L("زمان‌بندی", "Scheduled")], ["active", L("در صف", "In queue")], ["published", L("منتشرشده", "Published")], ["failed", L("ناموفق", "Failed")]];
  const group = status => ["queued", "uploading", "processing"].includes(status) ? "active" : status === "delivered" ? "published" : status;
  const root = mount((center.secure_storage.available ? "" : `<p class="note warn">${L("انبار امن کلیدها آماده نیست؛ اتصال حساب ممکن نیست. ", "Secure key storage is unavailable, so accounts cannot be connected. ")}${esc(center.secure_storage.reason || "")}</p>`) +
    (center.worker_running ? "" : `<p class="note warn">${L("پردازشگر داخلی خاموش است و هیچ پستی ارسال نمی‌شود. برنامه را بدون گزینهٔ --no-worker اجرا کنید.", "The built-in worker is off, so no post is sent. Start the application without --no-worker.")}</p>`) +
    `<div class="cards">${groups.map(([key, label]) => metric(label, num(posts.filter(p => group(p.status) === key).length))).join("")}${metric(L("حساب‌ها", "Accounts"), `${num(center.accounts.length)} / ${num(center.account_limit)}`)}</div>
    <section class="panel"><div class="tabs" role="tablist">${Object.entries(tabs).map(([key, label]) => `<button role="tab" aria-selected="${publishTab === key}" data-do="tab" data-tab="${key}">${label}</button>`).join("")}</div><div id="tab"></div></section>`);
  const again = () => renderPublishing(), postCard = p => `<article class="item" data-group="${group(p.status)}" data-text="${esc((p.title + " " + p.account + " " + p.platform).toLowerCase())}">
    <div class="row">${pill(p.status, p.needs_check ? L("نیاز به بررسی دستی", "Check the platform") : undefined)}${p.approval === "approved" ? pill("approved", L("تأییدشده", "Approved")) : ["draft", "scheduled"].includes(p.status) ? pill("pending", L("منتظر تأیید", "Needs approval")) : ""}<span class="pill">${esc(p.platform)} · ${esc(p.account)}</span>${p.ai_generated ? `<span class="pill">AI</span>` : ""}</div>
    <h3 dir="auto">${esc(p.title)}</h3><p class="muted" dir="auto">${esc(p.description.slice(0, 180))}</p>
    ${["uploading", "processing"].includes(p.status) ? `<div class="meter"><i style="width:${p.progress}%"></i></div>` : ""}
    ${p.scheduled_at && p.status === "scheduled" ? `<span>🗓 ${when(p.scheduled_at)}</span>` : ""}${p.published_at ? `<span class="muted">${when(p.published_at)}</span>` : ""}
    ${p.error ? `<p class="note bad" dir="auto">${esc(p.error)}</p>` : ""}${p.detail ? `<p class="muted" dir="auto">${esc(p.detail)}</p>` : ""}
    ${p.metrics ? `<p>${Object.entries(p.metrics).map(([k, v]) => `${esc(k)}: <b>${num(v)}</b>`).join(" · ")} <span class="muted">${when(p.metrics_at)}</span></p>` : ""}
    <div class="row">${/^https:/.test(p.remote_url || "") ? `<a class="button" href="${esc(p.remote_url)}" target="_blank" rel="noopener noreferrer">${L("مشاهده در پلتفرم", "View on platform")}</a>` : ""}
    ${["draft", "scheduled"].includes(p.status) && p.approval !== "approved" ? btn("approve", L("بررسی و تأیید", "Review and approve"), "primary", `data-id="${p.id}"`) : ""}${p.status === "draft" ? btn("send", L("ارسال یا زمان‌بندی", "Send or schedule"), p.approval === "approved" ? "primary" : "", `data-id="${p.id}"`) : ""}
    ${["draft", "scheduled", "failed"].includes(p.status) ? btn("edit", L("ویرایش", "Edit"), "", `data-id="${p.id}"`) : ""}${["draft", "scheduled", "queued", "uploading"].includes(p.status) ? btn("cancel", L("لغو", "Cancel"), "danger", `data-id="${p.id}"`) : ""}${p.status === "failed" ? btn("retry", L("تلاش دوباره", "Retry"), "", `data-id="${p.id}"`) : ""}
    ${p.status === "published" && center.platforms.find(x => x.platform === p.platform)?.supports.includes("analytics") ? btn("metrics", L("به‌روزرسانی آمار", "Refresh statistics"), "", `data-id="${p.id}"`) : ""}${btn("history", L("تاریخچه", "History"), "", `data-id="${p.id}"`)}</div></article>`;
  const tab = $("#tab");
  if (publishTab === "posts") {
    tab.innerHTML = `<div class="toolbar"><label>${L("جست‌وجو", "Search")}<input type="search" id="post-text"></label><label>${L("وضعیت", "Status")}<select id="post-group">${choice([["", L("همه", "All")], ...groups])}</select></label>${btn("compose", L("پست جدید", "New post"), "primary", projects.length && center.accounts.length ? "" : "disabled")}</div>${center.accounts.length ? "" : `<p class="note">${L("برای ساخت پست، ابتدا یک حساب وصل کنید.", "Connect an account before creating a post.")} ${btn("tab", L("اتصال حساب", "Connect account"), "link", 'data-tab="accounts"')}</p>`}<div class="grid two">${posts.map(postCard).join("") || nothing(L("هنوز پستی ندارید.", "No posts yet."))}</div>`;
    const filter = () => tab.querySelectorAll("[data-group]").forEach(n => { n.hidden = !n.dataset.text.includes($("#post-text").value.toLowerCase()) || ($("#post-group").value && n.dataset.group !== $("#post-group").value); });
    $("#post-text").oninput = filter; $("#post-group").onchange = filter;
  } else if (publishTab === "calendar") {
    const today = new Date(), first = new Date(today.getFullYear(), today.getMonth(), today.getDate() - (today.getDay() + (lang === "fa" ? 1 : 6)) % 7 + calendarShift * 28);
    const day = i => new Date(first.getFullYear(), first.getMonth(), first.getDate() + i), locale = lang === "fa" ? "fa-IR" : "en-GB";
    const dated = posts.filter(p => p.status !== "cancelled").map(p => ({ p, at: new Date(p.published_at || p.scheduled_at || NaN) })).filter(x => !isNaN(x.at));
    tab.innerHTML = `<div class="toolbar">${btn("shift", L("قبلی", "Earlier"), "", 'data-by="-1"')}<b>${day(0).toLocaleDateString(locale, { dateStyle: "medium" })} – ${day(27).toLocaleDateString(locale, { dateStyle: "medium" })}</b>${btn("shift", L("بعدی", "Later"), "", 'data-by="1"')}</div><div class="calendar">${[0, 1, 2, 3, 4, 5, 6].map(i => `<div class="head">${day(i).toLocaleDateString(locale, { weekday: "short" })}</div>`).join("")}${[...Array(28).keys()].map(i => { const d = day(i); return `<div class="${d.toDateString() === today.toDateString() ? "today" : ""}">${d.toLocaleDateString(locale, { day: "numeric", month: "short" })}${dated.filter(x => x.at.toDateString() === d.toDateString()).map(x => `<button data-do="history" data-id="${x.p.id}" title="${esc(x.p.title)}">${x.at.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit" })} ${esc(x.p.platform)}: ${esc(x.p.title)}</button>`).join("")}</div>`; }).join("")}</div>`;
  } else if (publishTab === "accounts") {
    tab.innerHTML = `<h3>${L("حساب‌های متصل", "Connected accounts")}</h3>${center.accounts.map(a => `<div class="project"><span><b>${esc(a.platform_label)}</b> · ${esc(a.label)}</span><div class="row">${pill(a.status)}${btn("disconnect", L("قطع اتصال", "Disconnect"), "danger", `data-id="${a.id}"`)}</div></div>`).join("") || nothing(L("حسابی متصل نیست.", "No accounts yet."))}
      <h3>${L("پلتفرم‌ها", "Platforms")}</h3><div class="grid two">${center.platforms.map(p => `<article class="item"><div class="row"><b>${esc(p.label)}</b>${p.auth === "oauth" ? pill(p.app_configured ? "done" : "pending", p.app_configured ? L("برنامهٔ OAuth ثبت شده", "OAuth app ready") : L("نیاز به ثبت برنامه", "App setup needed")) : ""}</div>
      <details><summary>${L("پیش‌نیازها و محدودیت‌ها", "Requirements and limits")}</summary><ul dir="ltr">${p.notes.map(n => `<li>${esc(n)}</li>`).join("")}</ul>${p.max_seconds ? `<p class="muted">${L("حداکثر", "Up to")} ${num(Math.floor(p.max_seconds / 60))} ${L("دقیقه", "minutes")}${p.max_mb ? ` · ${num(p.max_mb)} MB` : ""}</p>` : ""}<a href="${esc(p.docs_url)}" target="_blank" rel="noopener noreferrer">${L("مستندات رسمی", "Official documentation")}</a></details>
      <div class="row">${p.auth === "oauth" ? btn("app", L("تنظیم برنامهٔ OAuth", "OAuth app settings"), "", `data-platform="${p.platform}"`) + btn("connect", L("اتصال حساب", "Connect account"), "primary", `data-platform="${p.platform}" ${p.app_configured && center.secure_storage.available ? "" : "disabled"}`) : btn("credentials", L("اتصال", "Connect"), "primary", `data-platform="${p.platform}" ${center.secure_storage.available ? "" : "disabled"}`)}</div></article>`).join("")}</div>`;
  } else {
    tab.innerHTML = `<form data-form="policy" class="toolbar"><label class="check"><input type="checkbox" name="require_approval" ${center.policy.require_approval ? "checked" : ""}> ${L("هر پست پیش از ارسال باید تأیید شود", "Every post needs approval before sending")}</label><label>${L("حداکثر تلاش خودکار", "Automatic attempts")}<input type="number" name="max_attempts" min="1" max="10" value="${center.policy.max_attempts}"></label><button class="primary">${L("ذخیره", "Save")}</button></form>
      <h3>${L("زمان‌های ثابت هفتگی", "Weekly publishing times")}</h3><p class="muted">${L("پست‌ها می‌توانند خودکار در اولین زمان خالی قرار بگیرند.", "Posts can take the next free weekly time.")}</p>${center.slots.map(s => `<div class="project"><span>${DAYS()[s.weekday]} · ${esc(s.time)} · ${esc(s.timezone)}</span>${btn("dropSlot", L("حذف", "Delete"), "danger", `data-id="${s.id}"`)}</div>`).join("")}
      <form data-form="slot" class="toolbar"><label>${L("روز", "Day")}<select name="weekday">${choice(DAYS().map((d, i) => [i, d]))}</select></label><label>${L("ساعت", "Time")}<input type="time" name="time" value="18:30" required></label><label>${L("منطقهٔ زمانی", "Time zone")}<input name="timezone" value="${esc(zone())}" required></label><button>${L("افزودن", "Add")}</button></form>`;
  }
  const post = id => posts.find(p => p.id === id), url = id => "/api/publishing/posts/" + id;
  actions(root, {
    tab: data => { publishTab = data.tab; return again(); }, shift: data => { calendarShift += Number(data.by); return again(); },
    compose: () => { postDraft = { project_id: selectedProject || projects[0].id }; return renderComposer(); },
    app: data => ask({
      title: L("تنظیم برنامهٔ OAuth", "OAuth app settings"),
      intro: `<p>${L("در پنل توسعه‌دهندگان پلتفرم یک برنامه بسازید و این نشانی را به‌عنوان Redirect URI وارد کنید:", "Create an app in the platform's developer console and register this redirect URI:")}</p><input readonly dir="ltr" style="width:100%" value="${esc(center.callback_url)}" onfocus="this.select()"><p class="muted">${L("کلیدها روی سرور رمزنگاری می‌شوند و دوباره نمایش داده نمی‌شوند.", "Keys are encrypted on the server and never shown again.")}</p>`.replace(' onfocus="this.select()"', ""),
      fields: [{ name: "client_id", label: "Client ID / Key", required: true, max: 500, attrs: 'autocomplete="off" dir="ltr"' }, { name: "client_secret", label: "Client secret", type: "password", required: true, max: 1000, attrs: 'autocomplete="new-password" dir="ltr"' }],
      onSubmit: form => send("PUT", `/api/publishing/platforms/${data.platform}/app`, form),
    }).then(done => done && again()),
    connect: async data => { location.href = (await send("POST", `/api/publishing/platforms/${data.platform}/connect`)).url; },
    credentials: async data => {
      const wordpress = data.platform === "wordpress";
      await ask({
        title: wordpress ? L("اتصال وردپرس", "Connect WordPress") : L("اتصال وب‌هوک", "Connect a webhook"),
        intro: `<p class="muted">${wordpress ? L("در وردپرس از بخش کاربران ← شناسنامه یک «رمز عبور برنامه» بسازید؛ رمز اصلی را وارد نکنید.", "In WordPress, open Users → Profile and create an application password. Do not use your main password.") : L("ویدیو و مشخصات با امضای HMAC به این نشانی فرستاده می‌شود.", "The video and details are sent to this address with an HMAC signature.")}</p>`,
        fields: [{ name: "url", label: L("نشانی https", "https address"), type: "url", required: true, max: 500, attrs: 'dir="ltr"' }, ...(wordpress ? [{ name: "username", label: L("نام کاربری", "Username"), required: true, max: 200 }] : []), { name: "password", label: wordpress ? L("رمز عبور برنامه", "Application password") : L("کلید امضا (حداقل ۱۶ نویسه)", "Signing secret (16+ characters)"), type: "password", required: true, max: 500, attrs: `autocomplete="new-password" ${wordpress ? "" : 'minlength="16"'}` }],
        onSubmit: form => send("POST", `/api/publishing/platforms/${data.platform}/credentials`, form),
      }) && again();
    },
    disconnect: async data => { if (await sure(L("اتصال این حساب قطع شود؟", "Disconnect this account?"), L("پست‌های زمان‌بندی‌شدهٔ آن لغو می‌شوند.", "Its scheduled posts are cancelled."))) { await send("DELETE", "/api/publishing/accounts/" + data.id); await again(); } },
    policy: async form => { await send("PUT", "/api/publishing/policy", form); showToast(L("ذخیره شد", "Saved")); },
    slot: async form => { await send("POST", "/api/publishing/slots", { ...form, weekday: Number(form.weekday) }); await again(); },
    dropSlot: async data => { await send("DELETE", "/api/publishing/slots/" + data.id); await again(); },
    approve: async data => {
      const p = post(data.id);
      await ask({ title: L("بررسی پیش از انتشار", "Review before publishing"), submit: L("تأیید می‌کنم", "Approve"), intro: `<video class="studio-video" controls src="${pathUrl(p.media_path)}"></video><p>${pill("", p.platform + " · " + p.account)}</p><h3 dir="auto">${esc(p.title)}</h3><p dir="auto" style="white-space:pre-wrap">${esc(p.description)}</p><p class="muted">${esc((p.tags || []).join(", "))}</p><pre>${esc(JSON.stringify({ ...p.options, article_html: undefined }, null, 1))}</pre>`, onSubmit: () => send("POST", url(p.id) + "/approvals") }) && again();
    },
    send: async data => {
      const p = post(data.id);
      await ask({
        title: L("ارسال یا زمان‌بندی", "Send or schedule"), intro: p.approval !== "approved" && center.policy.require_approval ? `<p class="note warn">${L("این پست ابتدا باید تأیید شود.", "This post must be approved first.")}</p>` : "",
        fields: [{ name: "mode", label: L("زمان", "When"), options: [["now", L("همین حالا", "Now")], ["at", L("در زمان مشخص", "At a set time")], ...(center.slots.length ? [["slot", L("اولین زمان ثابت خالی", "Next free weekly time")]] : [])] }, { name: "at", label: L("تاریخ و ساعت (برای زمان مشخص)", "Date and time (for a set time)"), type: "datetime-local" }, { name: "timezone", label: L("منطقهٔ زمانی", "Time zone"), value: zone() }], submit: L("ثبت", "Confirm"),
        onSubmit: form => { if (form.mode === "at" && !form.at) throw Error(L("تاریخ و ساعت را انتخاب کنید.", "Choose a date and time.")); return send("POST", url(p.id) + "/send", { when: form.mode === "at" ? form.at : null, timezone: form.timezone, next_slot: form.mode === "slot" }); },
      }) && again();
    },
    edit: async data => {
      const p = post(data.id);
      await ask({ title: L("ویرایش پست", "Edit post"), intro: `<p class="muted">${L("هر تغییر، تأیید قبلی را باطل می‌کند.", "Any change removes the earlier approval.")}</p>`, fields: [{ name: "title", label: L("عنوان", "Title"), required: true, max: 300, value: p.title }, { name: "description", label: L("توضیحات", "Description"), rows: 6, max: 100000, value: p.description }, { name: "tags", label: L("برچسب‌ها", "Tags"), value: (p.tags || []).join(", ") }], onSubmit: form => send("PATCH", url(p.id), { ...form, tags: splitTags(form.tags) }) }) && again();
    },
    cancel: async data => { if (await sure(L("این پست لغو شود؟", "Cancel this post?"))) { await send("POST", url(data.id) + "/cancel"); await again(); } },
    retry: async data => {
      const p = post(data.id);
      if (p.needs_check && !await sure(L("آیا پلتفرم را بررسی کردید؟", "Did you check the platform?"), L("ممکن است ارسال قبلی منتشر شده باشد. فقط اگر در حساب خود ویدیو را ندیدید ادامه دهید، وگرنه پست تکراری می‌شود.", "The earlier upload may have been published. Continue only if the video is not in your account; otherwise it will be duplicated."))) return;
      await send("POST", url(p.id) + "/retry", { confirmed: p.needs_check }); await again();
    },
    metrics: async data => { await send("POST", url(data.id) + "/metrics"); await again(); },
    history: async data => { const { events } = await api(url(data.id) + "/history"); await ask({ title: L("تاریخچهٔ پست", "Post history"), submit: L("بستن", "Close"), intro: `<h3>${esc(post(data.id).title)}</h3>` + events.map(e => `<p><b>${esc(e.event)}</b> <span class="muted">${when(e.occurred_at)}</span><br><span dir="auto">${esc(e.detail || "")}</span></p>`).join("") }); },
  });
  if (posts.some(p => group(p.status) === "active")) poll(root, 4, async () => {
    const fresh = (await api("/api/publishing/posts")).posts;
    if (!$("#ask").open && fresh.some(p => { const old = post(p.id); return old && (old.status !== p.status || old.progress !== p.progress); })) { again(); return false; }
  });
}
const splitTags = text => text.split(/[,،\n]/).map(x => x.trim().replace(/^#/, "")).filter(Boolean);

async function renderComposer() {
  postDraft.shown = true;
  const project = postDraft.project_id, base = "/api/projects/" + project;
  const [center, projects, { renders }, media, { drafts }] = await Promise.all([api("/api/publishing"), api("/api/projects"), api(base + "/renders"), api(base + "/media"), api(base + "/drafts")]);
  const images = media.assets.filter(a => a.type === "image" && a.has_file && a.rights_status === "cleared"), ready = drafts.filter(d => d.status === "approved");
  const root = mount(card(L("پست جدید", "New post"), !center.accounts.length ? nothing(L("ابتدا یک حساب وصل کنید.", "Connect an account first."), btn("accounts", L("اتصال حساب", "Connect account"), "primary")) : !renders.length ? `<label>${L("پروژه", "Project")} <select id="project">${choice(projects.map(p => [p.id, p.title]), project)}</select></label>` + nothing(L("این پروژه هنوز ویدیویی ندارد.", "This project has no finished video.")) : `
    <form data-form="create" class="stack" id="composer"><div class="toolbar"><label>${L("پروژه", "Project")}<select id="project">${choice(projects.map(p => [p.id, p.title]), project)}</select></label>
    <label>${L("ویدیو", "Video")}<select name="media_path">${choice(renders.map(r => [r.path, `${r.name} · ${r.width}×${r.height} · ${clock(r.duration_ms || 0)}`]), postDraft.media_path)}</select></label></div>
    <video class="studio-video" id="preview" controls preload="metadata"></video>
    <fieldset><legend>${L("حساب‌ها (برای هرکدام یک پست جدا ساخته می‌شود)", "Accounts (one separate post for each)")}</legend>${center.accounts.map(a => `<label class="check"><input type="checkbox" data-account="${a.id}" ${a.status === "connected" ? "" : "disabled"}> ${esc(a.platform_label)} · ${esc(a.label)} ${a.status === "connected" ? "" : pill(a.status)}</label>`).join("")}</fieldset>
    ${ready.length ? `<label>${L("استفاده از متن تأییدشده", "Use an approved text")} <select id="ready">${choice([["", "—"], ...ready.map(d => [d.id, `${DRAFT_KINDS()[d.kind]} · ${d.body.slice(0, 40)}`])])}</select></label>` : ""}
    ${field({ name: "title", label: L("عنوان", "Title"), required: true, max: 300, attrs: 'dir="auto"' })}${field({ name: "description", label: L("توضیحات یا کپشن", "Description or caption"), rows: 6, max: 100000, attrs: 'dir="auto"' })}<div id="limits" class="muted" aria-live="polite"></div>${field({ name: "tags", label: L("برچسب‌ها (با ویرگول)", "Tags, separated by commas") })}
    ${field({ name: "thumbnail", label: L("تصویر بندانگشتی", "Thumbnail"), options: [["", L("خودکار", "Automatic")], ...images.map(a => [a.id, a.title])] })}
    <div id="platform-options" class="stack"></div>
    ${field({ name: "include_captions", type: "checkbox", label: L("زیرنویس هم فرستاده شود (در پلتفرم‌های پشتیبان)", "Send subtitles where supported"), value: true })}${field({ name: "ai_generated", type: "checkbox", label: L("ویدیو محتوای واقع‌نمای ساختهٔ هوش مصنوعی دارد", "Contains realistic AI-generated content") })}${field({ name: "allow_duplicate", type: "checkbox", label: L("اجازهٔ ارسال دوبارهٔ همین ویدیو به همین حساب", "Allow the same video to the same account again") })}
    <div class="row"><button class="primary">${L("ساخت پیش‌نویس برای بررسی", "Create drafts for review")}</button>${btn("back", L("انصراف", "Cancel"))}</div></form>`));
  const chosen = () => [...root.querySelectorAll("[data-account]:checked")].map(n => center.accounts.find(a => a.id === n.dataset.account)), extras = {};
  const platform = id => center.platforms.find(p => p.platform === id);
  const limits = () => {
    const form = $("#composer").elements, size = form.description.value.length;
    $("#limits").innerHTML = chosen().map(a => platform(a.platform)).filter((p, i, all) => all.indexOf(p) === i && p.text_limit).map(p => `<span class="pill ${size > p.text_limit ? "bad" : ""}">${esc(p.label)}: ${num(size)} / ${num(p.text_limit)}</span>`).join(" ");
  };
  const options = async () => {
    const box = $("#platform-options");
    for (const a of chosen()) {
      if (box.querySelector(`[data-options="${a.id}"]`)) continue;
      const p = platform(a.platform), part = document.createElement("fieldset");
      part.dataset.options = a.id;
      let live = extras[a.id];
      if (!live && ["youtube", "tiktok"].includes(a.platform)) live = extras[a.id] = await api(`/api/publishing/accounts/${a.id}/options`).catch(error => ({ error: explain(error) }));
      const privacy = a.platform === "tiktok" ? (live?.privacy_levels || []).map(k => [k, L(...(TIKTOK_PRIVACY[k] || [k, k]))]) : (PRIVACY[a.platform] || []).map(([k, fa, en]) => [k, L(fa, en)]), check = (name, label) => field({ name, type: "checkbox", label });
      part.innerHTML = `<legend>${esc(p.label)} · ${esc(a.label)}</legend>${live?.error ? `<p class="note bad">${esc(live.error)}</p>` : ""}` +
        (privacy.length ? field({ name: "privacy", label: L("چه کسی ببیند؟", "Who can see it?"), options: a.platform === "tiktok" ? [["", L("انتخاب کنید", "Choose")], ...privacy] : privacy, required: a.platform === "tiktok" }) : "") +
        (a.platform === "youtube" ? field({ name: "category", label: L("دسته‌بندی", "Category"), options: [["27", L("آموزش", "Education")], ["28", L("علم و فناوری", "Science & Technology")], ["26", L("راهنما و سبک", "Howto & Style")], ["22", L("افراد و وبلاگ", "People & Blogs")]] }) + field({ name: "playlist", label: L("فهرست پخش", "Playlist"), options: [["", "—"], ...(live?.playlists || []).map(x => [x.id, x.title])] }) + check("made_for_kids", L("مخصوص کودکان ساخته شده", "Made for kids")) : "") +
        (a.platform === "instagram" ? field({ name: "share_to_feed", type: "checkbox", value: true, label: L("در فید هم دیده شود", "Also show in feed") }) : "") +
        (a.platform === "tiktok" ? check("disable_comment", L("بدون نظر", "Disable comments")) + check("disable_duet", L("بدون دوئت", "Disable duet")) + check("disable_stitch", L("بدون استیچ", "Disable stitch")) : "") +
        (a.platform === "pinterest" ? field({ name: "link", type: "url", label: L("پیوند مقصد", "Destination link") }) : "") +
        (a.platform === "wordpress" ? field({ name: "article_draft_id", label: L("مقالهٔ تأییدشده", "Approved article"), options: [["", L("فقط ویدیو و توضیح", "Video and description only")], ...ready.filter(d => d.kind === "blog").map(d => [d.id, d.body.slice(0, 60)])] }) : "") +
        (p.supports.includes("draft") ? check("draft", L("به‌صورت پیش‌نویس در خود پلتفرم بماند", "Keep as a draft on the platform")) : "");
      box.append(part);
    }
    box.querySelectorAll("[data-options]").forEach(node => { if (!chosen().some(a => a.id === node.dataset.options)) node.remove(); });
    limits();
  };
  if ($("#project")) $("#project").onchange = event => { postDraft = { project_id: event.target.value }; renderComposer().catch(fail); };
  if ($("#composer")) {
    const form = $("#composer").elements, preview = () => { $("#preview").src = pathUrl(form.media_path.value); };
    preview();
    form.media_path.onchange = preview;
    form.description.oninput = limits;
    root.querySelectorAll("[data-account]").forEach(n => { n.onchange = () => options().catch(fail); });
    if ($("#ready")) $("#ready").onchange = event => {
      const d = ready.find(x => x.id === event.target.value);
      if (!d) return;
      if (d.kind === "titles") form.title.value = d.body.split("\n")[0].replace(/^[\d۰-۹.\-*\s]+/, "").slice(0, 300); else if (d.kind === "hashtags") form.tags.value = splitTags(d.body.replace(/\s+/g, ",")).join(", "); else form.description.value = d.body;
      limits();
    };
  }
  const leave = async tab => { postDraft = null; publishTab = tab; await renderPublishing(); };
  actions(root, {
    accounts: () => leave("accounts"), back: () => leave("posts"),
    create: async () => {
      const form = $("#composer").elements, accounts = chosen(), problems = [];
      if (!accounts.length) throw Error(L("حداقل یک حساب انتخاب کنید.", "Choose at least one account."));
      for (const a of accounts) {
        const part = root.querySelector(`[data-options="${a.id}"]`), picked = {};
        part?.querySelectorAll("[name]").forEach(n => { if (n.type === "checkbox") picked[n.name] = n.checked; else if (n.value) picked[n.name] = n.value; });
        try {
          await send("POST", "/api/publishing/posts", { project_id: project, account_id: a.id, media_path: form.media_path.value, title: form.title.value, description: form.description.value, tags: splitTags(form.tags.value), options: picked, thumbnail_asset_id: form.thumbnail.value || null, include_captions: form.include_captions.checked, ai_generated: form.ai_generated.checked, allow_duplicate: form.allow_duplicate.checked });
          root.querySelector(`[data-account="${a.id}"]`).checked = false;
        } catch (error) { problems.push(`${a.platform_label}: ${explain(error)}`); }
      }
      if (problems.length) throw Error(problems.join(" | "));
      await leave("posts");
    },
  });
}
