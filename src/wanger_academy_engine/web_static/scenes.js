/* Storyboard builder and the finished-video page. */
"use strict";
let openBoard = null;

async function renderStoryboard() {
  if (!selectedProject) needProject();
  const [boards, scripts, media] = await Promise.all([api(P() + "/storyboards"), api(P() + "/scripts"), api(P() + "/media")]);
  const approved = scripts.filter(s => s.status === "approved");
  const create = async () => {
    const made = await ask({
      title: L("استوری‌بورد جدید", "New storyboard"),
      fields: [{ name: "script_id", label: L("متن تأییدشده", "Approved script"), options: approved.map((s, i) => [s.id, `${i + 1} · ${s.id.slice(0, 8)}`]) }, { name: "title", label: L("عنوان", "Title"), required: true, max: 300 }],
      onSubmit: form => send("POST", P() + "/storyboards", form),
    });
    if (made) { openBoard = made.id; renderStoryboard(); }
  };
  if (!boards.length) {
    actions(mount(card(L("استوری‌بورد", "Storyboard"), approved.length
      ? nothing(L("صحنه‌ها از روی متن تأییدشده ساخته می‌شوند.", "Scenes are built from the approved script."), btn("create", L("ساخت استوری‌بورد", "Create storyboard"), "primary"))
      : nothing(L("ابتدا متن را تأیید کنید.", "Approve a script first."), btn("script", L("رفتن به متن", "Open scripts"), "primary")))), { create, script: () => go("scripts") });
    return;
  }
  const id = boards.some(b => b.id === openBoard) ? openBoard : (openBoard = boards[boards.length - 1].id);
  const [board, attached] = await Promise.all([api("/api/storyboards/" + id), api(`/api/storyboards/${id}/media`)]);
  const assetById = Object.fromEntries(media.assets.map(a => [a.id, a]));
  const sections = board.sections.map(s => [s.id, s.title]);
  const missing = board.scenes.filter(s => !attached[s.id]).length;
  const root = mount(card(`${esc(board.title)}`, `
    ${boards.length > 1 ? `<label>${L("انتخاب استوری‌بورد", "Choose storyboard")} <select id="pick">${choice(boards.map(b => [b.id, b.title]), id)}</select></label>` : ""}
    <p>${num(board.scenes.length)} ${L("صحنه", "scenes")} ${missing ? pill("unsupported", num(missing) + " " + L("صحنه بدون تصویر", "without a visual")) : board.scenes.length ? pill("done", L("همهٔ صحنه‌ها تصویر دارند", "Every scene has a visual")) : ""}</p>
    <div class="toolbar">${!board.scenes.length ? btn("generate", L("ساخت خودکار صحنه‌ها از متن", "Build scenes from the script"), "primary") : ""}
    ${missing ? btn("cards", L("ساخت کارت عنوان برای صحنه‌های خالی", "Fill empty scenes with title cards")) : ""}${btn("scene", L("صحنهٔ جدید", "Add scene"))}${board.scenes.length && !missing ? btn("editor", L("ادامه: تدوین", "Next: edit video"), "primary") : ""}</div>
    <p class="muted">${L("مدت هر صحنه با زمان‌بندی نریشن همان بخش هماهنگ می‌شود و در تدوین قابل تغییر است.", "Scene length follows the narration timing of its section. You can change it in the editor.")}</p>`, btn("create", L("استوری‌بورد جدید", "New storyboard"), "", approved.length ? "" : "disabled")) +
    `<div class="stack" id="scenes">${board.scenes.map((scene, index) => {
      const asset = attached[scene.id] && (assetById[attached[scene.id].id] || attached[scene.id]);
      return `<article class="item scene" data-scene="${scene.id}"><div class="handle" draggable="true" title="${L("برای جابه‌جایی بکشید", "Drag to reorder")}">⠿ ${num(index + 1)}</div>
      <div>${asset ? thumb(asset) : '<div class="thumb none" aria-hidden="true">＋</div>'}${asset ? pill(asset.rights_status) : ""}<div class="row">${btn("visual", asset ? L("تغییر تصویر", "Change") : L("انتخاب تصویر", "Choose visual"), "", `data-id="${scene.id}"`)}</div></div>
      <div><h3>${esc(scene.title)}</h3><span class="pill">${esc(Object.fromEntries(sections)[scene.section_id] || "")}</span><p>${esc(scene.visual_brief)}</p>${scene.narration_cue ? `<p class="quote" dir="auto">${esc(scene.narration_cue)}</p>` : ""}</div>
      <div class="row">${btn("up", "↑", "", `data-id="${scene.id}" ${index ? "" : "disabled"} aria-label="${L("بالاتر", "Move up")}"`)}${btn("down", "↓", "", `data-id="${scene.id}" ${index < board.scenes.length - 1 ? "" : "disabled"} aria-label="${L("پایین‌تر", "Move down")}"`)}${btn("scene", L("ویرایش", "Edit"), "", `data-id="${scene.id}"`)}${btn("drop", L("حذف", "Delete"), "danger", `data-id="${scene.id}"`)}</div></article>`;
    }).join("")}</div>`);
  const again = () => renderStoryboard();
  const order = async ids => { await send("POST", `/api/storyboards/${id}/order`, { scene_ids: ids }); await again(); };
  const move = (key, step) => { const ids = board.scenes.map(s => s.id), at = ids.indexOf(key); ids.splice(at + step, 0, ids.splice(at, 1)[0]); return order(ids); };
  if ($("#pick")) $("#pick").onchange = event => { openBoard = event.target.value; again(); };
  let dragged = null;
  root.querySelectorAll(".scene").forEach(node => {
    node.querySelector(".handle").ondragstart = event => { dragged = node; event.dataTransfer.setData("text/plain", node.dataset.scene); event.dataTransfer.setDragImage(node, 20, 20); node.classList.add("dragging"); };
    node.querySelector(".handle").ondragend = () => node.classList.remove("dragging");
    node.ondragover = event => { if (dragged) { event.preventDefault(); node.classList.add("over"); } };
    node.ondragleave = () => node.classList.remove("over");
    node.ondrop = event => {
      event.preventDefault();
      node.classList.remove("over");
      if (!dragged || dragged === node) return;
      const ids = board.scenes.map(s => s.id), from = ids.indexOf(dragged.dataset.scene), to = ids.indexOf(node.dataset.scene);
      ids.splice(to, 0, ids.splice(from, 1)[0]);
      order(ids).catch(fail);
    };
  });
  actions(root, {
    create, editor: () => go("editor"),
    generate: async () => { await send("POST", `/api/storyboards/${id}/generate`); await again(); },
    cards: async () => { await send("POST", `/api/storyboards/${id}/cards`); await again(); },
    up: data => move(data.id, -1), down: data => move(data.id, 1),
    drop: async data => { if (await sure(L("این صحنه حذف شود؟", "Delete this scene?"))) { await send("DELETE", `/api/storyboards/${id}/scenes/${data.id}`); await again(); } },
    scene: async data => {
      const scene = board.scenes.find(s => s.id === data.id);
      await ask({
        title: scene ? L("ویرایش صحنه", "Edit scene") : L("صحنهٔ جدید", "New scene"),
        fields: [
          ...(scene ? [] : [{ name: "section_id", label: L("بخش متن", "Script section"), options: sections }]),
          { name: "title", label: L("عنوان", "Title"), required: true, max: 300, value: scene?.title }, { name: "visual_brief", label: L("در تصویر چه دیده شود؟", "What should be seen?"), rows: 3, required: true, value: scene?.visual_brief },
          { name: "shot_type", label: L("نوع نما", "Shot"), options: [["wide", L("باز", "Wide")], ["medium", L("متوسط", "Medium")], ["close_up", L("نزدیک", "Close-up")], ["diagram", L("نمودار", "Diagram")], ...(scene && !["wide", "medium", "close_up", "diagram"].includes(scene.shot_type) ? [[scene.shot_type, scene.shot_type]] : [])], value: scene?.shot_type || "medium" },
          { name: "animation_brief", label: L("حرکت", "Movement"), rows: 2, value: scene?.animation_brief || "" }, { name: "narration_cue", label: L("جملهٔ نریشن", "Narration line"), rows: 2, max: 2000, value: scene?.narration_cue || "" }],
        onSubmit: form => {
          const body = { ...form, animation_brief: form.animation_brief || null, narration_cue: form.narration_cue || null };
          return scene ? send("PATCH", `/api/storyboards/${id}/scenes/${scene.id}`, body)
            : send("POST", `/api/storyboards/${id}/scenes`, { ...body, scene_key: "scene-" + crypto.getRandomValues(new Uint32Array(1))[0].toString(36), position: board.scenes.length });
        },
      }) && again();
    },
    visual: async data => {
      const usable = media.assets.filter(a => a.type !== "audio" && a.has_file);
      const picked = await ask({
        title: L("انتخاب تصویر صحنه", "Choose a scene visual"), submit: L("استفاده", "Use"),
        intro: usable.length ? `<div class="grid">${usable.map(a => `<label class="item">${thumb(a)}<span><input type="radio" name="asset_id" value="${a.id}" ${attached[data.id]?.id === a.id ? "checked" : ""}> ${esc(a.title)}</span>${pill(a.rights_status)}</label>`).join("")}</div>` : nothing(L("ابتدا در کتابخانهٔ رسانه تصویر آپلود کنید.", "Upload a picture in the media library first.")),
      });
      if (picked?.asset_id) { await send("PUT", `/api/storyboards/${id}/scenes/${data.id}/media`, { asset_id: picked.asset_id }); again(); }
    },
  });
}

/* Videos and rendering ------------------------------------------------------ */

const jobRow = job => `<article class="item"><div class="row">${pill(job.status, job.cancel_requested && job.status === "running" ? L("در حال توقف", "Stopping") : undefined)}<span class="muted">${when(job.created_at)}</span>
  ${job.status === "running" ? `<div class="meter" role="progressbar" aria-valuenow="${job.progress}" aria-valuemin="0" aria-valuemax="100"><i style="width:${job.progress}%"></i></div><b>${num(job.progress)}%</b>` : ""}
  ${["queued", "running"].includes(job.status) ? btn("cancel", L("توقف", "Stop"), "danger", `data-id="${job.job_id}"`) : ""}${job.status === "failed" ? btn("retry", L("تلاش دوباره", "Retry"), "", `data-id="${job.job_id}"`) : ""}</div>
  ${job.last_error ? `<p class="note bad" dir="auto">${esc(job.last_error)}</p>` : ""}</article>`;

async function renderVideos() {
  if (!selectedProject) needProject();
  const [jobs, { renders }, system] = await Promise.all([api("/api/render/jobs"), api(P() + "/renders"), api("/api/system/status")]);
  const root = mount((system.worker_running ? "" : `<p class="note warn">${L("پردازشگر پس‌زمینه در این برنامه روشن نیست. اگر مدیر سرور آن را جدا اجرا کرده، نیازی به اقدام نیست.", "The built-in worker is off. Nothing is needed if your administrator runs a separate worker.")}</p>`) +
    card(L("صف ساخت ویدیو", "Render queue"), `<div class="stack" id="jobs">${jobs.jobs.slice(0, 12).map(jobRow).join("") || nothing(L("کاری در صف نیست.", "The queue is empty."))}</div>`, btn("editor", L("رفتن به تدوین", "Open editor"), "primary")) +
    card(L("ویدیوهای آماده", "Finished videos"), renders.map(r => `<article class="item"><video class="studio-video" controls preload="metadata" src="${pathUrl(r.path)}"></video><div class="row"><b>${esc(r.name)}</b><span class="muted">${dims(r.width || "?", r.height || "?")} · ${clock(r.duration_ms || 0)} · ${bytes(r.size_bytes)} · ${when(r.created_at)}</span></div>
      <div class="row">${btn("save", L("دانلود ویدیو", "Download"), "primary", `data-path="${esc(r.path)}"`)}${btn("srt", L("زیرنویس", "Subtitles"), "", `data-path="${esc(r.path)}"`)}${btn("publish", L("انتشار", "Publish"), "", `data-path="${esc(r.path)}"`)}${btn("repurpose", L("ساخت ویدیوی کوتاه", "Make short clips"), "", `data-path="${esc(r.path)}"`)}${btn("check", L("بررسی فنی", "Technical check"), "", `data-path="${esc(r.path)}"`)}</div></article>`).join("") || nothing(L("هنوز ویدیویی ساخته نشده است.", "No videos yet."))));
  const before = jobs.jobs.filter(j => j.status === "done").length;
  poll(root, 2, async () => {
    const fresh = await api("/api/render/jobs");
    if (fresh.jobs.filter(j => j.status === "done").length > before && ![...root.querySelectorAll("video")].some(v => !v.paused)) { renderVideos(); return false; }
    if (fresh.jobs.length) $("#jobs").innerHTML = fresh.jobs.slice(0, 12).map(jobRow).join("");
  });
  actions(root, {
    editor: () => go("editor"),
    cancel: data => send("POST", `/api/render/jobs/${data.id}/cancel`), retry: async data => { await send("POST", `/api/render/jobs/${data.id}/retry`); renderVideos(); },
    save: data => { const link = document.createElement("a"); link.href = `${P()}/renders/download?path=${enc(data.path)}`; link.download = ""; link.click(); },
    srt: data => download(`${P()}/renders/captions?path=${enc(data.path)}`, "captions.srt"),
    publish: data => { postDraft = { media_path: data.path, project_id: selectedProject }; return go("publishing"); },
    repurpose: data => { clipSource = data.path; return go("repurpose"); },
    check: async data => {
      const report = await api("/api/render/quality/" + data.path.split("/").map(enc).join("/"));
      await ask({ title: L("بررسی فنی ویدیو", "Technical check"), submit: L("بستن", "Close"), intro: report.checks.map(c => `<div class="row">${pill(c.passed ? "done" : "failed", c.passed ? "✓" : "✕")} ${esc(c.code)} <span class="muted">${esc(c.detail)}</span></div>`).join("") });
    },
  });
}
