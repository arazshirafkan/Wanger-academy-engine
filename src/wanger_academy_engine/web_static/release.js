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
        ...(workspaceId ? { "X-Wanger-Workspace": workspaceId } : {})
      }
    });
    if (!response.ok) {
      let body = {};
      try { body = await response.json(); } catch {}
      throw new Error(typeof body.detail === "string" ? body.detail : "HTTP " + response.status);
    }
    return response.json();
  }
  const msg = (fa, en) => document.documentElement.lang === "fa" ? fa : en;
  const panel = (title, body) => '<section class="panel"><h2>' + esc(title) + '</h2>' + body + '</section>';
  const empty = text => '<p class="empty">' + esc(text) + '</p>';
  const alertBox = error => '<p role="alert">' + esc(error.message) + '</p>';
  const option = (value, label) => '<option value="' + esc(value) + '">' + esc(label) + '</option>';
  const number = value => value === null || value === undefined ? "—" :
    Number(value).toLocaleString(undefined, { maximumFractionDigits: 2 });

  // Shared project picker; each view reloads its own body for the chosen project.
  async function withProject(host, initialProject, title, load) {
    const projects = await api("/api/projects");
    if (!projects.length) {
      host.innerHTML = panel(title, empty(msg("ابتدا یک پروژه ایجاد کنید.", "Create a project first.")));
      return;
    }
    host.innerHTML = panel(title, '<label>' + msg("پروژه", "Project") + '<select id="view-project">' +
      projects.map(item => option(item.id, item.title)).join("") + '</select></label><div id="view-body"></div>');
    const picker = $("#view-project", host);
    if (projects.some(item => item.id === initialProject)) picker.value = initialProject;
    const body = $("#view-body", host);
    const refresh = async () => {
      try { await load(body, picker.value, refresh); } catch (error) { body.innerHTML = alertBox(error); }
    };
    picker.onchange = refresh;
    await refresh();
  }

  window.renderRelease = (host, initialProject) => withProject(host, initialProject,
    msg("بسته‌های انتشار یوتیوب", "YouTube release packages"), async (body, projectId, refresh) => {
      const base = "/api/projects/" + projectId;
      const [state, workspace] = await Promise.all([api(base + "/releases"), api(base + "/workspace")]);
      const images = workspace.assets.filter(item => item.type === "image" && item.rights_status === "cleared");
      body.innerHTML = '<p class="muted">' + msg(
        "بسته‌ها آفلاین ساخته می‌شوند و همیشه خصوصی‌اند. آپلود واقعی فقط با دستور CLI و تأیید صریح انجام می‌شود.",
        "Packages are built offline and are always private. Live upload happens only through the CLI with explicit approval.") +
        '</p><h3>' + msg("بسته جدید", "New package") + '</h3>' + (state.renders.length ?
        '<form id="release-form" class="form-grid"><label>' + msg("ویدئوی رندرشده", "Rendered video") +
        '<select name="manifest_id">' + state.renders.map(item => option(item.id, item.video_path)).join("") + '</select></label><label>' +
        msg("زبان", "Language") + '<select name="language">' + option("fa", "فارسی") + option("en", "English") + '</select></label><label class="wide">' +
        msg("عنوان", "Title") + '<input name="title" required maxlength="100"></label><label class="wide">' +
        msg("توضیحات", "Description") + '<textarea name="description" rows="5" maxlength="5000"></textarea></label><label>' +
        msg("برچسب‌ها (با کاما)", "Tags (comma separated)") + '<input name="tags" maxlength="500"></label><label>' +
        msg("تصویر بندانگشتی", "Thumbnail") + '<select name="thumbnail">' + option("", msg("بدون تصویر", "None")) +
        images.map(item => option(item.id, item.title)).join("") + '</select></label><button class="primary">' +
        msg("ساخت بسته بازبینی", "Build review package") + '</button></form>' :
        empty(msg("هنوز ویدئوی رندرشده‌ای برای این پروژه وجود ندارد.", "This project has no finished render yet."))) +
        '<h3>' + msg("بسته‌ها", "Packages") + '</h3>' + (state.releases.length ? '<div class="project-list">' +
        state.releases.map(item => '<article class="project"><div><strong>' + esc(item.title) + '</strong><p class="muted">' +
        esc(item.files.join(" · ")) + '</p></div><button data-release="' + esc(item.id) + '">' +
        msg("بررسی و وضعیت آپلود", "Verify and upload status") + '</button></article>').join("") + '</div>' :
        empty(msg("بسته‌ای ساخته نشده است.", "No packages yet."))) + '<div id="release-detail" role="status"></div>';
      const detail = $("#release-detail", body);
      const show = item => {
        const command = 'wanger-academy youtube upload start "' + item.package_path +
          '" --state-db "' + item.state_database + '" --client-secrets CLIENT_SECRET.json --visibility private --approve';
        detail.innerHTML = panel(item.metadata ? item.metadata.title : item.id,
          '<p>' + (item.verified ? "✓ " + msg("همه فایل‌ها با مانیفست مطابق‌اند.", "All files match the manifest.") :
          "⚠ " + item.findings.map(esc).join("<br>")) + '</p><p>' + msg("وضعیت آپلود", "Upload status") + ': ' +
          esc(item.upload.status) + (item.upload.video_id ? ' · ' + esc(item.upload.video_id) : "") +
          (item.upload.scheduled_at ? ' · ' + esc(item.upload.scheduled_at) : "") + '</p><p>' +
          msg("پس از بازبینی REVIEW.md برای آپلود اجرا کنید:", "After completing REVIEW.md, upload with:") +
          '</p><pre dir="ltr">' + esc(command) + '</pre>');
      };
      const form = $("#release-form", body);
      if (form) form.onsubmit = async event => {
        event.preventDefault();
        const data = new FormData(form);
        const button = $("button", form);
        button.disabled = true;
        try {
          const created = await api(base + "/releases", {
            method: "POST",
            body: JSON.stringify({
              manifest_id: data.get("manifest_id"), title: data.get("title"),
              description: data.get("description"), language: data.get("language"),
              tags: data.get("tags").split(/[,،]/).map(tag => tag.trim()).filter(Boolean),
              thumbnail_asset_id: data.get("thumbnail") || null
            })
          });
          await refresh();
          const refreshed = $("#release-detail", body);
          if (refreshed) refreshed.scrollIntoView({ block: "nearest" });
          body.querySelector('[data-release="' + created.id + '"]').click();
        } catch (error) {
          detail.innerHTML = alertBox(error);
          button.disabled = false;
        }
      };
      body.querySelectorAll("[data-release]").forEach(button => button.onclick = async () => {
        try { show(await api(base + "/releases/" + button.dataset.release)); } catch (error) { detail.innerHTML = alertBox(error); }
      });
    });

  window.renderAnalytics = (host, initialProject) => withProject(host, initialProject,
    msg("گزارش‌ها و تحلیل یوتیوب", "YouTube reports and analytics"), async (body, projectId, refresh) => {
      const base = "/api/projects/" + projectId + "/analytics";
      const state = await api(base);
      const label = item => item.period_start + " → " + item.period_end + " · " +
        (item.video_id || msg("چند ویدئو", "multiple videos"));
      const choices = state.reports.map(item => option(item.report_id, label(item))).join("");
      body.innerHTML = '<h3>' + msg("ورود فایل CSV روزانه", "Import daily CSV") +
        '</h3><form id="analytics-import" class="form-grid"><label>' + msg("شناسه کانال", "Channel ID") +
        '<input name="channel_id" required maxlength="128"></label><label>' + msg("از تاریخ", "Start date") +
        '<input name="start_date" type="date" required></label><label>' + msg("تا تاریخ", "End date") +
        '<input name="end_date" type="date" required></label><label>CSV<input name="file" type="file" accept=".csv,text/csv" required></label><button class="primary">' +
        msg("ثبت گزارش", "Import report") + '</button></form><div id="analytics-error"></div><h3>' +
        msg("گزارش‌های عملکرد", "Performance reports") + '</h3>' + (state.reports.length ? '<div class="project-list">' +
        state.reports.map(item => '<article class="project"><div><strong>' + esc(label(item)) + '</strong><p class="muted">' +
        esc(item.source) + ' · ' + item.row_count + ' ' + msg("ردیف", "rows") + '</p></div><button data-report="' + esc(item.report_id) + '">' +
        msg("مشاهده", "Open") + '</button></article>').join("") + '</div>' : empty(msg("گزارشی ثبت نشده است.", "No reports yet."))) +
        (state.reports.length > 1 ? '<h3>' + msg("مقایسه دو دوره", "Compare two periods") +
        '</h3><form id="analytics-compare" class="form-grid"><label>' + msg("دوره قدیمی‌تر", "Earlier period") + '<select name="earlier">' + choices +
        '</select></label><label>' + msg("دوره جدیدتر", "Later period") + '<select name="later">' + choices +
        '</select></label><button class="primary">' + msg("مقایسه", "Compare") + '</button></form>' : "") +
        (state.audience_reports.length ? '<h3>' + msg("مخاطب و منابع ترافیک", "Audience and traffic sources") + '</h3><div class="project-list">' +
        state.audience_reports.map(item => '<article class="project"><div><strong>' + esc(label(item)) + '</strong><p class="muted">' + esc(item.kind) +
        '</p></div><button data-audience="' + esc(item.report_id) + '">' + msg("مشاهده", "Open") + '</button></article>').join("") + '</div>' : "") +
        '<div id="analytics-detail" role="status"></div><p class="muted">' + msg(
        "داده‌ها توصیفی و همراه با تأخیرند و علت را اثبات نمی‌کنند. دریافت مستقیم از یوتیوب با دستور analytics fetch در CLI انجام می‌شود.",
        "Data is delayed and descriptive; it does not prove causes. Fetch directly from YouTube with the CLI analytics fetch command.") + '</p>';
      const detail = $("#analytics-detail", body);
      const table = (heads, rows) => '<table class="table"><thead><tr>' + heads.map(head => '<th>' + esc(head) + '</th>').join("") +
        '</tr></thead><tbody>' + rows.map(row => '<tr>' + row.map(cell => '<td>' + esc(cell) + '</td>').join("") + '</tr>').join("") + '</tbody></table>';
      const notes = items => '<ul>' + items.map(item => '<li>' + esc(item) + '</li>').join("") + '</ul>';
      const open = async (url, view) => {
        try { detail.innerHTML = view(await api(url)); detail.scrollIntoView({ block: "nearest" }); }
        catch (error) { detail.innerHTML = alertBox(error); }
      };
      const metric = msg("شاخص", "Metric");
      body.querySelectorAll("[data-report]").forEach(button => button.onclick = () =>
        open(base + "/" + button.dataset.report, data => panel(label(data.report),
          '<p class="muted">' + msg("پوشش واقعی داده", "Returned data") + ': ' + esc(data.report.coverage_start) + ' → ' + esc(data.report.coverage_end) + '</p>' +
          table([metric, msg("مقدار", "Value")], Object.entries(data.summary.metrics).map(([name, value]) => [name, number(value)])))));
      body.querySelectorAll("[data-audience]").forEach(button => button.onclick = () =>
        open(base + "/audience/" + button.dataset.audience, data => panel(data.kind,
          table(data.headers, data.rows.map(row => data.headers.map(head => typeof row[head] === "number" ? number(row[head]) : row[head]))) +
          notes(data.recommendations))));
      const compare = $("#analytics-compare", body);
      if (compare) {
        compare.elements.earlier.selectedIndex = 1;
        compare.onsubmit = event => {
          event.preventDefault();
          open(base + "/compare?earlier=" + compare.elements.earlier.value + "&later=" + compare.elements.later.value, data =>
            panel(msg("مقایسه دوره‌ها", "Period comparison"), table(
              [metric, msg("قبل", "Earlier"), msg("بعد", "Later"), msg("تغییر", "Change")],
              Object.entries(data.deltas).filter(([, item]) => item).map(([name, item]) => [name, number(item.earlier), number(item.later),
                item.percentage_change === null ? number(item.absolute_change) : number(item.percentage_change) + "%"])) +
              notes([...data.coverage_warnings, ...data.recommendations])));
        };
      }
      $("#analytics-import", body).onsubmit = async event => {
        event.preventDefault();
        const data = new FormData(event.target);
        try {
          await api(base + "/import", {
            method: "POST",
            body: JSON.stringify({
              channel_id: data.get("channel_id"), start_date: data.get("start_date"),
              end_date: data.get("end_date"), csv_text: await data.get("file").text()
            })
          });
          await refresh();
        } catch (error) { $("#analytics-error", body).innerHTML = alertBox(error); }
      };
    });
})();
