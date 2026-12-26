/*
 * Full browser workflow from a fresh account to a finished video.
 *
 * Needs Playwright with Chromium, FFmpeg, eSpeak NG, and an empty installation:
 *   wanger-academy --database /tmp/empty/w.db web --port 8765
 *   BASE=http://localhost:8765 SHOTS=/tmp/shots node tests/e2e/studio_flow.js
 * Everything is clicked and typed as a person would do it. Nothing is published.
 */
"use strict";
const fs = require("fs");
const { chromium } = require("playwright");
const BASE = process.env.BASE || "http://localhost:8765";
const SHOTS = process.env.SHOTS || "";
const IMAGE = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgSGn4DwADTAH4PmmZUQAAAABJRU5ErkJggg==", "base64");

(async () => {
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: { width: 1360, height: 900 }, acceptDownloads: true });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const problems = [];
  let shot = 0;
  page.on("console", m => { if (m.type() === "error" && !/401|404|409|422/.test(m.text())) problems.push(m.text()); });
  // A project without a template answers 404 by design; any other 404 is a defect.
  page.on("response", r => { if (r.status() === 404 && !r.url().endsWith("/template")) problems.push("404 " + r.url()); });
  page.on("requestfailed", r => { if (!/ERR_ABORTED/.test(r.failure()?.errorText || "")) problems.push(r.url()); });
  page.on("pageerror", error => problems.push("page error: " + error.stack));
  const step = async name => { console.log("·", name); if (SHOTS) await page.screenshot({ path: `${SHOTS}/${String(++shot).padStart(2, "0")}-${name}.png`, fullPage: true }); };
  const idle = async () => { await page.waitForFunction(() => !document.querySelector("#content[aria-busy], [data-do][aria-busy]"), null, { timeout: 90000 }); await page.waitForTimeout(150); };
  const open = async view => { await page.click(`#nav [data-view=${view}]`); await idle(); };
  const act = async (name, extra = "") => { await page.click(`#content [data-do=${name}]${extra}`); await page.waitForTimeout(80); };
  const dialog = async values => {
    for (const [name, value] of Object.entries(values)) {
      const input = page.locator(`#ask [name="${name}"]`);
      if (await input.evaluate(n => n.tagName) === "SELECT") await input.selectOption(value); else await input.fill(value);
    }
    await page.click("#ask [type=submit]");
    await page.waitForFunction(() => !document.querySelector("#ask").open, null, { timeout: 30000 }).catch(async () => { throw Error("dialog refused: " + await page.textContent("#ask [role=alert]")); });
    await idle();
  };
  const expect = async (selector, message) => { if (!await page.locator(selector).count()) throw Error(message); };

  try {
    await page.goto(BASE);
    await page.fill("[name=email]", "owner@example.org");
    await page.fill("[name=password]", "a-long-password-1");
    await page.click("#content form button.primary");
    await page.waitForSelector("#nav button"); await idle();
    await step("home-empty");

    await act("new");
    await page.fill("#project-form [name=title]", "پل‌های معلق چگونه کار می‌کنند؟");
    await page.fill("#project-form [name=topic]", "مهندسی سازه");
    await page.click("#project-form [type=submit]");
    await page.waitForSelector(".steps li.now"); await idle();
    await step("project");

    await open("research");
    await act("addClaim"); await dialog({ statement: "کابل اصلی پل معلق نیروی کششی را به برج‌ها و مهارها منتقل می‌کند." });
    await act("tab", "[data-tab=sources]"); await idle();
    await act("addSource"); await dialog({ title: "Bridge Engineering Handbook", authors: "W. Chen", reliability: "high", rationale: "کتاب مرجع دانشگاهی" });
    await act("tab", "[data-tab=claims]"); await idle();
    await act("evidence"); await dialog({ location: "ص. ۴۲", excerpt: "The main cables carry tension to towers and anchorages." });
    await expect(".pill.ok", "the claim is not shown as supported");
    await step("research");

    await open("planning");
    await act("create"); await dialog({ title: "طرح پل معلق", audience_profile: "دانش‌آموزان دبیرستان", prior_knowledge: "فیزیک پایه", scope_in: "نقش کابل‌ها", scope_out: "محاسبات", target_duration_minutes: "2" });
    await act("objective"); await dialog({ statement: "بیننده مسیر نیرو را توضیح می‌دهد." });
    for (const [title, summary] of [["مقدمه", "معرفی پل معلق"], ["مسیر نیرو", "نقش کابل و برج"]]) { await act("chapter", ":not([data-id])"); await dialog({ title, summary, minutes: "1" }); }
    for (let i = 0; i < 2; i++) { await page.locator("#content [data-do=link]").nth(i).click(); await dialog({}); }
    await act("status"); await idle(); await act("status", "[data-status=approved]"); await idle();
    await step("planning");
    await act("script"); await page.waitForSelector("textarea[data-section]"); await idle();

    const texts = ["پل معلق با کابل‌های فولادی بلند، وزن جاده را نگه می‌دارد. امروز می‌بینیم این کار چگونه انجام می‌شود.", "وزن جاده به آویزها می‌رسد. آویزها کابل اصلی را می‌کشند. کابل، نیرو را به برج‌ها و مهارها منتقل می‌کند."];
    const boxes = page.locator("textarea[data-section]");
    for (let i = 0; i < await boxes.count(); i++) { await boxes.nth(i).fill(texts[i % 2]); await boxes.nth(i).blur(); }
    await page.waitForTimeout(500);
    await act("cite"); await dialog({ locator: "ص. ۴۲" });
    await act("status"); await idle(); await act("status", "[data-status=approved]"); await idle();
    await step("script");
    await act("narrate"); await idle();

    await page.click("#speech button.primary"); await page.waitForSelector("audio", { timeout: 90000 }); await idle();
    await act("clear"); await idle(); await act("confirm"); await idle();
    await act("status"); await idle(); await act("status", "[data-status=approved]"); await idle();
    await expect("[data-do=board]", "narration was not approved");
    await step("narration");

    await open("media");
    await page.check("#own-work");
    await page.setInputFiles("#files", { name: "bridge.png", mimeType: "image/png", buffer: process.env.IMAGE ? fs.readFileSync(process.env.IMAGE) : IMAGE });
    await page.waitForSelector("#library .item"); await idle();
    await act("card"); await dialog({ kind: "steps", title: "مسیر نیرو", lines: "جاده\nآویز\nکابل اصلی\nبرج" });
    await step("media");

    await open("storyboard");
    await act("create"); await dialog({ title: "استوری‌بورد اصلی" });
    await act("generate"); await idle();
    await act("visual"); await page.locator("#ask [name=asset_id]").first().check(); await dialog({});
    if (await page.locator("#content [data-do=cards]").count()) { await act("cards"); await idle(); }
    await expect("[data-do=editor]", "a scene is still without a visual");
    await step("storyboard");
    await act("editor"); await idle();

    await act("import"); await dialog({}); await page.waitForSelector(".clip.visual");
    const clips = () => page.locator(".clip").count(), before = await clips();
    // Seek to the middle of the first picture, split it, then undo and split again.
    const ruler = await page.locator("#ruler").boundingBox(), first = await page.locator(".clip.visual").first().boundingBox();
    await page.mouse.click(first.x + first.width / 2, ruler.y + 10);
    await page.locator(".clip.visual").first().click({ position: { x: 20, y: 20 } });
    await act("split");
    if (await clips() !== before + 1) throw Error("split did not add a clip");
    await page.click("[data-do=undo]");
    if (await clips() !== before) throw Error("undo did not restore the clip");
    await page.locator(".clip.visual").first().click({ position: { x: 20, y: 20 } });
    await act("split");
    await page.selectOption("#inspector [name=motion]", "zoom_in");
    await page.selectOption("#inspector [name=in_type]", "fade");
    await page.click("[data-do=home]"); await act("text");
    await page.fill("#inspector [name=text]", "پل معلق");
    // Drag the title half a second to the right on the timeline.
    const title = await page.locator(".clip.text").last().boundingBox();
    await page.mouse.move(title.x + title.width / 2, title.y + 20); await page.mouse.down();
    await page.mouse.move(title.x + title.width / 2 + 30, title.y + 20, { steps: 5 }); await page.mouse.up();
    const start = Number(await page.inputValue("#inspector [name=start_ms]"));
    if (!(start > 0.2)) throw Error("dragging did not move the title: " + start);
    await page.waitForFunction(() => /ذخیره شد/.test(document.querySelector("#saved").textContent), null, { timeout: 10000 });
    await act("play"); await page.waitForTimeout(1500); await act("play");
    if (!/0:0[1-9]/.test(await page.textContent("#clock"))) throw Error("preview did not play");
    await step("editor");

    await act("export"); await dialog({ quality: "draft" });
    await page.waitForSelector("#see", { timeout: 240000 });
    if (await page.locator("#export-state .note.bad").count()) throw Error(await page.textContent("#export-state"));
    await step("exported");
    await page.click("#see"); await idle();
    const saved = page.waitForEvent("download"); await act("save");
    const file = await (await saved).path();
    if (process.env.OUTPUT) fs.copyFileSync(file, process.env.OUTPUT);
    console.log("video bytes:", fs.statSync(file).size);
    const captions = page.waitForEvent("download"); await act("srt");
    if (!/-->/.test(fs.readFileSync(await (await captions).path(), "utf8"))) throw Error("captions are empty");
    await step("videos");

    await act("repurpose"); await idle();
    await page.selectOption("[data-form=draft] [name=kind]", "description"); await page.click("[data-form=draft] button"); await idle();
    await page.waitForSelector("[data-body]"); await act("approveDraft"); await idle();
    await step("repurpose");
    await page.fill("#clip [name=end]", "4"); await page.click("#clip button.primary"); await page.waitForSelector(".clip.visual");
    await step("clip-editor");

    for (const view of ["publishing", "dashboard", "projects", "guide", "documents", "render", "motion", "studio", "release", "distribution", "analytics", "ai", "team", "templates", "economy", "settings"]) {
      await open(view); await page.waitForTimeout(300);
      if (await page.locator("#content > .panel.empty[role=alert]").count()) problems.push(view + ": " + await page.textContent("#content"));
      await step(view);
    }
    for (const tab of ["calendar", "accounts", "rules"]) { await open("publishing"); await act("tab", `[data-tab=${tab}]`); await idle(); await step("publishing-" + tab); }

    await page.click("#lang"); await idle(); await page.click("#theme");
    for (const view of ["dashboard", "research", "narration", "media", "storyboard", "editor", "economy"]) { await open(view); await step("en-dark-" + view); }
    await page.setViewportSize({ width: 390, height: 800 });
    for (const view of ["dashboard", "research", "storyboard", "publishing", "economy", "settings", "editor"]) {
      await page.click("#menu"); await page.waitForTimeout(250); await open(view); await step("mobile-" + view);
      const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      if (wide > 1) problems.push(`${view} scrolls sideways by ${wide}px on a phone`);
    }
  } catch (error) { problems.push(error.stack); if (SHOTS) await page.screenshot({ path: SHOTS + "/failure.png", fullPage: true }); }
  await browser.close();
  if (problems.length) { console.error("PROBLEMS\n" + [...new Set(problems)].join("\n")); process.exit(1); }
  console.log("full workflow passed");
})();
