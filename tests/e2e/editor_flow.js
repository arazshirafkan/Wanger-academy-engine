/*
 * Editor checks on the installation that studio_flow.js left behind:
 * trimming, splitting, history, saving, a lost connection, recovery after a
 * closed tab, older versions, and two tabs. Everything is done with the mouse
 * and keyboard; the saved document is then read from the server.
 */
"use strict";
const { chromium } = require("playwright");
const TITLE = "Editor check " + Date.now();
const BASE = process.env.BASE || "http://localhost:8765";

(async () => {
  const browser = await chromium.launch();
  const context = await browser.newContext({ viewport: { width: 1360, height: 900 } });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const problems = [];
  page.on("pageerror", error => problems.push("page error: " + error.stack));
  const check = (ok, message) => { if (!ok) throw Error(message); console.log("·", message); };
  const idle = async () => { await page.waitForFunction(() => !document.querySelector("#content[aria-busy], [data-do][aria-busy]"), null, { timeout: 30000 }); };
  const saved = () => page.waitForFunction(() => /ذخیره شد/.test(document.querySelector("#saved").textContent), null, { timeout: 15000 });
  const count = () => page.locator(".clip").count();
  const seconds = async name => Number(await page.inputValue(`#inspector [name=${name}]`));
  const drag = async (selector, dx) => {
    const box = await page.locator(selector).boundingBox(), x = box.x + box.width / 2, y = box.y + box.height / 2;
    await page.mouse.move(x, y); await page.mouse.down(); await page.mouse.move(x + dx, y, { steps: 6 }); await page.mouse.up();
  };
  const server = () => page.evaluate(async TITLE => { const list = await api(P() + "/timelines"); return api(`${P()}/timelines/${list.timelines.find(x => x.title === TITLE).id}`); }, TITLE);
  const openEdit = async () => {
    await page.click("#nav [data-view=editor]"); await idle();
    if (await page.locator("#timeline").count()) { await page.click("#content [data-do=back]"); await idle(); }
    await page.locator("#content .project", { hasText: TITLE }).locator("[data-do=open]").click();
    await page.waitForSelector("#timeline");
  };

  try {
    await page.goto(BASE);
    await page.fill("[name=email]", "owner@example.org");
    await page.fill("[name=password]", "a-long-password-1");
    await page.click("#content form button.primary");
    await page.waitForSelector("#nav button"); await idle();
    await page.click("#nav [data-view=editor]"); await idle();
    if (await page.locator("#timeline").count()) { await page.click("#content [data-do=back]"); await idle(); }
    await page.click("#content [data-do=blank]");
    await page.fill("#ask [name=title]", TITLE); await page.click("#ask [type=submit]");
    await page.waitForSelector("#timeline"); await idle();

    await page.locator(".bin [data-asset]:not([disabled])").first().click();
    check(await count() === 1, "a media file is added with one click");
    const kind = await page.locator(".clip").first().getAttribute("class");
    await page.locator(".bin [data-asset]:not([disabled])").first().dragTo(page.locator("#lanes"), { targetPosition: { x: 400, y: 60 } });
    check(await count() === 2, "a media file can be dropped onto the timeline");
    await page.keyboard.press("Delete");
    check(await count() === 1, "Delete removes the selected clip");
    await page.locator(".clip").first().click();
    await page.locator("#zoom").fill("-4.5");
    const length = await seconds("duration_ms");
    await drag(".clip .edge.r", -80);
    const trimmed = await seconds("duration_ms");
    check(trimmed < length - 0.2, `trimming the end shortens the clip (${length} → ${trimmed})`);
    const start = await seconds("start_ms");
    await drag(".clip .edge.l", 40);
    check(await seconds("start_ms") > start && await seconds("duration_ms") < trimmed, "trimming the start keeps the end in place");

    await page.keyboard.press("Control+z"); await page.keyboard.press("Control+z");
    await page.locator(".clip").first().click();
    check(Math.abs(await seconds("duration_ms") - length) < 0.02, "undo restores both trims");
    // A Persian keyboard sends another letter for the same physical key.
    await page.evaluate(() => document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "غ", code: "KeyY", ctrlKey: true, bubbles: true })));
    await page.click("[data-do=redo]");
    await page.locator(".clip").first().click();
    check(await seconds("duration_ms") < length - 0.2, "redo repeats the trims");

    await page.click("[data-do=home]"); await page.click("[data-do=cue]");
    await page.fill("#inspector [name=text]", "زیرنویس نمونه");
    await page.click("[data-do=text]");
    await saved();
    let stored = await server();
    const cues = stored.document.tracks.filter(x => x.kind === "subtitle").flatMap(x => x.clips);
    check(cues.length === 1 && cues[0].text === "زیرنویس نمونه", "the subtitle is saved on the server without pressing a button");

    await context.setOffline(true);
    const before = await count();
    await page.click("[data-do=copy]");
    await page.waitForFunction(() => document.querySelector("#saved.bad"), null, { timeout: 15000 });
    check(true, "a lost connection is shown");
    await context.setOffline(false);
    await saved();
    stored = await server();
    check(stored.document.tracks.flatMap(x => x.clips).length === before + 1, "the edit is saved by itself when the connection returns");

    await page.route("**/timelines/*", route => route.request().method() === "PUT" ? route.abort() : route.continue());
    await page.click("[data-do=copy]"); await page.waitForFunction(() => document.querySelector("#saved.bad"));
    page.on("dialog", dialog => dialog.accept().catch(() => {}));
    await page.reload(); await page.unroute("**/timelines/*"); await idle();
    await openEdit();
    await page.waitForFunction(() => document.querySelector("#ask").open);
    await page.click("#ask [type=submit]"); await saved();
    for (let i = 0; i < 40 && stored.document.tracks.flatMap(x => x.clips).length !== before + 2; i++) { await page.waitForTimeout(250); stored = await server(); }
    check(stored.document.tracks.flatMap(x => x.clips).length === before + 2, "an edit from a closed tab is recovered");

    const other = await context.newPage();
    await other.goto(BASE); await other.waitForSelector("#nav button");
    const version = (await server()).version;
    await other.evaluate(async TITLE => { const list = await api(P() + "/timelines"), id = list.timelines.find(x => x.title === TITLE).id, item = await api(`${P()}/timelines/${id}`); await send("PUT", `${P()}/timelines/${id}`, { expected_version: item.version, document: { ...item.document, background: "#123456" }, title: item.title }); }, TITLE);
    await page.click("[data-do=text]");
    await page.waitForFunction(() => document.querySelector("#saved.bad"), null, { timeout: 15000 });
    check((await server()).version === version + 1, "a second tab cannot silently overwrite newer work");
    if (problems.length) throw Error(problems.join("\n"));
    console.log("editor workflow passed", kind);
  } catch (error) {
    console.log("PROBLEMS\n" + error.stack + "\n" + problems.join("\n"));
    if (process.env.SHOTS) await page.screenshot({ path: process.env.SHOTS + "/editor-problem.png", fullPage: true });
    process.exitCode = 1;
  } finally { await browser.close(); }
})();
