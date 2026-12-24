(function () {
  const $ = (selector, root = document) => root.querySelector(selector);
  const esc = value => String(value ?? "").replace(/[&<>"']/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  }[char]));
  async function api(url, options = {}) {
    const workspaceId = sessionStorage.getItem("wanger_active_workspace");
    const response = await fetch(url, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...(workspaceId ? { "X-Wanger-Workspace": workspaceId } : {}),
        ...(options.headers || {})
      }
    });
    if (!response.ok) {
      let body = {};
      try { body = await response.json(); } catch {}
      throw new Error(body.detail || ("HTTP " + response.status));
    }
    return response.status === 204 ? null : response.json();
  }
  const msg = (fa, en) => document.documentElement.lang === "fa" ? fa : en;
  const panel = (title, body) => '<section class="panel"><h2>' + esc(title) + '</h2>' + body + '</section>';
  const options = (items, value, label) => items.map(item =>
    '<option value="' + esc(item[value]) + '">' + esc(item[label]) + '</option>'
  ).join("");
  const profiles = {
    "1080p": [1920, 1080], "720p": [1280, 720], "4k": [3840, 2160],
    "vertical": [1080, 1920], "square": [1080, 1080]
  };

  window.renderStudio = async function (host, initialProject) {
    const projects = await api("/api/projects");
    if (!projects.length) {
      host.innerHTML = panel(msg("استودیوی تدوین", "Editing studio"),
        '<div class="empty">' + msg("ابتدا یک پروژه ایجاد کنید.", "Create a project first.") + '</div>');
      return;
    }
    let projectId = initialProject || projects[0].id;
    let board = null;
    let workspace = null;
    let timelines = [];
    let selectedTimeline = "";
    let selectedTrack = "";
    let selectedAudio = "";
    let lastManifest = null;
    let lastOutput = "";
    const fa = document.documentElement.lang === "fa";
    const projectOptions = options(projects, "id", "title");
    host.innerHTML = [
      panel(msg("استودیوی تدوین", "Editing studio"),
        '<div class="studio-toolbar"><label>' + msg("پروژه", "Project") +
        '<select id="studio-project">' + projectOptions + '</select></label>' +
        '<label>' + msg("استوری‌بورد", "Storyboard") + '<select id="studio-board"></select></label>' +
        '<label>' + msg("تایم‌لاین ذخیره‌شده", "Saved timeline") +
        '<select id="studio-timeline"><option value="">' + msg("تایم‌لاین جدید", "New timeline") + '</option></select></label>' +
        '<button id="studio-refresh">' + msg("بازخوانی", "Refresh") + '</button></div>' +
        '<div class="muted">' + msg("ویرایش صحنه، نریشن، زیرنویس و تنظیم خروجی در یک فضای کاری.", "Edit scenes, narration, subtitles and export settings in one workspace.") + '</div>'),
      panel(msg("ویرایش صحنه‌ها", "Scene editor"), '<div id="studio-scenes" class="empty">' + msg("در حال بارگذاری...", "Loading...") + '</div>'),
      panel(msg("نریشن و زیرنویس", "Narration and subtitles"),
        '<label class="studio-edit-track-label">' + msg('ترک برای ویرایش', 'Track to edit') + '<select id="studio-edit-track"></select></label><div id="studio-narration"></div><div class="studio-toolbar">' +
        '<button id="studio-srt">Export SRT</button><button id="studio-vtt">Export WebVTT</button></div>' +
        '<pre id="studio-subtitle-preview" class="studio-subtitle-preview"></pre>'),
      panel(msg("تایم‌لاین و موشن", "Timeline and motion"),
        '<div class="studio-grid"><label>' + msg("حرکت دوربین", "Camera motion") +
        '<select id="studio-camera"><option value="static">Static</option><option value="zoom_in">Zoom in</option><option value="zoom_out">Zoom out</option><option value="pan_left">Pan left</option><option value="pan_right">Pan right</option><option value="pan_up">Pan up</option><option value="pan_down">Pan down</option></select></label>' +
        '<label>Transition<select id="studio-transition"><option value="cut">Cut</option><option value="fade">Fade</option><option value="wipeleft">Wipe left</option><option value="slideright">Slide right</option><option value="smoothleft">Smooth left</option><option value="circleopen">Circle open</option><option value="pixelize">Pixelize</option></select></label>' +
        '<label>' + msg("مدت ترنزیشن (ms)", "Transition duration (ms)") + '<input id="studio-transition-ms" type="number" min="100" max="2000" value="500"></label>' +
        '<label>Effect<select id="studio-effect"><option value="none">None</option><option value="grayscale">Grayscale</option><option value="sepia">Sepia</option><option value="contrast">Contrast</option><option value="vignette">Vignette</option></select></label></div>' +
        '<button id="studio-save-timeline" class="primary">' + msg("ذخیره نسخه جدید تایم‌لاین", "Save new timeline version") + '</button><div id="studio-timeline-detail"></div>'),
      panel(msg("خروجی و کنترل کیفیت", "Export and quality control"),
        '<div class="studio-grid"><label>' + msg("کیفیت خروجی", "Export profile") +
        '<select id="studio-profile"><option value="1080p">Full HD 1080p</option><option value="720p">HD 720p</option><option value="4k">4K UHD</option><option value="vertical">Vertical 9:16</option><option value="square">Square 1:1</option></select></label>' +
        '<label>FPS<select id="studio-fps"><option>24</option><option>25</option><option selected>30</option><option>50</option><option>60</option></select></label>' +
        '<label>' + msg("مسیر فایل خروجی", "Output path") + '<input id="studio-output" value="projects/' + projectId + '/renders/studio-output.mp4" maxlength="500"></label>' +
        '<label>' + msg("ترک نریشن تأییدشده", "Approved narration") + '<select id="studio-track"></select></label>' +
        '<label>' + msg("فایل صوتی تأییدحقوق‌شده", "Rights-cleared audio") + '<select id="studio-audio"></select></label></div>' +
        '<div class="studio-toolbar"><button id="studio-render" class="primary">' + msg("ساخت خروجی و افزودن به صف", "Build export and queue render") + '</button><button id="studio-jobs">' + msg("وضعیت صف", "Refresh queue") + '</button><button id="studio-quality-check">' + msg("بررسی کیفیت فایل", "Inspect output quality") + '</button></div>' +
        '<div id="studio-render-result"></div><div id="studio-jobs-list"></div><div id="studio-quality"></div><div id="studio-preview"></div>')
    ].join("");

    $("#studio-project").value = projectId;

    async function loadProject() {
      projectId = $("#studio-project").value;
      window.selectedProject = projectId;
      workspace = await api("/api/projects/" + projectId + "/workspace");
      const boards = workspace.storyboards || [];
      $("#studio-board").innerHTML = boards.length ? options(boards, "id", "title") : '<option value="">None</option>';
      const allTracks = workspace.narration_tracks || [];
      const tracks = allTracks.filter(item => item.status === "approved");
      $("#studio-edit-track").innerHTML = options(allTracks, "id", "title");
      selectedTrack = allTracks[0]?.id || "";
      if (selectedTrack) $("#studio-edit-track").value = selectedTrack;
      const audio = (workspace.assets || []).filter(item => item.type === "audio" && item.rights_status === "cleared");
      $("#studio-track").innerHTML = options(tracks, "id", "title");
      $("#studio-audio").innerHTML = options(audio, "id", "title");
      selectedAudio = audio[0]?.id || "";
      if (selectedTrack) $("#studio-track").value = selectedTrack;
      if (selectedAudio) $("#studio-audio").value = selectedAudio;
      if (!boards.length) {
        $("#studio-scenes").innerHTML = '<div class="empty">' + msg("این پروژه استوری‌بورد ندارد.", "This project has no storyboard.") + '</div>';
        $("#studio-narration").innerHTML = '<p class="muted">' + msg("ترک تأییدشده‌ای وجود ندارد.", "No approved narration track is available.") + '</p>';
        return;
      }
      await loadBoard();
      await loadTimelines();
      await loadJobs();
    }

    async function loadBoard() {
      const id = $("#studio-board").value;
      if (!id) return;
      board = await api("/api/storyboards/" + id);
      renderScenes();
      await loadNarration();
    }

    function renderScenes() {
      const cards = board.scenes.map(scene =>
        '<article class="studio-scene" data-studio-scene="' + esc(scene.id) + '">' +
        '<div class="studio-scene-head"><strong>' + esc(scene.title) + '</strong><span>' + esc(scene.key) + ' · #' + scene.position + '</span></div>' +
        '<div class="studio-grid"><label>' + msg("عنوان", "Title") + '<input data-field="title" value="' + esc(scene.title) + '" maxlength="300"></label>' +
        '<label>' + msg("نوع نما", "Shot type") + '<input data-field="shot_type" value="' + esc(scene.shot_type) + '" maxlength="100"></label>' +
        '<label>' + msg("ترتیب", "Position") + '<input data-field="position" type="number" min="0" max="10000" value="' + scene.position + '"></label></div>' +
        '<label>' + msg("شرح بصری", "Visual brief") + '<textarea data-field="visual_brief" maxlength="4000">' + esc(scene.visual_brief) + '</textarea></label>' +
        '<div class="studio-grid"><label>' + msg("شرح انیمیشن", "Animation brief") + '<textarea data-field="animation_brief" maxlength="4000">' + esc(scene.animation_brief || "") + '</textarea></label>' +
        '<label>' + msg("راهنمای نریشن", "Narration cue") + '<textarea data-field="narration_cue" maxlength="2000">' + esc(scene.narration_cue || "") + '</textarea></label></div>' +
        '<button data-save-scene="' + esc(scene.id) + '">' + msg("ذخیره صحنه", "Save scene") + '</button></article>'
      ).join("");
      $("#studio-scenes").innerHTML = cards || '<div class="empty">' + msg("صحنه‌ای ثبت نشده است.", "No scenes yet.") + '</div>';
      $("#studio-scenes").querySelectorAll("[data-save-scene]").forEach(button => {
        button.onclick = async () => {
          const card = button.closest("[data-studio-scene]");
          const body = {};
          card.querySelectorAll("[data-field]").forEach(input => {
            const value = input.value;
            body[input.dataset.field] = input.dataset.field === "position" ? Number(value) : value;
          });
          button.disabled = true;
          try {
            await api("/api/storyboards/" + board.id + "/scenes/" + button.dataset.saveScene, {
              method: "PATCH", body: JSON.stringify(body)
            });
            await loadBoard();
          } catch (error) { alert(error.message); button.disabled = false; }
        };
      });
    }

    async function loadNarration() {
      const tracks = workspace.narration_tracks || [];
      if (!tracks.length) {
        $("#studio-narration").innerHTML = '<p class="muted">' + msg("برای ویرایش، ابتدا یک ترک نریشن ایجاد کنید.", "Create a narration track before editing its cues.") + '</p>';
        return;
      }
      selectedTrack = $("#studio-edit-track").value || tracks[0].id;
      $("#studio-edit-track").value = selectedTrack;
      const narration = await api("/api/narration/" + selectedTrack);
      const rows = narration.segments.map(segment =>
        '<article class="studio-cue" data-cue="' + esc(segment.id) + '">' +
        '<div><strong>' + esc(segment.title) + '</strong><p>' + esc(segment.text) + '</p><small>' + esc(segment.timing_source) + '</small></div>' +
        '<div class="studio-grid"><label>Start (ms)<input data-cue-start type="number" min="0" value="' + segment.start_ms + '"></label>' +
        '<label>End (ms)<input data-cue-end type="number" min="1" value="' + segment.end_ms + '"></label></div>' +
        '<button data-save-cue="' + esc(segment.id) + '">' + msg("ذخیره زمان‌بندی", "Save timing") + '</button></article>'
      ).join("");
      const editable = narration.status !== "approved";
      $("#studio-narration").innerHTML = '<p class="muted">' + msg("ترک", "Track") + ': ' + esc(narration.title) + ' · ' + esc(narration.status) + '</p>' + (editable ? (narration.status === "draft" ? '<button id="studio-track-review">Submit for review</button>' : '<button id="studio-track-approve">Approve after review</button>') : '<p class="muted">' + msg("ترک تأییدشده تغییرناپذیر است؛ برای اصلاح زمان‌بندی یک ترک پیش‌نویس بسازید.", "Approved tracks are immutable. Edit a draft track and re-approve it.") + '</p>') + rows;
      $("#studio-narration").querySelectorAll("[data-save-cue]").forEach(button => {
        button.disabled = narration.status === "approved";
        button.onclick = async () => {
          const row = button.closest("[data-cue]");
          try {
            await api("/api/narration/" + selectedTrack + "/segments/" + button.dataset.saveCue + "/timing", {
              method: "PATCH",
              body: JSON.stringify({
                start_ms: Number($("[data-cue-start]", row).value),
                end_ms: Number($("[data-cue-end]", row).value),
                note: "Edited in the Wanger editing studio"
              })
            });
            await loadNarration();
          } catch (error) { alert(error.message); }
        };
      });
    }

    $("#studio-narration").addEventListener("click", async event => {
      const review = event.target.closest("#studio-track-review");
      const approve = event.target.closest("#studio-track-approve");
      const status = review ? "in_review" : approve ? "approved" : null;
      if (!status || !selectedTrack) return;
      try {
        await api("/api/narration/" + selectedTrack + "/status", {
          method: "PATCH", body: JSON.stringify({ status, note: "Reviewed in editing studio" })
        });
        await loadProject();
      } catch (error) { alert(error.message); }
    });

    async function loadTimelines() {
      const result = await api("/api/projects/" + projectId + "/motion-timelines");
      timelines = result.timelines || [];
      $("#studio-timeline").innerHTML = '<option value="">' + msg("تایم‌لاین جدید", "New timeline") + '</option>' +
        timelines.map(item => '<option value="' + esc(item.id) + '">' + esc(item.id.slice(0, 8)) + ' · ' + item.scene_count + ' scenes</option>').join("");
    }

    async function loadJobs() {
      const result = await api("/api/render/jobs");
      $("#studio-jobs-list").innerHTML = '<h3>' + msg("کارهای اخیر رندر", "Recent render jobs") + '</h3>' +
        (result.jobs || []).map(job =>
          '<article class="project"><div><strong>' + esc(job.status) + '</strong><div class="muted">' + esc(job.job_id) + ' · ' + esc(job.attempts) + '/' + esc(job.max_attempts) + '</div>' +
          (job.last_error ? '<p role="alert">' + esc(job.last_error) + '</p>' : '') + '</div></article>'
        ).join("") || '<p class="muted">' + msg("صف خالی است.", "Queue is empty.") + '</p>';
    }

    $("#studio-board").onchange = async () => { await loadBoard(); await loadTimelines(); };
    $("#studio-project").onchange = loadProject;
    $("#studio-edit-track").onchange = loadNarration;
    $("#studio-refresh").onclick = loadProject;
    $("#studio-jobs").onclick = loadJobs;

    $("#studio-srt").onclick = async () => {
      if (!selectedTrack) return;
      try {
        const result = await api("/api/narration/" + selectedTrack + "/subtitles?format=srt");
        $("#studio-subtitle-preview").textContent = result.content;
      } catch (error) { alert(error.message); }
    };
    $("#studio-vtt").onclick = async () => {
      if (!selectedTrack) return;
      try {
        const result = await api("/api/narration/" + selectedTrack + "/subtitles?format=vtt");
        $("#studio-subtitle-preview").textContent = result.content;
      } catch (error) { alert(error.message); }
    };

    $("#studio-timeline").onchange = async () => {
      selectedTimeline = $("#studio-timeline").value;
      if (!selectedTimeline) { $("#studio-timeline-detail").textContent = ""; return; }
      try {
        const item = await api("/api/projects/" + projectId + "/motion-timelines/" + selectedTimeline);
        $("#studio-timeline-detail").innerHTML = '<pre class="studio-subtitle-preview">' + esc(JSON.stringify(item, null, 2)) + '</pre>';
      } catch (error) { alert(error.message); }
    };
    $("#studio-save-timeline").onclick = async () => {
      if (!board) return;
      const body = {
        storyboard_id: board.id,
        camera_motion: $("#studio-camera").value,
        transition: $("#studio-transition").value,
        transition_ms: Number($("#studio-transition-ms").value),
        effect: $("#studio-effect").value,
        scene_settings: {}
      };
      try {
        const result = await api("/api/projects/" + projectId + "/motion-timelines", {
          method: "POST", body: JSON.stringify(body)
        });
        selectedTimeline = result.timeline_id;
        await loadTimelines();
        $("#studio-timeline").value = selectedTimeline;
        $("#studio-timeline").dispatchEvent(new Event("change"));
      } catch (error) { alert(error.message); }
    };

    $("#studio-render").onclick = async () => {
      const trackId = $("#studio-track").value;
      const audioId = $("#studio-audio").value;
      if (!board || !trackId || !audioId) {
        alert(msg("استوری‌بورد، نریشن تأییدشده و فایل صوتی دارای حقوق تأییدشده لازم است.", "A storyboard, approved narration and rights-cleared audio asset are required."));
        return;
      }
      const [width, height] = profiles[$("#studio-profile").value];
      const outputPath = $("#studio-output").value.trim();
      if (!outputPath || !outputPath.toLowerCase().endsWith(".mp4")) {
        alert(msg("مسیر خروجی باید به mp4 ختم شود.", "Output path must end in .mp4."));
        return;
      }
      const button = $("#studio-render");
      button.disabled = true;
      try {
        const manifest = await api("/api/projects/" + projectId + "/render-manifests", {
          method: "POST",
          body: JSON.stringify({
            storyboard_id: board.id, narration_track_id: trackId, audio_asset_id: audioId,
            motion_timeline_id: selectedTimeline || null, output_path: outputPath,
            width, height, fps: Number($("#studio-fps").value)
          })
        });
        lastManifest = manifest;
        lastOutput = outputPath;
        const job = await api("/api/render/jobs", {
          method: "POST",
          body: JSON.stringify({ manifest_path: manifest.manifest_path, idempotency_key: manifest.manifest_sha256 })
        });
        $("#studio-render-result").innerHTML = '<p role="status">' + msg("به صف افزوده شد", "Queued") + ': ' + esc(job.job_id) + ' · ' + esc(manifest.duration_ms) + ' ms</p>';
        await loadJobs();
      } catch (error) {
        $("#studio-render-result").innerHTML = '<p role="alert">' + esc(error.message) + '</p>';
      } finally { button.disabled = false; }
    };

    $("#studio-quality-check").onclick = async () => {
      if (!lastOutput) {
        alert(msg("ابتدا یک خروجی در همین نشست بسازید.", "Create an export in this studio session first."));
        return;
      }
      try {
        const result = await api("/api/render/quality/" + lastOutput.split("/").map(encodeURIComponent).join("/") +
          (lastManifest ? "?expected_duration_ms=" + lastManifest.duration_ms : ""));
        $("#studio-quality").innerHTML = '<h3>' + msg("گزارش کنترل کیفیت", "Quality report") + '</h3><p>' +
          (result.passed ? msg("بررسی‌ها موفق بود.", "Checks passed.") : msg("برخی بررسی‌ها ناموفق یا ناقص‌اند.", "Some checks failed or are incomplete.")) +
          '</p><ul>' + result.checks.map(item => '<li>' + (item.passed ? "✓ " : "⚠ ") + esc(item.code) + ': ' + esc(item.detail) + '</li>').join("") + '</ul>' +
          (result.limitations || []).map(item => '<p class="muted">' + esc(item) + '</p>').join("");
        const playable = result.checks.some(item => item.code === "non_empty" && item.passed) &&
          result.checks.some(item => item.code === "mp4_signature" && item.passed);
        if (playable) {
          const url = "/api/render/preview/" + lastOutput.split("/").map(encodeURIComponent).join("/");
          $("#studio-preview").innerHTML = '<h3>' + msg("پیش‌نمایش ویدئو", "Video preview") + '</h3><video controls preload="metadata" playsinline class="studio-video" src="' + url + '"></video>';
        }
      } catch (error) { $("#studio-quality").textContent = error.message; }
    };
    await loadProject();
  };
})();
