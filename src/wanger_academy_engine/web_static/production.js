/* Research, planning, script, narration, and media studios. */
"use strict";
const P = () => "/api/projects/" + selectedProject;
const LANGUAGES = () => [["fa", L("فارسی", "Persian")], ["en", L("انگلیسی", "English")]];
const needProject = () => { throw Error(L("ابتدا یک پروژه بسازید.", "Create a project first.")); };

/* Home ------------------------------------------------------------------- */

async function projectSteps() {
  const [research, plans, scripts, tracks, boards, media, renders] = await Promise.all([
    api(P() + "/research"), api(P() + "/plans"), api(P() + "/scripts"), api(P() + "/narration"),
    api(P() + "/storyboards"), api(P() + "/media"), api(P() + "/renders")]);
  const approved = items => items.some(item => item.status === "approved");
  return [
    ["research", L("تحقیق و ثبت منابع", "Research and sources"), L("منبع، ادعا و شواهد را ثبت کنید.", "Add sources, claims, and evidence."), research.claims.length > 0 && research.coverage.unsupported === 0],
    ["planning", L("طرح آموزشی", "Educational plan"), L("مخاطب، هدف‌ها و فصل‌ها را بنویسید و تأیید کنید.", "Describe the audience, goals, and chapters, then approve."), approved(plans.plans)],
    ["scripts", L("متن ویدیو", "Script"), L("متن هر بخش را بنویسید، بررسی و تأیید کنید.", "Write, review, and approve each section."), approved(scripts)],
    ["narration", L("نریشن", "Narration"), L("صدا بسازید، گوش بدهید و تأیید کنید.", "Generate the voice, listen, and approve."), approved(tracks)],
    ["storyboard", L("صحنه‌ها و تصاویر", "Scenes and visuals"), L("صحنه‌ها را بسازید و برای هرکدام تصویر بگذارید.", "Build scenes and give each one a visual."), boards.length > 0 && media.assets.some(a => a.used_in_scenes)],
    ["editor", L("تدوین و خروجی", "Edit and export"), L("در تایم‌لاین تدوین کنید و ویدیو بگیرید.", "Edit on the timeline and export the video."), renders.renders.length > 0],
    ["publishing", L("انتشار", "Publish"), L("حساب را وصل کنید و ویدیو را منتشر کنید.", "Connect an account and publish."), (await api("/api/publishing/posts?project_id=" + selectedProject)).posts.some(p => p.status === "published")],
  ];
}
const stepList = steps => {
  const next = steps.findIndex(step => !step[3]);
  return `<ol class="steps">${steps.map(([target, title, text, done], index) =>
    `<li class="${done ? "done" : index === next ? "now" : ""}"><div><b>${title}</b><br><span class="muted">${text}</span></div>${btn("go", done ? L("مشاهده", "Open") : L("شروع", "Start"), index === next ? "primary" : "", `data-view-name="${target}"`)}</li>`).join("")}</ol>`;
};
async function renderHome() {
  const data = await api("/api/dashboard");
  const project = selectedProject && data.active_projects ? await api(P()).catch(() => null) : null;
  const system = await api("/api/system/status");
  const missing = [
    !system.ffmpeg && L("FFmpeg برای ساخت ویدیو", "FFmpeg for video export"),
    !(system.voices.fa || system.voices.en) && L("eSpeak NG برای تولید صدا", "eSpeak NG for speech"),
  ].filter(Boolean);
  const root = mount(
    (missing.length ? `<p class="note warn">${L("این برنامه‌ها روی دستگاه نصب نیستند: ", "Not installed on this computer: ")}${missing.join(L("، ", ", "))}. ${btn("go", L("راهنما", "Help"), "link", 'data-view-name="guide"')}</p>` : "") +
    (project ? card(L("ادامهٔ کار: ", "Continue: ") + esc(project.title), '<div id="steps" class="muted">…</div>') :
      card(L("به وانگر آکادمی خوش آمدید", "Welcome to Wanger Academy"), nothing(L("با ساخت اولین پروژه شروع کنید؛ بعد قدم‌به‌قدم راهنمایی می‌شوید.", "Create your first project and follow the steps."), btn("new", L("ساخت پروژه", "Create a project"), "primary")))) +
    `<div class="cards">${metric(L("پروژهٔ فعال", "Active projects"), num(data.active_projects))}${metric(L("تکمیل‌شده", "Completed"), num(data.completed_projects))}${metric(L("بایگانی", "Archived"), num(data.archived_projects))}${metric(L("پیشرفت میانگین", "Average progress"), num(data.average_progress) + "%")}</div>` +
    (data.recent_projects.length ? card(L("پروژه‌های اخیر", "Recent projects"), projectRows(data.recent_projects), btn("new", L("پروژه جدید", "New project"), "primary")) : ""));
  actions(root, { new: () => $("#new-project").showModal(), go: data => go(data.viewName) });
  if (project) $("#steps").outerHTML = stepList(await projectSteps());
}

async function renderGuide() {
  const system = await api("/api/system/status"), fa = lang === "fa";
  const row = (name, good, help) => `<tr><td>${name}</td><td>${pill(good ? "done" : "failed", good ? L("آماده", "Ready") : L("نصب نیست", "Missing"))}</td><td class="muted">${help}</td></tr>`;
  mount(card(L("بررسی آمادگی دستگاه", "System check"), `<table class="table"><tbody>
    ${row("FFmpeg", system.ffmpeg && system.ffprobe, L("برای ساخت و بررسی ویدیو. دانلود: ffmpeg.org", "Exports and checks video. Get it from ffmpeg.org"))}
    ${row(L("صدای فارسی", "Persian voice"), system.voices.fa, "eSpeak NG / Piper")}
    ${row(L("صدای انگلیسی", "English voice"), system.voices.en, "eSpeak NG / Piper")}
    ${row(L("انبار امن کلیدها", "Secure key storage"), system.secure_storage, esc(system.secure_storage_reason || L("کلیدها رمزنگاری می‌شوند.", "Keys are encrypted.")))}
    ${row(L("پردازشگر پس‌زمینه", "Background worker"), system.worker_running, L("ویدیو می‌سازد و پست‌ها را منتشر می‌کند.", "Renders videos and publishes posts."))}
    </tbody></table><p class="muted">${L("فضای آزاد: ", "Free disk space: ")}${bytes(system.free_disk_bytes)}</p>`) +
  card(L("از صفر تا انتشار", "From zero to published"), `<ol>${(fa ? [
    "در «تحقیق» منابع را اضافه کنید، هر ادعای مهم را بنویسید و به بخشی از منبع وصل کنید.",
    "در «طرح آموزشی» مخاطب، هدف‌ها و فصل‌ها را مشخص و طرح را تأیید کنید.",
    "در «متن و اسکریپت» از روی طرح تأییدشده متن بسازید. خودتان بنویسید یا از هوش مصنوعی پیش‌نویس بگیرید، سپس تأیید کنید.",
    "در «نریشن» صدا تولید کنید، گوش بدهید، زمان‌بندی را تأیید کنید و مجوز فایل صدا را تأیید کنید.",
    "در «کتابخانه رسانه» عکس، ویدیو و موسیقی آپلود کنید و وضعیت مجوز هرکدام را مشخص کنید.",
    "در «استوری‌بورد» صحنه‌ها را خودکار بسازید و برای هر صحنه تصویر بگذارید.",
    "در «تدوین» استوری‌بورد و نریشن را وارد کنید، تغییر بدهید و دکمهٔ خروجی را بزنید.",
    "در «ویدیوها و رندر» پیشرفت را ببینید، ویدیو را پخش و دانلود کنید.",
    "در «مرکز انتشار» حساب را وصل کنید، پست را بررسی و تأیید کنید، سپس بفرستید یا زمان‌بندی کنید."] : [
    "In Research, add sources, write each important claim, and link it to a passage.",
    "In Planning, set the audience, goals, and chapters, then approve the plan.",
    "In Scripts, create a script from the approved plan. Write it yourself or request an AI draft, then approve it.",
    "In Narration, generate the voice, listen, confirm the timing, and clear the audio rights.",
    "In Media library, upload pictures, video, and music, and record the usage rights.",
    "In Storyboard, build scenes automatically and give each one a visual.",
    "In Video editor, import the storyboard and narration, make changes, and export.",
    "In Videos & rendering, follow progress, then watch and download the video.",
    "In Publishing center, connect an account, review and approve the post, then send or schedule it."]).map(x => `<li>${x}</li>`).join("")}</ol>`));
}

/* Research ---------------------------------------------------------------- */

const SOURCE_TYPES = () => [["book", L("کتاب", "Book")], ["journal_article", L("مقاله", "Journal article")], ["technical_report", L("گزارش فنی", "Technical report")], ["standard", L("استاندارد", "Standard")], ["website", L("وب‌سایت", "Website")], ["book_chapter", L("فصل کتاب", "Book chapter")], ["conference_paper", L("مقالهٔ همایش", "Conference paper")], ["thesis", L("پایان‌نامه", "Thesis")], ["dataset", L("مجموعه‌داده", "Dataset")], ["other", L("سایر", "Other")]];
const RELIABILITY = () => ["unrated", "high", "medium", "low"].map(key => [key, L(STATUS[key][0], STATUS[key][1])]);
let researchTab = "claims";

async function renderResearch() {
  if (!selectedProject) needProject();
  const data = await api(P() + "/research"), cover = data.coverage;
  const sourceById = Object.fromEntries(data.sources.map(item => [item.id, item]));
  const claimById = Object.fromEntries(data.claims.map(item => [item.id, item]));
  const claims = data.claims.map(claim => `<article class="item" data-search="${esc((claim.statement + " " + (claim.context || "")).toLowerCase())}">
    <div class="row">${pill(claim.coverage)}${claim.weak_sources_only ? pill("low", L("فقط منابع کم‌اعتبار", "Weak sources only")) : ""}${claim.citations ? `<span class="pill">${num(claim.citations)} ${L("استناد در متن", "script citations")}</span>` : ""}</div>
    <h3>${esc(claim.statement)}</h3>${claim.context ? `<p class="muted">${esc(claim.context)}</p>` : ""}
    ${claim.evidence.map(e => `<div class="quote"><div class="row">${pill(e.relationship)}<b>${esc(e.source_title)}</b><span class="muted">${esc(e.location)}</span>${btn("dropEvidence", "✕", "link", `data-claim="${claim.id}" data-id="${e.id}" aria-label="${L("حذف شاهد", "Remove evidence")}"`)}</div>${e.excerpt ? `«${esc(e.excerpt)}»` : ""}${e.notes ? `<br>${esc(e.notes)}` : ""}</div>`).join("")}
    <div class="row">${btn("evidence", L("افزودن شاهد", "Add evidence"), "", `data-claim="${claim.id}" ${data.sources.length ? "" : "disabled"}`)}${btn("editClaim", L("ویرایش", "Edit"), "", `data-id="${claim.id}"`)}${btn("dropClaim", L("حذف", "Delete"), "danger", `data-id="${claim.id}"`)}</div></article>`).join("");
  const sources = data.sources.map(s => `<article class="item" data-search="${esc((s.title + " " + s.authors.join(" ") + " " + (s.publisher || "")).toLowerCase())}">
    <div class="row">${pill(s.reliability)}<span class="pill">${esc(Object.fromEntries(SOURCE_TYPES())[s.type] || s.type)}</span></div><h3>${esc(s.title)}</h3>
    <dl class="facts">${[[L("نویسنده", "Authors"), s.authors.join(L("، ", ", "))], [L("ناشر", "Publisher"), s.publisher], [L("تاریخ", "Date"), s.publication_date], ["ISBN", s.isbn], ["DOI", s.doi], [L("دلیل امتیاز", "Rating reason"), s.rationale]].filter(x => x[1]).map(([a, b]) => `<dt>${a}</dt><dd>${esc(b)}</dd>`).join("")}</dl>
    ${/^https?:/.test(s.url || "") ? `<a href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">${L("باز کردن منبع", "Open source")}</a>` : ""}
    <div class="row">${btn("editSource", L("ویرایش و ارزیابی", "Edit and rate"), "", `data-id="${s.id}"`)}${btn("dropSource", L("حذف از پروژه", "Remove"), "danger", `data-id="${s.id}"`)}</div></article>`).join("");
  const showClaims = researchTab === "claims";
  const root = mount(card(L("پوشش شواهد", "Evidence coverage"), `<div class="cards">${metric(L("ادعاها", "Claims"), num(cover.total_claims))}${metric(L("دارای شواهد", "Supported"), num(cover.supported))}${metric(L("بدون شواهد", "Unsupported"), num(cover.unsupported))}${metric(L("دارای تناقض", "Disputed"), num(cover.disputed))}${metric(L("منابع", "Sources"), num(data.sources.length))}</div>
    <div class="meter" role="img" aria-label="${cover.percent}%"><i style="width:${cover.percent}%"></i></div><p class="muted">${L("«دارای شواهد» یعنی شما بخشی از یک منبع را به ادعا وصل کرده‌اید؛ درستی علمی را خود شما تأیید می‌کنید.", "“Supported” means you linked a source passage. You remain responsible for judging correctness.")}</p>`,
    btn("export", L("دانلود گزارش تحقیق", "Download research"))) +
    `<section class="panel"><div class="tabs" role="tablist"><button role="tab" aria-selected="${showClaims}" data-do="tab" data-tab="claims">${L("ادعاها و شواهد", "Claims and evidence")}</button><button role="tab" aria-selected="${!showClaims}" data-do="tab" data-tab="sources">${L("منابع", "Sources")}</button></div>
    <div class="toolbar"><input type="search" id="filter" placeholder="${L("جست‌وجو…", "Search…")}" aria-label="${L("جست‌وجو", "Search")}">${showClaims ? btn("addClaim", L("ادعای جدید", "New claim"), "primary") : btn("addSource", L("منبع جدید", "New source"), "primary") + btn("doi", L("افزودن با DOI", "Add by DOI"))}</div>
    <div class="grid two" id="records">${showClaims ? claims || nothing(L("هنوز ادعایی ثبت نشده است.", "No claims yet.")) : sources || nothing(L("هنوز منبعی ثبت نشده است.", "No sources yet."))}</div></section>`);
  $("#filter").oninput = event => root.querySelectorAll("[data-search]").forEach(node => { node.hidden = !node.dataset.search.includes(event.target.value.trim().toLowerCase()); });
  const again = () => renderResearch();
  const sourceForm = source => ask({
    title: source ? L("ویرایش منبع", "Edit source") : L("منبع جدید", "New source"),
    fields: [
      { name: "title", label: L("عنوان", "Title"), required: true, max: 500, value: source?.title },
      { name: "type", label: L("نوع", "Type"), options: SOURCE_TYPES(), value: source?.type },
      { name: "authors", label: L("نویسندگان (هر خط یک نفر)", "Authors, one per line"), rows: 2, value: source?.authors.join("\n") },
      { name: "publisher", label: L("ناشر", "Publisher"), max: 300, value: source?.publisher || "" },
      { name: "publication_date", label: L("تاریخ انتشار", "Publication date"), type: "date", value: source?.publication_date || "" },
      { name: "isbn", label: L("شابک (ISBN)", "ISBN"), max: 30, value: source?.isbn || "" },
      { name: "doi", label: "DOI", max: 300, value: source?.doi || "" },
      { name: "url", label: L("نشانی اینترنتی", "Web address"), type: "url", max: 2000, value: source?.url || "" },
      { name: "language", label: L("زبان", "Language"), options: [["", "—"], ...LANGUAGES()], value: source?.language || "" },
      { name: "abstract", label: L("چکیده", "Abstract"), rows: 3, max: 10000, value: source?.abstract || "" },
      { name: "reliability", label: L("اعتبار منبع", "Reliability"), options: RELIABILITY(), value: source?.reliability },
      { name: "rationale", label: L("دلیل این امتیاز", "Reason for the rating"), rows: 2, max: 2000, value: source?.rationale || "" }],
    onSubmit: async form => {
      const body = Object.fromEntries(Object.entries(form).map(([key, value]) => [key, value === "" ? null : value]));
      body.authors = form.authors.split("\n").map(x => x.trim()).filter(Boolean);
      body.relevance = source?.relevance || "supporting";
      body.notes = source?.notes || null;
      await send(source ? "PATCH" : "POST", P() + "/research/sources" + (source ? "/" + source.id : ""), body);
    },
  }).then(done => done && again());
  const claimForm = claim => ask({
    title: claim ? L("ویرایش ادعا", "Edit claim") : L("ادعای جدید", "New claim"),
    fields: [{ name: "statement", label: L("ادعا را در یک جمله بنویسید", "State the claim in one sentence"), rows: 3, required: true, value: claim?.statement }, { name: "context", label: L("توضیح", "Context"), rows: 2, value: claim?.context || "" }],
    onSubmit: form => send(claim ? "PATCH" : "POST", P() + "/research/claims" + (claim ? "/" + claim.id : ""), form),
  }).then(done => done && again());
  actions(root, {
    tab: data => { researchTab = data.tab; return again(); },
    export: () => download(P() + "/research/export", "research.md"),
    addSource: () => sourceForm(), editSource: data => sourceForm(sourceById[data.id]),
    doi: () => ask({ title: L("افزودن منبع با DOI", "Add a source by DOI"), intro: `<p class="muted">${L("مشخصات عمومی از Crossref دریافت می‌شود.", "Public metadata is fetched from Crossref.")}</p>`, fields: [{ name: "doi", label: "DOI", required: true, max: 300 }], onSubmit: form => send("POST", P() + "/research/doi", form) }).then(done => done && again()),
    addClaim: () => claimForm(), editClaim: data => claimForm(claimById[data.id]),
    dropSource: async data => { if (await sure(L("این منبع از پروژه حذف شود؟", "Remove this source?"))) { await send("DELETE", P() + "/research/sources/" + data.id); await again(); } },
    dropClaim: async data => { if (await sure(L("این ادعا حذف شود؟", "Delete this claim?"))) { await send("DELETE", P() + "/research/claims/" + data.id); await again(); } },
    dropEvidence: async data => { if (await sure(L("این شاهد حذف شود؟", "Remove this evidence?"))) { await send("DELETE", `${P()}/research/claims/${data.claim}/evidence/${data.id}`); await again(); } },
    evidence: data => ask({
      title: L("افزودن شاهد", "Add evidence"), intro: `<p class="quote">${esc(claimById[data.claim].statement)}</p>`,
      fields: [
        { name: "source_id", label: L("منبع", "Source"), options: Object.values(sourceById).map(s => [s.id, s.title]) },
        { name: "relationship", label: L("رابطه", "Relationship"), options: [["supports", L("تأیید می‌کند", "Supports")], ["contradicts", L("رد می‌کند", "Contradicts")], ["contextualizes", L("زمینه می‌دهد", "Gives context")]] },
        { name: "location", label: L("صفحه یا محل (مثلاً ص. ۱۲)", "Page or location, e.g. p. 12"), max: 300, required: true },
        { name: "excerpt", label: L("نقل‌قول کوتاه", "Short quotation"), rows: 3, max: 500 },
        { name: "notes", label: L("یادداشت", "Notes"), rows: 2, max: 2000 }],
      onSubmit: form => send("POST", `${P()}/research/claims/${data.claim}/evidence`, form),
    }).then(done => done && again()),
  });
}

/* Planning ---------------------------------------------------------------- */

async function renderPlanning() {
  if (!selectedProject) needProject();
  const [{ plans }, research, scripts] = await Promise.all([api(P() + "/plans"), api(P() + "/research"), api(P() + "/scripts")]);
  const usedPlans = new Set(scripts.map(s => s.plan_id));
  const root = mount(card(L("طرح‌های آموزشی", "Educational plans"), plans.length ? "" : nothing(L("هنوز طرحی ندارید.", "No plan yet.")), btn("create", L("طرح جدید", "New plan"), "primary")) +
    plans.map(plan => {
      const edit = plan.status !== "approved";
      return card(`${esc(plan.title)} <span class="muted">v${plan.version}</span> ${pill(plan.status)}`, `
      <dl class="facts"><dt>${L("مخاطب", "Audience")}</dt><dd>${esc(plan.audience_profile)}</dd><dt>${L("پیش‌نیاز", "Prior knowledge")}</dt><dd>${esc(plan.prior_knowledge)}</dd><dt>${L("داخل محدوده", "In scope")}</dt><dd>${esc(plan.scope_in)}</dd><dt>${L("خارج از محدوده", "Out of scope")}</dt><dd>${esc(plan.scope_out)}</dd><dt>${L("مدت", "Duration")}</dt><dd>${num(plan.duration_minutes)}${plan.target_duration_minutes ? " / " + num(plan.target_duration_minutes) : ""} ${L("دقیقه", "minutes")}</dd></dl>
      <h3>${L("هدف‌های یادگیری", "Learning objectives")}</h3><ul>${plan.objectives.map(o => `<li>${esc(o.statement)} ${edit ? btn("dropObjective", "✕", "link", `data-plan="${plan.id}" data-id="${o.id}" aria-label="${L("حذف", "Delete")}"`) : ""}</li>`).join("")}</ul>
      <h3>${L("فصل‌ها", "Chapters")}</h3><div class="grid two">${plan.chapters.map(chapter => `<article class="item"><div class="row"><b>${esc(chapter.title)}</b><span class="pill">${num(chapter.estimated_minutes)} ${L("دقیقه", "min")}</span></div><p>${esc(chapter.summary)}</p>
        ${chapter.claims.map(c => `<div class="quote">${esc(c.statement)} ${edit ? btn("unlink", "✕", "link", `data-plan="${plan.id}" data-chapter="${chapter.id}" data-id="${c.id}" aria-label="${L("جدا کردن", "Unlink")}"`) : ""}</div>`).join("")}
        ${edit ? `<div class="row">${btn("link", L("وصل‌کردن ادعا", "Link claim"), "", `data-plan="${plan.id}" data-chapter="${chapter.id}" ${research.claims.length ? "" : "disabled"}`)}${btn("chapter", L("ویرایش", "Edit"), "", `data-plan="${plan.id}" data-id="${chapter.id}"`)}${btn("dropChapter", L("حذف", "Delete"), "danger", `data-plan="${plan.id}" data-id="${chapter.id}"`)}</div>` : ""}</article>`).join("")}</div>
      ${plan.findings.length ? `<div class="note warn">${plan.findings.map(f => esc(f.message || f)).join("<br>")}</div>` : ""}
      <div class="toolbar">${edit ? btn("objective", L("هدف جدید", "Add objective"), "", `data-plan="${plan.id}"`) + btn("chapter", L("فصل جدید", "Add chapter"), "", `data-plan="${plan.id}"`) : ""}
      ${plan.status === "draft" ? btn("status", L("ارسال برای بررسی", "Submit for review"), "primary", `data-plan="${plan.id}" data-status="in_review"`) : ""}
      ${plan.status === "in_review" ? btn("status", L("تأیید طرح", "Approve plan"), "primary", `data-plan="${plan.id}" data-status="approved"`) + btn("status", L("بازگشت به پیش‌نویس", "Back to draft"), "", `data-plan="${plan.id}" data-status="draft"`) : ""}
      ${plan.status === "approved" ? (usedPlans.has(plan.id) ? btn("scripts", L("مشاهدهٔ متن", "Open script"), "primary") : btn("script", L("ساخت متن از این طرح", "Create script"), "primary", `data-plan="${plan.id}"`)) + btn("version", L("نسخهٔ جدید برای ویرایش", "New version to edit"), "", `data-plan="${plan.id}"`) : ""}</div>`);
    }).join(""));
  const again = () => renderPlanning(), find = id => plans.find(p => p.id === id);
  actions(root, {
    create: async () => await ask({
      title: L("طرح جدید", "New plan"),
      fields: [
        { name: "title", label: L("عنوان", "Title"), required: true, max: 300 },
        { name: "language", label: L("زبان", "Language"), options: LANGUAGES(), value: lang },
        { name: "audience_profile", label: L("مخاطب کیست؟", "Who is the audience?"), rows: 2, required: true, max: 2000 },
        { name: "prior_knowledge", label: L("مخاطب از قبل چه می‌داند؟", "What do they already know?"), rows: 2, required: true, max: 2000 },
        { name: "scope_in", label: L("چه چیزهایی گفته می‌شود؟", "What is covered?"), rows: 2, required: true },
        { name: "scope_out", label: L("چه چیزهایی گفته نمی‌شود؟", "What is left out?"), rows: 2, required: true },
        { name: "target_duration_minutes", label: L("مدت هدف (دقیقه)", "Target length (minutes)"), type: "number", min: 1, max: 600 }],
      onSubmit: form => send("POST", P() + "/plans", form),
    }) && again(),
    objective: async data => await ask({ title: L("هدف یادگیری", "Learning objective"), fields: [{ name: "statement", label: L("بیننده در پایان چه می‌تواند بکند؟", "What can the viewer do afterwards?"), rows: 2, required: true, max: 1000 }], onSubmit: form => send("POST", `/api/plans/${data.plan}/objectives`, form) }) && again(),
    chapter: async data => {
      const chapter = data.id && find(data.plan).chapters.find(c => c.id === data.id);
      await ask({
        title: chapter ? L("ویرایش فصل", "Edit chapter") : L("فصل جدید", "New chapter"),
        fields: [{ name: "title", label: L("عنوان", "Title"), required: true, max: 300, value: chapter?.title }, { name: "summary", label: L("خلاصه", "Summary"), rows: 3, required: true, value: chapter?.summary }, { name: "minutes", label: L("مدت (دقیقه)", "Minutes"), type: "number", min: 1, max: 600, required: true, value: chapter?.estimated_minutes || 2 }],
        onSubmit: form => send(chapter ? "PATCH" : "POST", `/api/plans/${data.plan}/chapters${chapter ? "/" + chapter.id : ""}`, form),
      }) && again();
    },
    link: async data => await ask({ title: L("وصل‌کردن ادعا به فصل", "Link a claim"), fields: [{ name: "claim_id", label: L("ادعا", "Claim"), options: research.claims.map(c => [c.id, c.statement]) }], onSubmit: form => send("POST", `/api/plans/${data.plan}/chapters/${data.chapter}/claims`, form) }) && again(),
    unlink: async data => { await send("DELETE", `/api/plans/${data.plan}/chapters/${data.chapter}/claims/${data.id}`); await again(); },
    dropObjective: async data => { await send("DELETE", `/api/plans/${data.plan}/objectives/${data.id}`); await again(); },
    dropChapter: async data => { if (await sure(L("این فصل حذف شود؟", "Delete this chapter?"))) { await send("DELETE", `/api/plans/${data.plan}/chapters/${data.id}`); await again(); } },
    status: async data => { await send("PATCH", `/api/plans/${data.plan}/status`, { status: data.status }); await again(); },
    version: async data => { await send("POST", `/api/plans/${data.plan}/versions`); await again(); },
    scripts: () => go("scripts"),
    script: async data => { await send("POST", P() + "/scripts", { plan_id: data.plan }); await go("scripts"); },
  });
}

/* Scripts ------------------------------------------------------------------ */

let openScript = null;
async function renderScripts() {
  if (!selectedProject) needProject();
  const [scripts, { plans }] = await Promise.all([api(P() + "/scripts"), api(P() + "/plans")]);
  if (!scripts.length) {
    const root = mount(card(L("متن و اسکریپت", "Scripts"), nothing(L("متن از روی یک طرح تأییدشده ساخته می‌شود.", "A script starts from an approved plan."), btn("plan", L("رفتن به طرح آموزشی", "Open planning"), "primary"))));
    actions(root, { plan: () => go("planning") });
    return;
  }
  const script = scripts.find(s => s.id === openScript) || scripts[0];
  openScript = script.id;
  const name = item => plans.find(p => p.id === item.plan_id);
  const [doc, review, refs, research] = await Promise.all([api("/api/documents/" + script.document_id), api(`${P()}/scripts/${script.id}/ai-review`), api(`/api/documents/${script.document_id}/references`), api(P() + "/research")]);
  const language = doc.document.language, dir = language === "fa" ? "rtl" : "ltr", editable = script.status !== "approved";
  const claimText = Object.fromEntries(research.claims.map(c => [c.id, c]));
  const words = doc.sections.reduce((sum, s) => sum + s.body.split(/\s+/).filter(Boolean).length, 0);
  const comments = (await api(`${P()}/scripts/${script.id}/comments`).catch(() => null));
  const commentRows = Array.isArray(comments) ? comments : comments?.comments || [];
  const root = mount(card(`${esc(doc.document.title)} ${pill(script.status)}`, `
    ${scripts.length > 1 ? `<label>${L("انتخاب متن", "Choose script")} <select id="pick">${choice(scripts.map(s => [s.id, `${name(s)?.title || ""} v${name(s)?.version || 1}`]), script.id)}</select></label>` : ""}
    <p class="muted">${num(words)} ${L("کلمه، حدود", "words, about")} ${num(Math.max(1, Math.round(words / 130)))} ${L("دقیقه", "minutes")}</p>
    <div class="toolbar">
      ${editable ? btn("generate", L("پیش‌نویس کامل با هوش مصنوعی", "Draft everything with AI")) : ""}
      ${script.status === "draft" ? btn("status", L("ارسال برای بررسی", "Submit for review"), "primary", 'data-status="in_review"') : ""}
      ${script.status === "in_review" ? btn("status", L("تأیید متن", "Approve script"), "primary", 'data-status="approved"') + btn("status", L("بازگشت به پیش‌نویس", "Back to draft"), "", 'data-status="draft"') : ""}
      ${btn("revision", L("ثبت نسخهٔ ثابت", "Save fixed revision"))}
      ${script.status === "approved" ? btn("narrate", L("ساخت نریشن", "Create narration"), "primary") : ""}</div>
    ${!editable ? `<p class="note">${L("این متن تأیید شده است. اگر آن را برای ویرایش باز کنید، دوباره پیش‌نویس می‌شود؛ نریشن‌ها و نسخه‌های ثبت‌شده تغییر نمی‌کنند.", "This script is approved. Opening it for editing returns it to draft; existing narration and saved revisions do not change.")} ${btn("status", L("باز کردن برای ویرایش", "Open for editing"), "link", 'data-status="draft"')}</p>` : ""}`) +
    doc.sections.map(section => card(`${esc(section.title)} ${review.sections[section.id] ? pill(review.sections[section.id], "AI · " + L(...(STATUS[review.sections[section.id]] || ["", ""]).slice(0, 2))) : ""}`, `
      <textarea class="big" dir="${dir}" data-section="${section.id}" maxlength="200000" aria-label="${esc(section.title)}" ${editable ? "" : "readonly"}>${esc(section.body)}</textarea>
      <p class="muted" data-saved="${section.id}"></p>
      ${section.citations.map(c => `<div class="quote">${pill(claimText[c.claim_id]?.coverage || "unsupported")} ${esc(claimText[c.claim_id]?.statement || L("ادعای حذف‌شده", "Removed claim"))} <span class="muted">${/^plan-chapter:/.test(c.locator || "") ? L("از طرح", "From the plan") : esc(c.locator || "")}</span> ${editable ? btn("uncite", "✕", "link", `data-section="${section.id}" data-id="${c.id}" aria-label="${L("حذف استناد", "Remove citation")}"`) : ""}</div>`).join("")}
      ${editable ? `<div class="toolbar">${btn("cite", L("افزودن استناد", "Cite a claim"), "", `data-section="${section.id}" ${research.claims.length ? "" : "disabled"}`)}
        ${[["rewrite", L("بازنویسی", "Rewrite")], ["narration", L("مناسب گفتار", "Make speakable")], ["summarize", L("خلاصه", "Summarize")], ["fact_check", L("بررسی با شواهد", "Check evidence")]].map(([task, label]) => btn("ai", "🤖 " + label, "", `data-task="${task}" data-section="${section.id}"`)).join("")}</div>` : ""}
      ${review.sections[section.id] === "pending" ? `<div class="note warn">${L("این بخش را هوش مصنوعی نوشته است. پس از بررسی شواهد تصمیم بگیرید (متن باید در حال بررسی باشد).", "AI wrote this section. Check the evidence, then decide (the script must be in review).")}<div class="row">${btn("judge", L("پذیرش", "Accept"), "primary", `data-decision="accepted" data-section="${section.id}"`)}${btn("judge", L("رد", "Reject"), "danger", `data-decision="rejected" data-section="${section.id}"`)}</div></div>` : ""}`)).join("") +
    card(L("نسخه‌های ثابت", "Fixed revisions"), doc.revisions.map(r => `<div class="project"><span>#${num(r.number)} · ${when(r.created_at)} · ${esc(r.change_note || "")}</span><div class="row">${btn("read", L("مشاهده", "View"), "", `data-id="${r.id}"`)}${btn("quality", L("بررسی کیفیت", "Quality check"), "", `data-id="${r.id}"`)}</div></div>`).join("") || nothing(L("نسخه‌ای ثبت نشده است.", "No revisions yet."))) +
    card(L("فهرست منابع متن", "Script references"), (refs.sources.map(s => `<p>${esc([s.authors.join(L("، ", ", ")), s.title, s.publisher, s.doi].filter(Boolean).join(". "))}</p>`).join("") || nothing(L("هنوز ادعای دارای منبعی استناد نشده است.", "No sourced claim is cited yet."))) + refs.findings.filter(f => f.severity !== "info").map(f => `<p class="note warn">${esc(f.message)}</p>`).join("")) +
    card(L("گفت‌وگوی تیم", "Team comments"), commentRows.map(c => `<div class="project"><span>${esc(c.body)} <small class="muted">${when(c.created_at)}</small></span>${c.resolved_at ? pill("done", L("حل شد", "Resolved")) : btn("resolve", L("حل شد", "Resolve"), "", `data-id="${c.comment_id}"`)}</div>`).join("") + `<form data-form="comment" class="toolbar"><label>${L("نظر جدید", "New comment")}<input name="body" required maxlength="2000"></label><button class="primary">${L("ارسال", "Send")}</button></form>`));

  const again = () => renderScripts(), area = id => root.querySelector(`textarea[data-section="${id}"]`), timers = {};
  // Saves run one after another: a late autosave must never land after an approval.
  let queue = Promise.resolve();
  const save = id => { clearTimeout(timers[id]); delete timers[id]; const run = queue.then(() => store(id)); queue = run.catch(() => {}); return run; };
  const store = async id => {
    const note = root.querySelector(`[data-saved="${id}"]`);
    note.textContent = L("در حال ذخیره…", "Saving…");
    try { await send("PATCH", "/api/sections/" + id, { body: area(id).value }); note.textContent = L("ذخیره شد", "Saved"); } catch (error) { timers[id] ??= 0; note.textContent = L("ذخیره نشد: ", "Not saved: ") + explain(error); throw error; }
  };
  const flush = async () => { await Promise.all(Object.keys(timers).map(save)); await queue; };
  root.querySelectorAll("textarea[data-section]").forEach(node => {
    node.oninput = () => { const id = node.dataset.section; clearTimeout(timers[id]); timers[id] = setTimeout(() => save(id).catch(() => {}), 900); };
    node.onblur = () => timers[node.dataset.section] && save(node.dataset.section).catch(() => {});
  });
  if ($("#pick")) $("#pick").onchange = async event => { await flush(); openScript = event.target.value; again(); };
  actions(root, {
    status: async data => { await flush(); await send("PATCH", `${P()}/scripts/${script.id}`, { status: data.status }); await again(); },
    revision: async () => { await flush(); await ask({ title: L("ثبت نسخهٔ ثابت", "Save a fixed revision"), fields: [{ name: "change_note", label: L("چه چیزی تغییر کرده؟", "What changed?"), max: 1000 }], onSubmit: form => send("POST", `/api/documents/${script.document_id}/revisions`, { change_note: form.change_note || null }) }) && again(); },
    narrate: async () => {
      const revision = await send("POST", `/api/documents/${script.document_id}/revisions`, { change_note: L("نسخهٔ نریشن", "Narration revision") });
      openTrack = (await send("POST", P() + "/narration", { revision_id: revision.id })).id;
      await go("narration");
    },
    read: async data => {
      const item = await api("/api/revisions/" + data.id);
      await ask({ title: `${esc(item.title)} #${item.number}`, submit: L("بستن", "Close"), intro: (item.changes.length ? `<p class="note">${L("تغییر نسبت به نسخهٔ قبل: ", "Changed since the previous revision: ")}${item.changes.map(c => esc(`${c.section || c.kind} (${c.change})`)).join(L("، ", ", "))}</p>` : "") + `<div dir="${dir}">${item.sections.map(s => `<h3>${esc(s.title)}</h3><p style="white-space:pre-wrap">${esc(s.body)}</p>`).join("")}</div>` });
    },
    quality: async data => {
      const report = await api(`/api/revisions/${data.id}/quality`);
      await ask({ title: L("بررسی کیفیت", "Quality check"), submit: L("بستن", "Close"), intro: `<p>${num(report.word_count)} ${L("کلمه", "words")} · ${report.estimated_minutes} ${L("دقیقه", "minutes")}</p>` + (report.findings.map(f => `<p class="note ${f.severity === "info" ? "" : "warn"}">${esc(f.message)}</p>`).join("") || `<p class="note">${L("موردی پیدا نشد.", "No findings.")}</p>`) });
    },
    cite: async data => await ask({ title: L("افزودن استناد", "Cite a claim"), fields: [{ name: "claim_id", label: L("ادعا", "Claim"), options: research.claims.map(c => [c.id, c.statement]) }, { name: "locator", label: L("محل در منبع", "Location in source"), max: 300 }], onSubmit: async form => { await flush(); await send("POST", `/api/sections/${data.section}/citations`, form); } }) && again(),
    uncite: async data => { await flush(); await send("DELETE", `/api/sections/${data.section}/citations/${data.id}`); await again(); },
    ai: async data => {
      const box = area(data.section), start = box.selectionStart, end = box.selectionEnd, whole = start === end;
      const answer = await aiDraft(data.task, whole ? box.value : box.value.slice(start, end), language);
      if (!answer || data.task === "fact_check") return;
      box.value = whole ? answer.text : box.value.slice(0, start) + answer.text + box.value.slice(end);
      await save(data.section);
    },
    generate: async () => {
      await flush();
      if (!await sure(L("پیش‌نویس با هوش مصنوعی ساخته شود؟", "Create an AI draft?"), L("متن فعلی جایگزین می‌شود. پیش از ادامه می‌توانید نسخهٔ ثابت ثبت کنید. هر بخش باید جداگانه پذیرفته شود.", "Current text is replaced. Save a fixed revision first if you need it. Every section must then be accepted by a person."))) return;
      await send("POST", `${P()}/scripts/${script.id}/generate`, { overwrite: true });
      await again();
    },
    judge: async data => { await flush(); await send("POST", `${P()}/scripts/${script.id}/ai-review/${data.section}/approvals`, { decision: data.decision, note: L("بررسی انسانی", "Human review") }); await again(); },
    comment: async form => { await send("POST", `${P()}/scripts/${script.id}/comments`, form); await again(); },
    resolve: async data => { await send("POST", `/api/team/comments/${data.id}/resolve`); await again(); },
  });
}

/* Narration ---------------------------------------------------------------- */

let openTrack = null;
async function renderNarration() {
  if (!selectedProject) needProject();
  const [tracks, words] = await Promise.all([api(P() + "/narration"), api(P() + "/pronunciations")]);
  const dictionary = card(L("فرهنگ تلفظ", "Pronunciation dictionary"), `<p class="muted">${L("بنویسید هر واژه چطور خوانده شود. فقط واژه‌های بازبینی‌شده و برای نریشن‌هایی که بعداً ساخته می‌شوند اعمال می‌شود. زیرنویس تغییر نمی‌کند.", "Write how a word should be read. Reviewed words apply to narration tracks created afterwards. Subtitles stay unchanged.")}</p>
    ${words.entries.map(w => `<div class="project"><span><b>${esc(w.term)}</b> ← ${esc(w.pronunciation)} <span class="muted">${esc(w.language)}</span></span>${w.reviewed ? pill("approved") : btn("reviewWord", L("تأیید تلفظ", "Approve"), "", `data-id="${w.id}"`)}</div>`).join("")}`, btn("word", L("واژهٔ جدید", "Add word")));
  const wordActions = {
    word: async () => await ask({ title: L("واژهٔ جدید", "New word"), fields: [{ name: "language", label: L("زبان", "Language"), options: LANGUAGES(), value: lang }, { name: "term", label: L("واژه در متن", "Word in the script"), required: true, max: 100 }, { name: "pronunciation", label: L("شکل خواندن", "How to say it"), required: true, max: 200 }], onSubmit: form => send("POST", P() + "/pronunciations", form) }) && renderNarration(),
    reviewWord: async data => { await send("POST", `${P()}/pronunciations/${data.id}/approvals`, { note: "Reviewed" }); renderNarration(); },
    script: () => go("scripts"),
  };
  if (!tracks.length) {
    actions(mount(card(L("نریشن", "Narration"), nothing(L("نریشن از روی متن تأییدشده ساخته می‌شود.", "Narration starts from an approved script."), btn("script", L("رفتن به متن", "Open scripts"), "primary"))) + dictionary), wordActions);
    return;
  }
  const id = tracks.some(x => x.id === openTrack) ? openTrack : (openTrack = tracks[tracks.length - 1].id);
  const [track, own] = await Promise.all([api("/api/narration/" + id), api(`/api/narration/${id}/pronunciations`)]);
  let voices = [], problem = "";
  try { voices = (await api(`/api/narration/${id}/voices`)).voices; } catch (error) { problem = explain(error); }
  const audio = track.audio, locked = track.status === "approved", generated = track.segments.some(s => s.timing_source === "tts");
  const root = mount(card(`${esc(track.title)} ${pill(track.status)}`, `
    ${tracks.length > 1 ? `<label>${L("انتخاب نریشن", "Choose narration")} <select id="pick">${choice(tracks.map((x, i) => [x.id, `${i + 1}. ${x.title}`]), id)}</select></label>` : ""}
    ${audio ? `<audio controls preload="metadata" src="${audio.audio_url}" style="width:100%"></audio><p class="row"><span class="muted">${esc(audio.provider)} · ${esc(audio.voice)} · ${clock(audio.duration_ms)}</span>${pill(audio.rights_status)}${audio.rights_status !== "cleared" ? btn("clear", L("تأیید مجوز استفاده از این صدا", "Clear this audio for use")) : ""}</p>` : nothing(L("هنوز صدایی ساخته نشده است.", "No audio yet."))}
    ${track.readiness.map(r => `<p class="note ${r.severity === "blocker" ? "warn" : ""}">${esc(r.code === "tts_timing_review" ? L("به صدا گوش بدهید و زمان‌بندی را تأیید کنید.", "Listen to the audio and confirm the timing.") : r.message)}</p>`).join("")}
    <div class="toolbar">${generated && !locked ? btn("confirm", L("گوش دادم؛ زمان‌بندی درست است", "I listened; timing is right")) : ""}
    ${track.status === "draft" ? btn("status", L("ارسال برای بررسی", "Submit for review"), "primary", 'data-status="in_review"') : ""}
    ${track.status === "in_review" ? btn("status", L("تأیید نریشن", "Approve narration"), "primary", 'data-status="approved"') + btn("status", L("بازگشت به پیش‌نویس", "Back to draft"), "", 'data-status="draft"') : ""}
    ${btn("srt", "SRT", "", 'data-format="srt"')}${btn("srt", "VTT", "", 'data-format="vtt"')}${locked ? btn("board", L("ادامه: استوری‌بورد", "Next: storyboard"), "primary") : ""}</div>`) +
    (locked ? "" : card(L("ساخت صدا", "Generate speech"), `${problem ? `<p class="note bad">${esc(problem)}</p>` : ""}
      <form data-form="speak" class="toolbar" id="speech">
      <label>${L("گوینده", "Voice")}<select name="voice" ${voices.length ? "" : "disabled"}>${choice(voices.map(v => [v.id, `${v.name} · ${v.locale}${v.provider ? " · " + v.provider : ""}`]), audio?.voice)}</select></label>
      <label>${L("سرعت", "Speed")}<input name="speed" type="number" min="0.75" max="1.25" step="0.05" value="${audio?.speed || 1}"></label>
      <label>${L("لحن", "Tone")}<select name="tone">${choice([["neutral", L("خنثی", "Neutral")], ["warm", L("گرم", "Warm")], ["energetic", L("پرانرژی", "Energetic")]], audio?.tone)}</select></label>
      <label>${L("زیر و بمی", "Pitch")}<input name="pitch" type="number" min="-30" max="30" value="${audio?.pitch || 0}"></label>
      <label>${L("مکث بین بخش‌ها (میلی‌ثانیه)", "Pause between sections (ms)")}<input name="pause_ms" type="number" min="0" max="3000" step="100" value="${audio?.pause_ms ?? 300}"></label>
      <button class="primary" ${voices.length ? "" : "disabled"}>${L("ساخت صدای کامل", "Generate all")}</button></form><p class="muted">${L("زیر و بمی فقط در eSpeak اثر دارد.", "Pitch applies to eSpeak voices only.")}</p>`)) +
    card(L("بخش‌ها", "Sections"), `<div class="stack">${track.segments.map(s => `<article class="item"><b>${esc(s.title)}</b><p dir="auto">${esc(s.text)}</p>${s.audio_url ? `<audio controls preload="none" src="${s.audio_url}" style="width:100%"></audio>` : ""}
      ${locked ? `<span class="muted">${clock(s.start_ms)} – ${clock(s.end_ms)}</span>` : `<form data-form="timing" class="toolbar"><input type="hidden" name="id" value="${s.id}"><label>${L("شروع (میلی‌ثانیه)", "Start (ms)")}<input name="start_ms" type="number" min="0" value="${s.start_ms}"></label><label>${L("پایان (میلی‌ثانیه)", "End (ms)")}<input name="end_ms" type="number" min="1" value="${s.end_ms}"></label><button>${L("ذخیرهٔ زمان", "Save timing")}</button>${audio ? btn("redo", L("ساخت دوبارهٔ این بخش", "Regenerate this section"), "", `data-id="${s.id}"`) : ""}</form>`}</article>`).join("")}</div>`) +
    (own.entries.some(w => !w.reviewed) ? card(L("تلفظ‌های این نریشن", "Words in this track"), own.entries.filter(w => !w.reviewed).map(w => `<div class="project"><span>${esc(w.term)} ← ${esc(w.pronunciation)}</span>${btn("trackWord", L("تأیید", "Approve"), "", `data-id="${w.id}"`)}</div>`).join("")) : "") + dictionary);
  const again = () => renderNarration(), speech = () => values($("#speech"));
  if ($("#pick")) $("#pick").onchange = event => { openTrack = event.target.value; again(); };
  actions(root, {
    ...wordActions,
    speak: async form => { await send("POST", `/api/narration/${id}/synthesize`, form); await again(); },
    redo: async data => { await send("POST", `/api/narration/${id}/synthesize`, { ...speech(), segment_id: data.id }); await again(); },
    timing: async form => { await send("PATCH", `/api/narration/${id}/segments/${form.id}/timing`, { start_ms: form.start_ms, end_ms: form.end_ms }); await again(); },
    confirm: async () => { for (const s of track.segments) await send("PATCH", `/api/narration/${id}/segments/${s.id}/timing`, { start_ms: s.start_ms, end_ms: s.end_ms, note: "Confirmed by listening" }); await again(); },
    status: async data => { await send("PATCH", `/api/narration/${id}/status`, { status: data.status }); await again(); },
    clear: async () => { await send("PATCH", `/api/assets/${audio.asset_id}/rights`, { status: "cleared", note: "Voice terms checked by the user" }); await again(); },
    trackWord: async data => { await send("POST", `/api/narration/${id}/pronunciations/${data.id}/approvals`, { note: "Reviewed" }); await again(); },
    srt: async data => {
      const out = await api(`/api/narration/${id}/subtitles?format=${data.format}`), link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob([out.content], { type: "text/plain" }));
      link.download = "subtitles." + data.format; link.click();
    },
    board: () => go("storyboard"),
  });
}

/* Media library ------------------------------------------------------------ */

const mediaFilter = { text: "", type: "", rights: "", folder: "" };
const TYPE_ICONS = { image: "🖼", diagram: "📐", video: "🎞", audio: "🎵" };
const thumb = asset => !asset.has_file ? `<div class="thumb none" aria-hidden="true">${TYPE_ICONS[asset.type] || "📄"}</div>`
  : /^image\//.test(asset.mime_type || "") ? `<img class="thumb" loading="lazy" src="${mediaUrl(asset.id)}" alt="${esc(asset.title)}">`
  : asset.type === "diagram" ? `<img class="thumb" loading="lazy" src="/api/assets/${asset.id}/content" alt="${esc(asset.title)}">`
  : asset.type === "video" ? `<video class="thumb" preload="metadata" muted src="${mediaUrl(asset.id)}#t=1"></video>` : `<div class="thumb none" aria-hidden="true">${TYPE_ICONS[asset.type] || "📄"}</div>`;

async function renderMedia() {
  if (!selectedProject) needProject();
  const data = await api(P() + "/media"), byId = Object.fromEntries(data.assets.map(a => [a.id, a]));
  const root = mount(card(L("بارگذاری فایل", "Upload files"), `<div class="drop" id="drop" role="button" tabindex="0"><b>${L("فایل‌ها را اینجا رها کنید یا کلیک کنید", "Drop files here or click to choose")}</b><br><span class="muted">JPG, PNG, WebP, GIF, MP4, MOV, WebM, MP3, WAV, M4A, OGG · ${L("حداکثر", "up to")} ${bytes(data.max_file_bytes)}</span></div><input type="file" id="files" multiple hidden accept="image/*,video/*,audio/*">
    <div class="toolbar"><label>${L("پوشه", "Folder")}<input id="to-folder" list="folders" maxlength="120" value="${esc(mediaFilter.folder)}"></label><label class="check"><input type="checkbox" id="own-work"> ${L("این فایل‌ها ساختهٔ خودم است و حق استفاده دارم", "I made these files and may use them")}</label></div><datalist id="folders">${data.folders.map(f => `<option value="${esc(f)}">`).join("")}</datalist><div id="uploads" class="stack"></div>
    <p class="muted">${L("فضای مصرف‌شده: ", "Storage used: ")}${bytes(data.storage.used_bytes)} / ${bytes(data.storage.limit_bytes)}</p>`,
    btn("card", L("ساخت اسلاید یا نمودار", "Make a card or diagram")) + btn("image", L("ساخت تصویر با هوش مصنوعی", "Generate image with AI"))) +
    card(L("کتابخانه", "Library"), `<form id="filters" class="toolbar"><label>${L("جست‌وجو", "Search")}<input name="text" type="search" value="${esc(mediaFilter.text)}"></label>
    <label>${L("نوع", "Type")}<select name="type">${choice([["", L("همه", "All")], ["image", L("تصویر", "Image")], ["diagram", L("نمودار", "Diagram")], ["video", L("ویدیو", "Video")], ["audio", L("صدا", "Audio")]], mediaFilter.type)}</select></label>
    <label>${L("مجوز", "Rights")}<select name="rights">${choice([["", L("همه", "All")], ...["pending", "cleared", "restricted"].map(k => [k, L(STATUS[k][0], STATUS[k][1])]), ["expired", L("منقضی", "Expired")]], mediaFilter.rights)}</select></label>
    <label>${L("پوشه", "Folder")}<select name="folder">${choice([["", L("همه", "All")], ...data.folders.map(f => [f, f])], mediaFilter.folder)}</select></label></form><div class="grid" id="library"></div>`) +
    `<details class="panel"><summary>${L("ابزارهای پیشرفتهٔ گرافیک فنی و ComfyUI", "Advanced technical graphics and ComfyUI tools")}</summary><div id="legacy-media"></div></details>`);
  const draw = () => {
    const items = data.assets.filter(a => (!mediaFilter.type || a.type === mediaFilter.type) && (!mediaFilter.folder || a.folder === mediaFilter.folder)
      && (!mediaFilter.rights || (mediaFilter.rights === "expired" ? a.rights_expired : a.rights_status === mediaFilter.rights))
      && [a.title, a.creator, a.license_name, a.folder, ...a.tags].join(" ").toLowerCase().includes(mediaFilter.text.toLowerCase()));
    $("#library").innerHTML = items.map(a => `<article class="item">${thumb(a)}<b>${esc(a.title)}</b><div class="row">${pill(a.rights_status)}${a.rights_expired ? pill("failed", L("مجوز منقضی", "Rights expired")) : ""}</div>
      <span class="muted">${[a.duration_ms && clock(a.duration_ms), a.width && dims(a.width, a.height), a.size_bytes && bytes(a.size_bytes), esc(a.folder), ...a.tags.map(x => esc("#" + x))].filter(Boolean).join(" · ")}</span>
      <div class="row">${a.has_file && a.type !== "diagram" ? btn("view", L("مشاهده", "Preview"), "", `data-id="${a.id}"`) : ""}${btn("edit", L("مشخصات و مجوز", "Details and rights"), "", `data-id="${a.id}"`)}${btn("drop", L("حذف", "Delete"), "danger", `data-id="${a.id}" ${a.used_in_scenes ? "disabled" : ""}`)}</div></article>`).join("") || nothing(L("فایلی پیدا نشد.", "No files found."));
  };
  draw();
  $("#filters").oninput = event => { Object.assign(mediaFilter, values(event.currentTarget)); draw(); };
  $("#filters").onsubmit = event => event.preventDefault();
  const accept = async files => {
    const folder = $("#to-folder").value.trim(), own = $("#own-work").checked;
    let good = 0;
    for (const file of files) {
      const line = document.createElement("div");
      line.className = "row";
      line.innerHTML = `<span>${esc(file.name)}</span><div class="meter"><i style="width:0"></i></div><span class="muted"></span>`;
      $("#uploads").append(line);
      try {
        if (file.size > data.max_file_bytes) throw Error("File exceeds the configured size limit");
        await upload(`${P()}/media?filename=${enc(file.name)}&title=${enc(file.name.replace(/\.[^.]+$/, ""))}&folder=${enc(folder)}&own_work=${own}`, file, percent => { line.querySelector("i").style.width = percent + "%"; });
        line.lastElementChild.textContent = "✓"; good++;
      } catch (error) { line.lastElementChild.textContent = "✕ " + explain(error); line.lastElementChild.className = "pill bad"; }
    }
    if (good === files.length && good) renderMedia();
  };
  const drop = $("#drop"), picker = $("#files");
  drop.onclick = () => picker.click();
  drop.onkeydown = event => { if (["Enter", " "].includes(event.key)) { event.preventDefault(); picker.click(); } };
  picker.onchange = () => accept([...picker.files]);
  drop.ondragover = event => { event.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = event => { event.preventDefault(); drop.classList.remove("over"); accept([...event.dataTransfer.files]); };
  root.querySelector("details").ontoggle = event => { if (event.target.open && !$("#legacy-media").childElementCount) renderAdvancedMedia($("#legacy-media")).catch(fail); };
  actions(root, {
    view: async item => {
      const a = byId[item.id], url = mediaUrl(a.id);
      await ask({ title: esc(a.title), submit: L("بستن", "Close"), intro: a.type === "video" ? `<video controls class="studio-video" src="${url}"></video>` : a.type === "audio" ? `<audio controls style="width:100%" src="${url}"></audio>` : `<img style="max-width:100%" src="${url}" alt="${esc(a.title)}">` });
    },
    edit: async item => {
      const a = byId[item.id];
      await ask({
        title: L("مشخصات و مجوز", "Details and rights"),
        intro: `<p class="muted">${L("فقط رسانهٔ «مجوز تأییدشده» وارد ویدیو می‌شود. اگر مطمئن نیستید، تأیید نکنید.", "Only cleared media can enter a video. If you are unsure, do not clear it.")}</p>`,
        fields: [
          { name: "title", label: L("عنوان", "Title"), required: true, max: 300, value: a.title }, { name: "folder", label: L("پوشه", "Folder"), max: 120, value: a.folder },
          { name: "tags", label: L("برچسب‌ها (با ویرگول)", "Tags, separated by commas"), value: a.tags.join(", ") }, { name: "creator", label: L("سازنده", "Creator"), max: 300, value: a.creator || "" },
          { name: "rights_holder", label: L("صاحب حق", "Rights holder"), max: 300, value: a.rights_holder || "" }, { name: "license_name", label: L("نام مجوز", "License"), max: 300, value: a.license_name || "" },
          { name: "license_url", label: L("نشانی مجوز", "License link"), type: "url", value: a.license_url || "" }, { name: "attribution_text", label: L("متن نام‌بردن از سازنده", "Attribution text"), rows: 2, max: 2000, value: a.attribution_text || "" },
          { name: "rights_expires_on", label: L("تاریخ پایان مجوز", "Rights expire on"), type: "date", value: a.rights_expires_on || "" },
          { name: "rights_status", label: L("وضعیت مجوز", "Rights status"), options: ["pending", "cleared", "restricted"].map(k => [k, L(STATUS[k][0], STATUS[k][1])]), value: a.rights_status }],
        onSubmit: form => send("PATCH", `${P()}/media/${a.id}`, { ...Object.fromEntries(Object.entries(form).map(([k, v]) => [k, v === "" && k !== "folder" ? null : v])), tags: form.tags.split(/[,،]/).map(x => x.trim()).filter(Boolean) }),
      }) && renderMedia();
    },
    drop: async item => { if (await sure(L("این فایل برای همیشه حذف شود؟", "Delete this file permanently?"), esc(byId[item.id].title))) { await send("DELETE", `${P()}/media/${item.id}`); renderMedia(); } },
    card: async () => await ask({
      title: L("ساخت اسلاید یا نمودار", "Make a card or diagram"),
      fields: [
        { name: "kind", label: L("نوع", "Type"), options: [["title", L("کارت عنوان", "Title card")], ["bullets", L("فهرست نکته‌ها", "Bullet list")], ["steps", L("نمودار مرحله‌ای", "Step diagram")]] }, { name: "title", label: L("عنوان", "Title"), required: true, max: 160 },
        { name: "lines", label: L("خط‌ها (هر خط یک مورد، حداکثر ۸)", "Lines, one per row, up to 8"), rows: 5 }, { name: "language", label: L("زبان", "Language"), options: LANGUAGES(), value: lang },
        { name: "theme", label: L("رنگ", "Colors"), options: [["blue", L("آبی", "Blue")], ["dark", L("تیره", "Dark")], ["light", L("روشن", "Light")], ["green", L("سبز", "Green")]] }, { name: "shape", label: L("شکل", "Shape"), options: [["landscape", "16:9"], ["portrait", "9:16"], ["square", "1:1"]] }],
      onSubmit: form => send("POST", P() + "/media-cards", { ...form, lines: form.lines.split("\n").map(x => x.trim()).filter(Boolean).slice(0, 8) }),
    }) && renderMedia(),
    image: async () => await ask({
      title: L("ساخت تصویر با هوش مصنوعی", "Generate an image with AI"),
      intro: `<p class="note warn">${L("از ارائه‌دهندهٔ انتخاب‌شده در صفحهٔ هوش مصنوعی استفاده می‌شود و ممکن است هزینه داشته باشد. تصویر تا بررسی شما «در انتظار» می‌ماند.", "Uses the provider chosen on the AI page and may cost money. The image stays pending until you review it.")}</p>`,
      fields: [{ name: "model", label: L("نام مدل تصویر", "Image model name"), required: true, max: 128 }, { name: "prompt", label: L("توضیح تصویر", "Image description"), rows: 4, required: true }, { name: "size", label: L("اندازه", "Size"), options: [["1024x1024", "1:1"], ["1536x1024", "3:2"], ["1024x1536", "2:3"]] }],
      onSubmit: form => send("POST", P() + "/media-ai", form),
    }) && renderMedia(),
  });
}
