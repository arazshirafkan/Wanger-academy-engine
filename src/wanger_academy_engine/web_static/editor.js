/* Multi-track timeline editor with live browser preview. */
"use strict";
let openTimeline = null;
const peaksCache = new Map();
const TRACK_NAMES = () => ({ visual: L("تصویر و ویدیو", "Picture & video"), audio: L("صدا", "Audio"), text: L("متن و عنوان", "Text & titles"), subtitle: L("زیرنویس", "Subtitles") });
const trackName = track => ({ Video: L("تصویر اصلی", "Video"), Overlay: L("تصویر رو", "Overlay"), Titles: L("عنوان‌ها", "Titles"), Subtitles: L("زیرنویس", "Subtitles"), Narration: L("نریشن", "Narration"), Music: L("موسیقی", "Music"), "Sound effects": L("افکت صدا", "Sound effects") })[track.name] || track.name;
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const newId = () => "c" + crypto.getRandomValues(new Uint32Array(2)).join("");

async function renderEditor() {
  if (!selectedProject) needProject();
  const list = await api(P() + "/timelines");
  if (!openTimeline || !list.timelines.some(x => x.id === openTimeline)) return renderTimelineList(list);
  const [item, media] = await Promise.all([api(`${P()}/timelines/${openTimeline}`), api(P() + "/media")]);
  new TimelineEditor(item, media.assets);
}

async function renderTimelineList(list) {
  const names = { landscape_fhd: L("افقی Full HD", "Landscape Full HD"), landscape_4k: L("افقی 4K", "Landscape 4K"), portrait_fhd: L("عمودی (استوری و شورتز)", "Portrait (Shorts, Reels)"), portrait_4k: L("عمودی 4K", "Portrait 4K"), square: L("مربع", "Square") };
  const [boards, tracks, workspace] = await Promise.all([api(P() + "/storyboards"), api(P() + "/narration"), api(P() + "/workspace")]);
  const ready = tracks.filter(x => x.status === "approved"), sounds = workspace.assets.filter(a => a.type === "audio" && a.rights_status === "cleared");
  const formats = Object.keys(list.formats).map(key => [key, `${names[key] || key} · ${list.formats[key].join("×")}`]);
  const root = mount(card(L("تدوین‌های این پروژه", "Edits in this project"), list.timelines.map(x => `<div class="project"><div><h3>${esc(x.title)}</h3><span class="muted">${x.kind === "clip" ? L("ویدیوی کوتاه", "Short clip") : L("تدوین", "Edit")} · v${num(x.version)} · ${when(x.updated_at)}</span></div><div class="row">${btn("open", L("باز کردن", "Open"), "primary", `data-id="${x.id}"`)}${btn("drop", L("حذف", "Delete"), "danger", `data-id="${x.id}"`)}</div></div>`).join("") || nothing(L("هنوز تدوینی ندارید.", "No edits yet.")),
    btn("import", L("شروع از استوری‌بورد و نریشن", "Start from storyboard"), "primary", boards.length && ready.length && sounds.length ? "" : "disabled") + btn("blank", L("تدوین خالی", "Blank edit"))) +
    (boards.length && ready.length && sounds.length ? "" : `<p class="note">${L("برای ساخت خودکار تدوین، استوری‌بورد، نریشن تأییدشده و صدای دارای مجوز لازم است.", "Automatic setup needs a storyboard, approved narration, and cleared audio.")}</p>`));
  const start = body => async form => { openTimeline = (await send("POST", P() + "/timelines", { ...form, ...body })).id; };
  const common = [{ name: "title", label: L("نام تدوین", "Edit name"), required: true, max: 200, value: L("تدوین اصلی", "Main edit") }, { name: "format", label: L("اندازهٔ ویدیو", "Video format"), options: formats }, { name: "language", label: L("زبان", "Language"), options: LANGUAGES(), value: ready[0]?.language || lang }];
  actions(root, {
    open: data => { openTimeline = data.id; return renderEditor(); },
    drop: async data => { if (await sure(L("این تدوین حذف شود؟", "Delete this edit?"))) { await send("DELETE", `${P()}/timelines/${data.id}`); renderEditor(); } },
    blank: async () => await ask({ title: L("تدوین خالی", "Blank edit"), fields: common, onSubmit: start({}) }) && renderEditor(),
    import: async () => await ask({
      title: L("شروع از استوری‌بورد", "Start from storyboard"),
      fields: [...common.slice(0, 2), { name: "storyboard_id", label: L("استوری‌بورد", "Storyboard"), options: boards.map(b => [b.id, b.title]), value: boards.at(-1)?.id }, { name: "narration_track_id", label: L("نریشن", "Narration"), options: ready.map(x => [x.id, x.title]), value: ready.at(-1)?.id }, { name: "audio_asset_id", label: L("فایل صدا", "Audio file"), options: sounds.map(a => [a.id, a.title]), value: sounds.at(-1)?.id }],
      onSubmit: start({}),
    }) && renderEditor(),
  });
}

class TimelineEditor {
  constructor(item, assets) {
    this.item = item;
    this.doc = item.document;
    this.assets = Object.fromEntries(assets.map(a => [a.id, a]));
    this.at = 0; this.scale = 0.06; this.playing = false; this.selected = null; this.track = null;
    this.undo = []; this.redo = []; this.layers = new Map(); this.sounds = new Map(); this.dirty = false;
    this.backupKey = "wanger_edit_" + item.id;
    this.draw();
    this.offerRecovery();
  }
  /* Document helpers */
  tracks() { const pictures = this.doc.tracks.filter(x => x.kind !== "audio").reverse(); return [...pictures, ...this.doc.tracks.filter(x => x.kind === "audio")]; }
  find(id) { for (const track of this.doc.tracks) { const clip = track.clips.find(c => c.id === id); if (clip) return { track, clip }; } return {}; }
  duration() { return Math.max(0, ...this.doc.tracks.filter(x => !x.muted).flatMap(x => x.clips.map(c => c.start_ms + c.duration_ms))); }
  remember() { this.undo.push(JSON.stringify(this.doc)); if (this.undo.length > 100) this.undo.shift(); this.redo = []; }
  change(action) { this.remember(); action(); this.touched(); }
  touched() {
    this.dirty = true;
    try { localStorage.setItem(this.backupKey, JSON.stringify({ version: this.item.version, document: this.doc })); } catch { /* a full browser store must not block editing */ }
    this.drawTimeline(); this.drawInspector(); this.show();
    clearTimeout(this.saveTimer);
    this.saveTimer = setTimeout(() => this.save().catch(() => {}), 1200);
    this.note(L("تغییر ذخیره‌نشده", "Unsaved changes"));
  }
  history(from, to) {
    if (!this[from].length) return;
    this[to].push(JSON.stringify(this.doc));
    this.doc = JSON.parse(this[from].pop());
    if (!this.find(this.selected).clip) this.selected = null;
    this.touched();
  }
  note(text, bad) { const node = $("#saved"); if (node) { node.textContent = text; node.className = "pill " + (bad ? "bad" : ""); } }
  async save() {
    clearTimeout(this.saveTimer);
    while (this.saving) await this.saving.catch(() => {});
    if (!this.dirty) return;
    this.dirty = false;
    this.note(L("در حال ذخیره…", "Saving…"));
    this.saving = send("PUT", `${P()}/timelines/${this.item.id}`, { expected_version: this.item.version, document: this.doc, title: this.item.title });
    try {
      this.item.version = (await this.saving).version;
      if (!this.dirty) { localStorage.removeItem(this.backupKey); this.note(L("ذخیره شد", "Saved")); }
    } catch (error) {
      this.dirty = true;
      // A lost connection is tried again; a refused edit needs the person.
      if (!error.status || error.status >= 500) this.saveTimer = setTimeout(() => this.save().catch(() => {}), 8000);
      this.note(L("ذخیره نشد: ", "Not saved: ") + explain(error), true);
      throw error;
    } finally { this.saving = null; }
  }
  async offerRecovery() {
    let saved;
    try { saved = JSON.parse(localStorage.getItem(this.backupKey)); } catch { return; }
    if (!saved?.document || JSON.stringify(saved.document) === JSON.stringify(this.doc)) { localStorage.removeItem(this.backupKey); return; }
    if (await sure(L("بازیابی تغییرات ذخیره‌نشده؟", "Recover unsaved changes?"), L("نسخه‌ای از این تدوین در مرورگر مانده که روی سرور ذخیره نشده بود.", "This browser kept an edit that never reached the server."))) this.change(() => { this.doc = saved.document; });
    else localStorage.removeItem(this.backupKey);
  }

  /* Page */
  draw() {
    const audible = Object.values(this.assets).filter(a => a.has_file);
    this.root = mount(`<div class="editor">
      <div class="row">${btn("back", L("→ همهٔ تدوین‌ها", "← All edits"))}<h2 style="margin:0">${esc(this.item.title)}</h2><span class="pill" id="saved">${L("ذخیره شد", "Saved")}</span>
        ${btn("undo", "↶", "", `title="${L("واگرد", "Undo")} (Ctrl+Z)" aria-label="${L("واگرد", "Undo")}"`)}${btn("redo", "↷", "", `title="${L("ازنو", "Redo")} (Ctrl+Y)" aria-label="${L("ازنو", "Redo")}"`)}${btn("versions", L("نسخه‌ها", "Versions"))}${btn("srt", "SRT")}${btn("export", L("ساخت ویدیو", "Export video"), "primary")}</div>
      <div id="export-state"></div>
      <div class="editor-top"><div><div class="preview-box" id="box"><div class="stage" id="stage"></div></div>
        <div class="transport">${btn("play", "▶", "primary", `id="play" aria-label="${L("پخش یا توقف", "Play or pause")}"`)}${btn("home", "⏮", "", `aria-label="${L("ابتدا", "Go to start")}"`)}<span class="clock" id="clock"></span>
        ${btn("split", L("✂ برش", "✂ Split"), "", 'title="S"')}${btn("copy", L("تکثیر", "Duplicate"))}${btn("remove", L("حذف", "Delete"), "danger", 'title="Delete"')}
        <label>${L("بزرگ‌نمایی", "Zoom")} <input type="range" id="zoom" min="-6.5" max="-0.7" step="0.1" value="${Math.log(this.scale)}"></label></div></div>
        <div class="inspector" id="inspector"></div></div>
      <div class="timeline" id="timeline"><div id="heads"></div><div class="lanes" id="lanes"><div class="lane-inner" id="inner"></div></div></div>
      <div class="toolbar">${btn("text", L("+ متن", "+ Text"))}${btn("lower", L("+ زیرنام", "+ Lower third"))}${btn("cue", L("+ زیرنویس", "+ Subtitle"))}<label class="sr-only" for="track-kind">${L("نوع لایه", "Track type")}</label><select id="track-kind">${choice(Object.entries(TRACK_NAMES()))}</select>${btn("track", L("+ لایه", "+ Track"))}</div>
      <section class="panel"><h3>${L("رسانه‌ها — کلیک کنید یا روی تایم‌لاین بکشید", "Media — click or drag onto the timeline")}</h3><div class="bin">${audible.map(a => `<button type="button" draggable="true" data-asset="${a.id}" ${a.rights_status === "cleared" && !a.rights_expired ? "" : "disabled"} title="${esc(a.title)}">${thumb(a)}<span>${esc(a.title)}</span>${a.rights_status === "cleared" ? "" : pill(a.rights_status)}</button>`).join("") || nothing(L("رسانه‌ای نیست.", "No media."))}</div></section>
      <p class="muted">${L("کلیدها: فاصله = پخش، S = برش، Delete = حذف، Ctrl+Z = واگرد، پیکان‌ها = جابه‌جایی. پیش‌نمایش تقریبی است؛ خروجی نهایی را بعد از ساخت ببینید.", "Keys: Space play, S split, Delete remove, Ctrl+Z undo, arrows move. The preview is approximate; check the exported video.")}</p></div>`);
    this.bind();
    this.fit();
    this.drawTimeline(); this.drawInspector(); this.show();
  }
  bind() {
    const root = this.root;
    actions(root, {
      back: async () => { this.pause(); await this.save(); openTimeline = null; await renderEditor(); },
      undo: () => this.history("undo", "redo"), redo: () => this.history("redo", "undo"),
      play: () => this.playing ? this.pause() : this.play(), home: () => this.seek(0),
      split: () => this.split(), copy: () => this.duplicate(), remove: () => this.remove(),
      text: () => this.addText("title"), lower: () => this.addText("lower_third"), cue: () => this.addText("subtitle"),
      track: () => this.change(() => { const kind = $("#track-kind").value; this.doc.tracks.push({ id: newId(), kind, name: TRACK_NAMES()[kind], muted: false, duck: false, clips: [] }); }),
      mute: data => this.change(() => { const track = this.doc.tracks.find(x => x.id === data.id); track.muted = !track.muted; }),
      higher: data => this.moveTrack(data.id, 1), lowerTrack: data => this.moveTrack(data.id, -1),
      pickTrack: data => { this.track = data.id; this.selected = null; this.drawTimeline(); this.drawInspector(); },
      versions: () => this.versions(), export: () => this.export(),
      srt: async () => { await this.save(); await download(`${P()}/timelines/${this.item.id}/subtitles`, "subtitles.srt"); },
    });
    $("#zoom").oninput = event => { this.scale = Math.exp(Number(event.target.value)); this.drawTimeline(); };
    root.querySelectorAll("[data-asset]").forEach(node => {
      node.onclick = () => this.addAsset(node.dataset.asset);
      node.ondragstart = event => event.dataTransfer.setData("application/x-asset", node.dataset.asset);
    });
    const lanes = $("#lanes");
    lanes.ondragover = event => { if (event.dataTransfer.types.includes("application/x-asset")) event.preventDefault(); };
    lanes.ondrop = event => {
      const id = event.dataTransfer.getData("application/x-asset");
      if (!id) return;
      event.preventDefault();
      this.addAsset(id, this.timeAt(event.clientX), event.target.closest(".lane")?.dataset.lane);
    };
    const keys = event => {
      if (!root.isConnected) { document.removeEventListener("keydown", keys); this.pause(); return; }
      if (event.target.closest("input,textarea,select,dialog") || $("#ask").open) return;
      // The physical key, so shortcuts also work while the keyboard is set to Persian.
      const key = /^Key[A-Z]$/.test(event.code) ? event.code[3].toLowerCase() : event.key.toLowerCase(), mod = event.ctrlKey || event.metaKey;
      const run = mod && key === "z" ? () => event.shiftKey ? this.history("redo", "undo") : this.history("undo", "redo") : mod && key === "y" ? () => this.history("redo", "undo")
        : mod ? null : key === " " && !event.target.closest("button") ? () => this.playing ? this.pause() : this.play()
        : key === "s" ? () => this.split() : ["delete", "backspace"].includes(key) ? () => this.remove()
        : key === "arrowright" ? () => this.nudge(1, event.shiftKey) : key === "arrowleft" ? () => this.nudge(-1, event.shiftKey) : null;
      if (run) { event.preventDefault(); run(); }
    };
    document.addEventListener("keydown", keys);
    this.observer = new ResizeObserver(() => root.isConnected ? this.fit() : this.observer.disconnect());
    this.observer.observe($("#box"));
    addEventListener("beforeunload", event => { if (this.dirty && root.isConnected) event.preventDefault(); });
  }
  fit() {
    const box = $("#box"), stage = $("#stage"), ratio = this.doc.width / this.doc.height;
    const width = Math.min(box.clientWidth - 16, (box.clientHeight - 16) * ratio);
    stage.style.width = width + "px"; stage.style.height = width / ratio + "px";
  }

  /* Timeline drawing and dragging */
  timeAt(clientX) { return Math.max(0, Math.round((clientX - $("#inner").getBoundingClientRect().left) / this.scale)); }
  drawTimeline() {
    const total = this.duration() + 15000, step = [500, 1000, 2000, 5000, 10000, 30000, 60000, 300000].find(x => x * this.scale >= 60) || 600000;
    $("#heads").innerHTML = '<div class="ruler-head"></div>' + this.tracks().map(track => `<div class="track-head ${this.track === track.id ? "selected" : ""}">${btn("mute", track.muted ? "🚫" : track.kind === "audio" ? "🔊" : "👁", "keep", `data-id="${track.id}" aria-label="${L("روشن یا خاموش", "Toggle")} ${esc(trackName(track))}" aria-pressed="${track.muted}"`)}<b title="${esc(trackName(track))}">${esc(trackName(track))}</b>${btn("higher", "↑", "", `data-id="${track.id}" aria-label="${L("بالاتر", "Up")}"`)}${btn("lowerTrack", "↓", "", `data-id="${track.id}" aria-label="${L("پایین‌تر", "Down")}"`)}${btn("pickTrack", "⋯", "keep", `data-id="${track.id}" aria-label="${L("تنظیمات لایه", "Track settings")}"`)}</div>`).join("");
    const marks = [];
    for (let at = 0; at <= total; at += step) marks.push(`<span style="left:${at * this.scale}px">${clock(at)}</span>`);
    $("#inner").style.width = total * this.scale + "px";
    $("#inner").innerHTML = `<div class="ruler" id="ruler">${marks.join("")}</div>` + this.tracks().map(track => `<div class="lane ${track.muted ? "muted" : ""}" data-lane="${track.id}" data-kind="${track.kind}">${track.clips.map(clip =>
      `<button type="button" class="clip ${track.kind} ${clip.id === this.selected ? "selected" : ""}" data-clip="${clip.id}" style="left:${clip.start_ms * this.scale}px;width:${Math.max(6, clip.duration_ms * this.scale)}px">${track.kind === "audio" ? this.wave(clip) : ""}<i class="edge l"></i>${esc(clip.text || clip.label || this.assets[clip.asset_id]?.title || "")}<i class="edge r"></i></button>`).join("")}</div>`).join("") + '<div class="playhead" id="playhead"></div>';
    $("#ruler").onpointerdown = event => {
      const move = e => this.seek(this.timeAt(e.clientX));
      move(event);
      $("#ruler").setPointerCapture(event.pointerId);
      $("#ruler").onpointermove = move;
      $("#ruler").onpointerup = () => { $("#ruler").onpointermove = null; };
    };
    $("#inner").querySelectorAll(".clip").forEach(node => { node.onpointerdown = event => this.drag(event, node); node.onclick = () => this.select(node.dataset.clip); });
    this.movePlayhead();
  }
  select(id) {
    this.selected = id; this.track = null;
    $("#inner").querySelectorAll(".clip").forEach(node => node.classList.toggle("selected", node.dataset.clip === id));
    this.drawInspector();
  }
  snap(value, ignore) {
    let best = value, distance = 8 / this.scale;
    const points = [0, this.at, ...this.doc.tracks.flatMap(x => x.clips.filter(c => c.id !== ignore).flatMap(c => [c.start_ms, c.start_ms + c.duration_ms]))];
    for (const point of points) if (Math.abs(point - value) < distance) { distance = Math.abs(point - value); best = point; }
    return Math.max(0, Math.round(best));
  }
  sourceLeft(clip) { const length = this.assets[clip.asset_id]?.duration_ms; return length && !clip.loop ? length - (clip.source_in_ms || 0) : Infinity; }
  drag(event, node) {
    if (event.button) return;
    event.preventDefault();
    node.focus();
    const { track, clip } = this.find(node.dataset.clip), edge = event.target.classList.contains("edge") ? (event.target.classList.contains("l") ? "l" : "r") : "";
    this.select(clip.id);
    const x = event.clientX, before = JSON.stringify(this.doc), original = { ...clip };
    let moved = false, lane = null;
    const move = e => {
      const delta = (e.clientX - x) / this.scale;
      if (!moved && Math.abs(e.clientX - x) < 3 && Math.abs(e.clientY - event.clientY) < 8) return;
      moved = true;
      if (edge === "l") {
        // Trimming the start moves the source in-point by the same amount.
        const end = original.start_ms + original.duration_ms, low = clip.asset_id && !clip.loop && this.assets[clip.asset_id]?.duration_ms ? original.start_ms - (original.source_in_ms || 0) : 0;
        clip.start_ms = clamp(this.snap(original.start_ms + delta, clip.id), Math.max(0, low), end - 100);
        clip.duration_ms = end - clip.start_ms;
        if (this.assets[clip.asset_id]?.duration_ms) clip.source_in_ms = Math.max(0, (original.source_in_ms || 0) + clip.start_ms - original.start_ms);
      } else if (edge === "r") {
        clip.duration_ms = Math.round(clamp(this.snap(original.start_ms + original.duration_ms + delta, clip.id) - clip.start_ms, 100, this.sourceLeft(clip)));
      } else {
        const start = this.snap(original.start_ms + delta, clip.id), byEnd = this.snap(original.start_ms + delta + clip.duration_ms, clip.id) - clip.duration_ms;
        const wish = original.start_ms + delta;
        clip.start_ms = Math.max(0, Math.round(Math.abs(start - wish) > 0.5 ? start : byEnd));
        const under = document.elementsFromPoint(e.clientX, e.clientY).find(n => n.classList?.contains("lane"));
        lane = under?.dataset.kind === track.kind && under.dataset.lane !== track.id ? under : null;
        $("#inner").querySelectorAll(".lane").forEach(n => n.classList.toggle("over", n === lane));
      }
      node.style.left = clip.start_ms * this.scale + "px"; node.style.width = clip.duration_ms * this.scale + "px";
      this.show();
    };
    const finish = () => {
      removeEventListener("pointermove", move); removeEventListener("pointerup", finish); removeEventListener("pointercancel", finish);
      if (!moved) return;
      if (lane) { track.clips = track.clips.filter(c => c !== clip); this.doc.tracks.find(t => t.id === lane.dataset.lane).clips.push(clip); }
      this.tidy(clip);
      this.undo.push(before); this.redo = [];
      this.touched();
    };
    addEventListener("pointermove", move); addEventListener("pointerup", finish); addEventListener("pointercancel", finish);
  }
  /** Keep volume points and fades inside a clip after its length changes. */
  tidy(clip) {
    if (clip.keyframes) clip.keyframes = clip.keyframes.filter(p => p.at_ms <= clip.duration_ms);
    for (const name of ["fade_in_ms", "fade_out_ms"]) if (clip[name]) clip[name] = Math.min(clip[name], clip.duration_ms);
  }
  moveTrack(id, step) {
    const target = this.doc.tracks.find(x => x.id === id), audio = target.kind === "audio";
    const group = this.doc.tracks.filter(x => (x.kind === "audio") === audio), at = group.indexOf(target), to = at + (audio ? -step : step);
    if (to < 0 || to >= group.length) return;
    this.change(() => { group.splice(to, 0, group.splice(at, 1)[0]); this.doc.tracks = audio ? [...this.doc.tracks.filter(x => x.kind !== "audio"), ...group] : [...group, ...this.doc.tracks.filter(x => x.kind === "audio")]; });
  }

  /* Editing commands */
  lane(kind, wanted) {
    let track = this.doc.tracks.find(x => x.id === wanted && x.kind === kind) || this.doc.tracks.find(x => x.id === this.track && x.kind === kind) || this.doc.tracks.find(x => x.kind === kind);
    if (!track) { track = { id: newId(), kind, name: TRACK_NAMES()[kind], muted: false, duck: false, clips: [] }; this.doc.tracks.push(track); }
    return track;
  }
  addAsset(id, at = Math.round(this.at), lane) {
    const asset = this.assets[id];
    this.change(() => {
      const clip = { id: newId(), asset_id: id, label: asset.title.slice(0, 200), start_ms: at, duration_ms: Math.max(100, asset.duration_ms || 5000), source_in_ms: 0, volume: 1, loop: false };
      if (asset.type === "audio") Object.assign(clip, { fade_in_ms: 0, fade_out_ms: 0, keyframes: [] });
      else Object.assign(clip, { fit: "contain", x: 0, y: 0, scale: 1, opacity: 1, motion: "none", effect: "none", keep_audio: asset.type === "video", transition_in: { type: "none", duration_ms: 0 }, transition_out: { type: "none", duration_ms: 0 } });
      this.lane(asset.type === "audio" ? "audio" : "visual", lane).clips.push(clip);
      this.selected = clip.id;
    });
  }
  addText(style) {
    this.change(() => {
      const subtitle = style === "subtitle", clip = { id: newId(), text: subtitle ? L("متن زیرنویس", "Subtitle text") : style === "title" ? L("عنوان", "Title") : L("نام گوینده", "Speaker name"), start_ms: Math.round(this.at), duration_ms: 3000 };
      if (!subtitle) Object.assign(clip, style === "title" ? { style, animation: "fade", x: 0.5, y: 0.4, size: 0.09, color: "#ffffff", background: null } : { style, animation: "slide_in", x: 0.25, y: 0.82, size: 0.05, color: "#ffffff", background: "#0e6e83" });
      this.lane(subtitle ? "subtitle" : "text").clips.push(clip);
      this.selected = clip.id;
    });
  }
  split() {
    const at = Math.round(this.at), inside = c => at > c.start_ms + 40 && at < c.start_ms + c.duration_ms - 40;
    let targets = this.selected ? [this.find(this.selected)].filter(x => x.clip && inside(x.clip)) : this.doc.tracks.flatMap(track => track.clips.filter(inside).map(clip => ({ track, clip })));
    if (!targets.length) return showToast(L("نشانگر زمان را وسط یک قطعه ببرید.", "Place the playhead inside a clip."));
    this.change(() => {
      for (const { track, clip } of targets) {
        const first = at - clip.start_ms, second = JSON.parse(JSON.stringify(clip)), length = this.assets[clip.asset_id]?.duration_ms;
        Object.assign(second, { id: newId(), start_ms: at, duration_ms: clip.duration_ms - first });
        if (length) second.source_in_ms = clip.loop ? ((clip.source_in_ms || 0) + first) % length : (clip.source_in_ms || 0) + first;
        if (clip.transition_in) { clip.transition_out = { type: "none", duration_ms: 0 }; second.transition_in = { type: "none", duration_ms: 0 }; }
        if (clip.keyframes) {
          const here = this.level(clip, first, false);
          if (clip.keyframes.length) {
            second.keyframes = [{ at_ms: 0, volume: here }, ...clip.keyframes.filter(p => p.at_ms > first).map(p => ({ ...p, at_ms: p.at_ms - first }))];
            clip.keyframes = [...clip.keyframes.filter(p => p.at_ms < first), { at_ms: first, volume: here }];
          }
          clip.fade_out_ms = 0; second.fade_in_ms = 0;
        }
        clip.duration_ms = first;
        this.tidy(clip); this.tidy(second);
        track.clips.push(second);
        this.selected = second.id;
      }
    });
  }
  duplicate() {
    const { track, clip } = this.find(this.selected);
    if (!clip) return showToast(L("اول یک قطعه انتخاب کنید.", "Select a clip first."));
    this.change(() => { const copy = { ...JSON.parse(JSON.stringify(clip)), id: newId(), start_ms: clip.start_ms + clip.duration_ms }; track.clips.push(copy); this.selected = copy.id; });
  }
  remove() {
    const { track, clip } = this.find(this.selected);
    if (!clip) return showToast(L("اول یک قطعه انتخاب کنید.", "Select a clip first."));
    this.change(() => { track.clips = track.clips.filter(c => c !== clip); this.selected = null; });
  }
  nudge(direction, far) {
    const step = direction * (far ? 1000 : Math.round(1000 / this.doc.fps)), { clip } = this.find(this.selected);
    if (clip && document.activeElement?.classList.contains("clip")) { this.change(() => { clip.start_ms = Math.max(0, clip.start_ms + step); }); $("#inner").querySelector(`[data-clip="${clip.id}"]`)?.focus(); } else this.seek(this.at + step);
  }

  /* Inspector */
  drawInspector() {
    const box = $("#inspector"), { track, clip } = this.find(this.selected), lane = this.doc.tracks.find(x => x.id === this.track);
    if (document.activeElement && box.contains(document.activeElement) && box.dataset.clip === (clip?.id || lane?.id || "")) return;
    box.dataset.clip = clip?.id || lane?.id || "";
    const seconds = (name, label, value) => field({ name, label, type: "number", min: 0, step: "0.01", value: (value / 1000).toFixed(2) });
    const range = (name, label, value, min, max, step = 0.01) => `<label>${label}<input type="range" name="${name}" min="${min}" max="${max}" step="${step}" value="${value}"></label>`;
    const names = { none: L("هیچ", "None"), fade: L("محو", "Fade"), slide_left: L("کشویی چپ", "Slide left"), slide_right: L("کشویی راست", "Slide right"), slide_up: L("کشویی بالا", "Slide up"), slide_down: L("کشویی پایین", "Slide down"), slide_in: L("ورود از کنار", "Slide in"), zoom_in: L("نزدیک‌شدن", "Zoom in"), zoom_out: L("دورشدن", "Zoom out"), pan_left: L("حرکت به چپ", "Pan left"), pan_right: L("حرکت به راست", "Pan right"), grayscale: L("سیاه‌وسفید", "Grayscale"), sepia: L("قدیمی", "Sepia"), contrast: L("کنتراست", "Contrast"), vignette: L("لبه تیره", "Vignette"), contain: L("کامل", "Fit whole"), cover: L("پرکردن کادر", "Fill frame"), blur: L("زمینهٔ محو", "Blurred sides"), title: L("عنوان", "Title"), lower_third: L("زیرنام", "Lower third"), caption: L("توضیح", "Caption"), callout: L("نکته", "Callout") };
    const opts = keys => keys.map(key => [key, names[key]]), moves = ["none", "fade", "slide_left", "slide_right", "slide_up", "slide_down"];
    let html;
    if (clip) {
      html = `<h3>${esc(clip.label || TRACK_NAMES()[track.kind])}</h3>` + (clip.text !== undefined ? field({ name: "text", label: L("متن", "Text"), rows: 3, max: 2000, value: clip.text }) : "") + `<div class="pair">${seconds("start_ms", L("شروع (ثانیه)", "Start (s)"), clip.start_ms)}${seconds("duration_ms", L("مدت (ثانیه)", "Length (s)"), clip.duration_ms)}</div>`;
      if (track.kind === "visual") {
        const video = this.assets[clip.asset_id]?.type === "video";
        html += (video ? seconds("source_in_ms", L("شروع از ثانیهٔ منبع", "Start inside source (s)"), clip.source_in_ms) + field({ name: "keep_audio", type: "checkbox", label: L("صدای خود ویدیو", "Use the video's sound"), value: clip.keep_audio }) + range("volume", L("بلندی", "Volume"), clip.volume, 0, 2) + field({ name: "loop", type: "checkbox", label: L("تکرار", "Loop"), value: clip.loop }) : "")
          + field({ name: "fit", label: L("جای‌گیری", "Fit"), options: opts(["contain", "cover", "blur"]), value: clip.fit }) + range("scale", L("اندازه", "Size"), clip.scale, 0.05, 1) + `<div class="pair">${range("x", L("افقی", "Horizontal"), clip.x, -1, 1)}${range("y", L("عمودی", "Vertical"), clip.y, -1, 1)}</div>` + range("opacity", L("شفافیت", "Opacity"), clip.opacity, 0, 1)
          + field({ name: "motion", label: L("حرکت", "Motion"), options: opts(["none", "zoom_in", "zoom_out", "pan_left", "pan_right"]), value: clip.motion }) + field({ name: "effect", label: L("جلوه", "Effect"), options: opts(["none", "grayscale", "sepia", "contrast", "vignette"]), value: clip.effect })
          + `<div class="pair">${field({ name: "in_type", label: L("ورود", "Enter"), options: opts(moves), value: clip.transition_in.type })}${seconds("in_ms", L("مدت", "Length"), clip.transition_in.duration_ms || 500)}${field({ name: "out_type", label: L("خروج", "Exit"), options: opts(moves), value: clip.transition_out.type })}${seconds("out_ms", L("مدت", "Length"), clip.transition_out.duration_ms || 500)}</div>`;
      } else if (track.kind === "audio") {
        html += seconds("source_in_ms", L("شروع از ثانیهٔ منبع", "Start inside source (s)"), clip.source_in_ms) + range("volume", L("بلندی", "Volume"), clip.volume, 0, 2) + `<div class="pair">${seconds("fade_in_ms", L("شروع آرام", "Fade in"), clip.fade_in_ms)}${seconds("fade_out_ms", L("پایان آرام", "Fade out"), clip.fade_out_ms)}</div>` + field({ name: "loop", type: "checkbox", label: L("تکرار", "Loop"), value: clip.loop })
          + `<h4>${L("تغییر بلندی در طول زمان", "Volume over time")}</h4>${clip.keyframes.map((p, i) => `<div class="row"><span class="clock" style="min-width:56px">${clock(p.at_ms)}</span><input type="range" data-point="${i}" min="0" max="2" step="0.01" value="${p.volume}" aria-label="${L("بلندی", "Volume")}"><button type="button" data-drop-point="${i}" aria-label="${L("حذف نقطه", "Remove point")}">✕</button></div>`).join("")}<button type="button" id="add-point">${L("افزودن نقطه در محل نشانگر", "Add point at playhead")}</button>`;
      } else if (track.kind === "text") {
        html += `<div class="pair">${field({ name: "style", label: L("سبک", "Style"), options: opts(["title", "lower_third", "caption", "callout"]), value: clip.style })}${field({ name: "animation", label: L("حرکت", "Animation"), options: opts(["none", "fade", "slide_up", "slide_in"]), value: clip.animation })}</div>` + range("size", L("اندازه", "Size"), clip.size, 0.02, 0.25, 0.005) + `<div class="pair">${range("x", L("افقی", "Horizontal"), clip.x, 0, 1)}${range("y", L("عمودی", "Vertical"), clip.y, 0, 1)}${field({ name: "color", type: "color", label: L("رنگ", "Color"), value: clip.color })}${field({ name: "background", type: "color", label: L("زمینه", "Background"), value: clip.background || "#000000" })}</div>` + field({ name: "boxed", type: "checkbox", label: L("زمینه داشته باشد", "Show background"), value: !!clip.background });
      }
    } else if (lane) {
      html = `<h3>${L("تنظیمات لایه", "Track settings")}</h3>` + field({ name: "name", label: L("نام", "Name"), max: 80, value: trackName(lane) }) + (lane.kind === "audio" ? field({ name: "duck", type: "checkbox", label: L("هنگام نریشن خودکار آرام شود", "Lower automatically under speech"), value: lane.duck }) : "") + `<button type="button" id="drop-track" class="danger">${L("حذف لایه", "Delete track")}</button>`;
    } else {
      html = `<h3>${L("تنظیمات ویدیو", "Video settings")}</h3><p class="muted">${dims(this.doc.width, this.doc.height)}</p>` + field({ name: "fps", label: L("فریم در ثانیه", "Frames per second"), options: [24, 25, 30, 50, 60].map(x => [x, x]), value: this.doc.fps }) + field({ name: "background", type: "color", label: L("رنگ زمینه", "Background"), value: this.doc.background }) + field({ name: "burn_subtitles", type: "checkbox", label: L("زیرنویس همیشه روی تصویر باشد", "Burn subtitles into the picture"), value: this.doc.burn_subtitles }) + `<p class="muted">${L("برای تنظیم، یک قطعه را انتخاب کنید.", "Select a clip to change it.")}</p>`;
    }
    box.innerHTML = `<form>${html}</form>`;
    const form = box.firstElementChild;
    form.onsubmit = event => event.preventDefault();
    form.onfocusin = () => { this.baseline = JSON.stringify(this.doc); };
    form.oninput = event => {
      const node = event.target;
      if (!this.baseline) this.baseline = JSON.stringify(this.doc);
      if (node.dataset.point) clip.keyframes[node.dataset.point].volume = Number(node.value);
      else if (!this.apply(clip, lane, node)) return;
      if (this.baseline !== JSON.stringify(this.doc)) { this.undo.push(this.baseline); this.redo = []; this.baseline = JSON.stringify(this.doc); }
      this.touched();
    };
    box.querySelectorAll("[data-drop-point]").forEach(node => { node.onclick = () => { node.blur(); box.dataset.clip = ""; this.change(() => clip.keyframes.splice(Number(node.dataset.dropPoint), 1)); }; });
    if ($("#add-point")) $("#add-point").onclick = event => {
      const at = Math.round(this.at) - clip.start_ms;
      if (at < 0 || at > clip.duration_ms) return showToast(L("نشانگر زمان را روی این قطعه ببرید.", "Place the playhead on this clip."));
      event.target.blur();
      this.change(() => { const volume = this.level(clip, at, false); clip.keyframes = [...clip.keyframes.filter(p => p.at_ms !== at), { at_ms: at, volume }].sort((a, b) => a.at_ms - b.at_ms); });
    };
    if ($("#drop-track")) $("#drop-track").onclick = () => { if (this.doc.tracks.length > 1) this.change(() => { this.doc.tracks = this.doc.tracks.filter(x => x !== lane); this.track = null; }); };
  }
  apply(clip, lane, node) {
    const { name } = node, value = node.type === "checkbox" ? node.checked : ["number", "range"].includes(node.type) ? Number(node.value) : node.value;
    if (node.type === "number" && (node.value === "" || !Number.isFinite(value) || value < 0)) return false;
    const target = clip || lane || this.doc;
    if (["name", "text"].includes(name) && !value.trim()) return false;
    if (name === "in_type" || name === "in_ms" || name === "out_type" || name === "out_ms") {
      const form = node.form.elements, side = name.split("_")[0];
      clip["transition_" + side] = { type: form[side + "_type"].value, duration_ms: Math.min(clip.duration_ms, 5000, Math.round(Number(form[side + "_ms"].value) * 1000)) };
    } else if (name.endsWith("_ms")) {
      let ms = Math.round(value * 1000);
      if (name === "duration_ms") ms = Math.round(clamp(ms, 100, this.sourceLeft(clip)));
      if (name === "source_in_ms") ms = Math.min(ms, Math.max(0, (this.assets[clip.asset_id]?.duration_ms || 0) - 100));
      if (name.startsWith("fade_")) ms = Math.min(ms, clip.duration_ms, 30000);
      target[name] = ms;
      if (name === "duration_ms" || name === "source_in_ms") { clip.duration_ms = Math.round(Math.min(clip.duration_ms, this.sourceLeft(clip))); this.tidy(clip); }
    } else if (clip && (name === "boxed" || name === "background")) clip.background = node.form.elements.boxed.checked ? node.form.elements.background.value : null;
    else target[name] = name === "fps" ? Number(value) : value;
    return true;
  }

  /* Playback */
  level(clip, local, fades = true) {
    let value = clip.volume ?? 1;
    const points = clip.keyframes || [];
    if (points.length) {
      const next = points.findIndex(p => p.at_ms >= local);
      if (next === 0) value = points[0].volume; else if (next < 0) value = points.at(-1).volume;
      else { const a = points[next - 1], b = points[next]; value = a.volume + (b.volume - a.volume) * (local - a.at_ms) / Math.max(1, b.at_ms - a.at_ms); }
      if (fades) value *= clip.volume ?? 1;
    }
    if (!fades) return points.length ? Math.round(value * 100) / 100 : 1; // points multiply the clip volume
    if (clip.fade_in_ms) value *= Math.min(1, local / clip.fade_in_ms);
    if (clip.fade_out_ms) value *= Math.min(1, (clip.duration_ms - local) / clip.fade_out_ms);
    return clamp(value, 0, 1);
  }
  play() {
    if (this.at >= this.duration() - 30) this.at = 0;
    this.playing = true; $("#play").textContent = "⏸";
    let last = performance.now();
    const tick = now => {
      if (!this.playing) return;
      if (!this.root.isConnected) return this.pause();
      this.at += now - last; last = now;
      if (this.at >= this.duration()) { this.at = this.duration(); this.pause(); }
      this.show();
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }
  pause() {
    this.playing = false;
    for (const media of [...this.sounds.values(), ...[...this.layers.values()].flatMap(n => [...n.querySelectorAll("video")])]) media.pause();
    if ($("#play")) $("#play").textContent = "▶";
  }
  seek(at) { this.at = clamp(at, 0, Math.max(this.duration(), 0)); this.show(); }
  movePlayhead() {
    const x = this.at * this.scale, lanes = $("#lanes");
    if ($("#playhead")) $("#playhead").style.left = x + "px";
    $("#clock").textContent = `${clock(this.at)}.${Math.floor(this.at % 1000 / 100)} / ${clock(this.duration())}`;
    if (this.playing && (x > lanes.scrollLeft + lanes.clientWidth - 40 || x < lanes.scrollLeft)) lanes.scrollLeft = x - 60;
  }
  /** Bring one media element to the right source time without constant seeking. */
  follow(media, clip, local) {
    const length = this.assets[clip.asset_id]?.duration_ms || 0;
    let wanted = (clip.source_in_ms || 0) + local;
    if (clip.loop && length) wanted %= length;
    if (Math.abs(media.currentTime * 1000 - wanted) > (this.playing ? 250 : 30)) media.currentTime = wanted / 1000;
    if (this.playing && media.paused) media.play().catch(() => {}); else if (!this.playing && !media.paused) media.pause();
  }
  show() {
    const stage = $("#stage");
    if (!stage) return;
    this.movePlayhead();
    stage.style.background = this.doc.background;
    const used = new Set(), heard = new Set(), t = this.at;
    const active = track => track.muted ? [] : track.clips.filter(c => t >= c.start_ms && t < c.start_ms + c.duration_ms);
    const speech = this.doc.tracks.some(x => x.kind === "audio" && !x.duck && active(x).length);
    this.doc.tracks.forEach((track, z) => active(track).forEach(clip => {
      const local = t - clip.start_ms, asset = this.assets[clip.asset_id];
      if (track.kind === "audio") {
        if (!asset?.has_file) return;
        let sound = this.sounds.get(clip.id);
        if (!sound) { sound = new Audio(mediaUrl(asset.id)); this.sounds.set(clip.id, sound); }
        heard.add(clip.id);
        sound.volume = clamp(this.level(clip, local) * (track.duck && speech ? 0.35 : 1), 0, 1);
        this.follow(sound, clip, local);
        return;
      }
      let node = this.layers.get(clip.id);
      if (!node) {
        node = document.createElement("div");
        if (track.kind === "visual") {
          node.className = "layer";
          const make = extra => { const media = document.createElement(asset?.type === "video" ? "video" : "img"); media.src = asset?.type === "diagram" ? `/api/assets/${clip.asset_id}/content` : mediaUrl(clip.asset_id); if (media.tagName === "VIDEO") { media.playsInline = true; media.preload = "auto"; media.muted = extra; } else media.alt = ""; return media; };
          node.append(make(false));
          if (asset?.type !== "video") { const back = make(true); back.style.cssText = "position:absolute;inset:0;object-fit:cover;filter:blur(18px) brightness(.8)"; node.prepend(back); }
          node.lastElementChild.style.position = "relative";
        } else if (track.kind === "text") { node.className = "words"; node.onpointerdown = event => this.dragText(event, clip.id); } else node.className = "cue";
        node.dir = this.doc.language === "fa" ? "rtl" : "ltr";
        this.layers.set(clip.id, node);
        stage.append(node);
      }
      used.add(clip.id);
      node.style.zIndex = z;
      if (track.kind === "subtitle") { if (node.textContent !== clip.text) node.textContent = clip.text; return; }
      const part = clamp(local / clip.duration_ms, 0, 1);
      if (track.kind === "text") {
        if (node.textContent !== clip.text) node.textContent = clip.text;
        const enter = clamp(local / 350, 0, 1), leave = clamp((clip.duration_ms - local) / 350, 0, 1), soft = clip.animation === "none" ? 1 : Math.min(enter, leave);
        const shift = clip.animation === "slide_up" ? `0,${(1 - enter) * 60}%` : clip.animation === "slide_in" ? `${(enter - 1) * 60}%,0` : "0,0";
        Object.assign(node.style, { left: clip.x * 100 + "%", top: clip.y * 100 + "%", fontSize: clip.size * 100 + "cqh", color: clip.color, background: clip.background || "none", padding: clip.background ? ".15em .5em" : "0", opacity: soft, transform: `translate(-50%,-50%) translate(${shift})` });
        return;
      }
      let x = clip.x * 100, y = clip.y * 100, opacity = clip.opacity;
      for (const [side, rest] of [["in", local], ["out", clip.duration_ms - local]]) {
        const move = clip["transition_" + side];
        if (move.type === "none" || rest >= move.duration_ms) continue;
        const gap = 1 - rest / move.duration_ms, sign = side === "in" ? 1 : -1;
        if (move.type === "fade") opacity *= 1 - gap;
        if (move.type === "slide_left") x += 100 * gap * sign; if (move.type === "slide_right") x -= 100 * gap * sign;
        if (move.type === "slide_up") y += 100 * gap * sign; if (move.type === "slide_down") y -= 100 * gap * sign;
      }
      const zoom = { zoom_in: 1 + 0.12 * part, zoom_out: 1.12 - 0.12 * part, pan_left: 1.1, pan_right: 1.1 }[clip.motion] || 1, pan = clip.motion === "pan_left" ? 4.5 - 9 * (1 - part) : clip.motion === "pan_right" ? 4.5 - 9 * part : 0;
      const main = node.lastElementChild;
      if (node.childElementCount > 1) node.firstElementChild.hidden = clip.fit !== "blur";
      main.style.objectFit = clip.fit === "cover" ? "cover" : "contain";
      main.style.transform = `translateX(${pan}%) scale(${zoom})`;
      Object.assign(node.style, { opacity, overflow: "hidden", transform: `translate(${x}%,${y}%) scale(${clip.scale})`, filter: { grayscale: "grayscale(1)", sepia: "sepia(.8)", contrast: "contrast(1.25)" }[clip.effect] || "none", boxShadow: "none" });
      if (main.tagName === "VIDEO") { main.muted = !clip.keep_audio; main.volume = clamp(clip.volume, 0, 1); this.follow(main, clip, local); }
    }));
    for (const [id, node] of this.layers) if (!used.has(id)) { node.querySelectorAll("video").forEach(v => v.pause()); node.remove(); this.layers.delete(id); }
    for (const [id, sound] of this.sounds) if (!heard.has(id)) { sound.pause(); if (this.sounds.size > 12) { sound.removeAttribute("src"); this.sounds.delete(id); } }
  }
  dragText(event, id) {
    event.preventDefault();
    this.select(id);
    const { clip } = this.find(id), box = $("#stage").getBoundingClientRect(), before = JSON.stringify(this.doc), from = { x: clip.x, y: clip.y };
    const move = e => { clip.x = clamp(Math.round((from.x + (e.clientX - event.clientX) / box.width) * 1000) / 1000, 0, 1); clip.y = clamp(Math.round((from.y + (e.clientY - event.clientY) / box.height) * 1000) / 1000, 0, 1); this.show(); };
    const finish = () => { removeEventListener("pointermove", move); removeEventListener("pointerup", finish); if (JSON.stringify(this.doc) !== before) { this.undo.push(before); this.redo = []; this.touched(); } };
    addEventListener("pointermove", move); addEventListener("pointerup", finish);
  }
  /** Real waveform peaks, decoded once per audio file in this session. */
  wave(clip) {
    const asset = this.assets[clip.asset_id], peaks = peaksCache.get(clip.asset_id);
    if (!peaks) {
      if (asset?.has_file && asset.duration_ms < 20 * 60000 && !peaksCache.has(clip.asset_id)) { peaksCache.set(clip.asset_id, null); this.decode(asset); }
      return "";
    }
    const from = (clip.source_in_ms || 0) / asset.duration_ms, to = Math.min(1, from + clip.duration_ms / asset.duration_ms), slice = peaks.slice(Math.floor(from * peaks.length), Math.ceil(to * peaks.length)), wide = Math.max(1, slice.length);
    const line = (clip.keyframes || []).length ? `<polyline points="${[[0, this.level(clip, 0, false)], ...clip.keyframes.map(p => [p.at_ms / clip.duration_ms * wide, p.volume]), [wide, this.level(clip, clip.duration_ms, false)]].map(([x, v]) => `${x},${40 - v * 19}`).join(" ")}" fill="none" stroke="#f2b134" stroke-width="2" vector-effect="non-scaling-stroke"/>` : "";
    return `<svg viewBox="0 0 ${wide} 40" preserveAspectRatio="none" aria-hidden="true"><path d="${slice.map((v, i) => `M${i} ${20 - v * 18}V${20 + v * 18}`).join("")}" stroke="#ffffff66" stroke-width="1"/>${line}</svg>`;
  }
  async decode(asset) {
    try {
      const data = await (await fetch(mediaUrl(asset.id))).arrayBuffer(), audio = await new OfflineAudioContext(1, 1, 22050).decodeAudioData(data), samples = audio.getChannelData(0);
      const count = Math.min(3000, Math.max(60, Math.round(asset.duration_ms / 60))), size = Math.max(1, Math.floor(samples.length / count)), peaks = [];
      for (let i = 0; i < count; i++) { let top = 0; for (let j = i * size; j < (i + 1) * size; j += 4) top = Math.max(top, Math.abs(samples[j] || 0)); peaks.push(Math.round(top * 100) / 100); }
      peaksCache.set(asset.id, peaks);
      if (this.root.isConnected) this.drawTimeline();
    } catch { /* the clip stays usable without its waveform */ }
  }

  /* Versions and export */
  async versions() {
    await this.save();
    const { versions } = await api(`${P()}/timelines/${this.item.id}/versions`);
    const picked = await ask({ title: L("نسخه‌های ذخیره‌شده", "Saved versions"), intro: `<p class="muted">${L("برگرداندن، نسخهٔ فعلی را پاک نمی‌کند.", "Restoring keeps the current version in the history.")}</p>`, fields: [{ name: "version", label: L("نسخه", "Version"), options: versions.map(v => [v.version, `v${v.version} · ${when(v.saved_at)}`]) }], submit: L("برگرداندن", "Restore") });
    if (picked) { this.pause(); await send("POST", `${P()}/timelines/${this.item.id}/restore`, { version: Number(picked.version) }); await renderEditor(); }
  }
  async export() {
    this.pause();
    await this.save();
    if (!this.duration()) return showToast(L("تایم‌لاین خالی است.", "The timeline is empty."));
    let job;
    await ask({
      title: L("ساخت ویدیو", "Export video"), intro: `<p>${dims(this.doc.width, this.doc.height)} · ${clock(this.duration())}</p>`,
      fields: [{ name: "quality", label: L("کیفیت", "Quality"), options: [["standard", L("استاندارد", "Standard")], ["high", L("بالا (کندتر)", "High (slower)")], ["draft", L("پیش‌نمایش سریع", "Fast draft")]] }], submit: L("شروع", "Start"),
      onSubmit: async form => { job = await send("POST", `${P()}/timelines/${this.item.id}/export`, form); },
    });
    if (!job) return;
    const state = $("#export-state"), draw = item => {
      state.innerHTML = `<div class="note ${item.status === "failed" ? "bad" : ""}"><div class="row">${pill(item.status)}<div class="meter" role="progressbar" aria-valuenow="${item.progress}"><i style="width:${item.status === "done" ? 100 : item.progress}%"></i></div><b>${num(item.status === "done" ? 100 : item.progress)}%</b>${["queued", "running"].includes(item.status) ? `<button type="button" id="stop">${L("توقف", "Stop")}</button>` : `<button type="button" id="see" class="primary">${L("مشاهدهٔ ویدیوها", "Open videos")}</button>`}</div>${esc(item.last_error || "")}</div>`;
      if ($("#stop")) $("#stop").onclick = event => busy(event.target, () => send("POST", `/api/render/jobs/${job.job_id}/cancel`));
      if ($("#see")) $("#see").onclick = () => go("render");
    };
    draw({ status: "queued", progress: 0 });
    poll(this.root, 1.5, async () => {
      const item = (await api("/api/render/jobs")).jobs.find(x => x.job_id === job.job_id);
      if (!item) return;
      draw(item);
      return ["queued", "running"].includes(item.status);
    });
  }
}
