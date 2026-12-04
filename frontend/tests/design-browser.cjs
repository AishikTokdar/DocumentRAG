/* Run against the local production preview with FRONTEND_URL set. */
const assert = require("node:assert/strict");
const { chromium, firefox, webkit } = require("playwright");

const origin = process.env.FRONTEND_URL || "http://127.0.0.1:5197";
const routes = [
  ["/", "Interrogate your PDFs.", "index layers"],
  ["/chat", "Document workspace", "PDF stack"],
  ["/api-status", "API status", "API radar"],
  ["/about", "About DocumentRAG", "evidence network"],
  ["/privacy", "Privacy policy", "privacy shield"],
  ["/terms", "Terms and conditions", "document layers"],
  ["/missing-page", "Page not found", "wireframe tunnel"],
];

const displays = [
  [chromium, { width: 1366, height: 768 }, false],
  [chromium, { width: 360, height: 780 }, true],
  [webkit, { width: 390, height: 844 }, true],
  [firefox, { width: 1440, height: 900 }, false],
];

async function pixels(canvas) {
  return canvas.evaluate((node) => node.toDataURL());
}

async function waitForPaint(canvas) {
  await canvas.evaluate((node) => new Promise((resolve, reject) => {
    const deadline = performance.now() + 3000;
    const inspect = () => {
      if (node.width !== 300 || node.height !== 150) resolve();
      else if (performance.now() > deadline) reject(new Error("Scene did not paint"));
      else requestAnimationFrame(inspect);
    };
    inspect();
  }));
}

async function waitForRotation(page, canvas, previous) {
  const element = await canvas.elementHandle();
  await page.waitForFunction(([node, initial]) => node.toDataURL() !== initial, [element, previous]);
  await element.dispose();
}

async function checkHeroLineBreaks(page, viewport) {
  const heading = page.locator("#home-title");
  for (const width of [320, 390, 760, 761, 1024, 1366, 1440, 1536, 1920, 2560]) {
    await page.setViewportSize({ ...viewport, width });
    await page.waitForFunction((expected) => innerWidth === expected, width);
    await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    const lines = await heading.evaluate((node) => {
      const box = node.getBoundingClientRect();
      return Array.from(node.childNodes).filter((child) => child.nodeName !== "BR").map((child) => {
        const range = document.createRange();
        range.selectNodeContents(child);
        const rects = Array.from(range.getClientRects());
        return { text: child.textContent?.trim(), count: rects.length, fits: rects.every((rect) => rect.right <= box.right + 1) };
      });
    });
    assert.deepEqual(lines, [
      { text: "Interrogate", count: 1, fits: true },
      { text: "your PDFs.", count: 1, fits: true },
    ], `Hero heading must fit on its two intended lines at ${width}px`);
  }
  await page.setViewportSize(viewport);
  await page.waitForFunction((expected) => innerWidth === expected, viewport.width);
}

async function checkDisplay(engine, viewport, mobile) {
  const browser = await engine.launch({ headless: true });
  try {
    const page = await browser.newPage({ viewport, isMobile: mobile, hasTouch: mobile, reducedMotion: "reduce" });
    const errors = [];
    const violations = [];
    page.on("pageerror", (error) => errors.push(error.message));
    for (const [path, heading, label] of routes) {
      await page.goto(origin + path);
      const title = page.getByRole("heading", { level: 1 });
      await title.waitFor();
      assert.equal((await title.innerText()).replace(/\s+/g, " ").trim(), heading);
      if (path === "/" && !mobile) await checkHeroLineBreaks(page, viewport);
      const indexable = path !== "/chat" && path !== "/missing-page";
      await page.waitForFunction((expected) => {
        const robots = document.querySelector('meta[name="robots"]')?.getAttribute("content");
        return robots?.startsWith(expected ? "index," : "noindex,");
      }, indexable);
      const viewer = page.getByRole("group", { name: label, exact: true });
      const slider = viewer.getByRole("slider", { name: `Rotate ${label}` });
      const canvas = viewer.locator("canvas");
      for (const theme of ["light", "dark"]) {
        if (!await page.locator("html").evaluate((node, name) => node.classList.contains(name), theme)) {
          await page.getByRole("button", { name: `Switch to ${theme} theme` }).click();
        }
        await page.waitForFunction((name) => document.documentElement.classList.contains(name), theme);
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, `${path} ${theme} width`);
        if (process.env.AXE_PATH && engine === chromium) {
          // Audit the persisted theme in a fresh document after testing the live switch.
          await page.reload();
          await page.waitForFunction((name) => document.documentElement.classList.contains(name), theme);
          await title.waitFor();
          await page.evaluate(() => Promise.all(document.getAnimations().filter((animation) => {
            const timing = animation.effect?.getComputedTiming();
            return timing && Number.isFinite(timing.endTime) && timing.endTime <= 500;
          }).map((animation) => animation.finished.catch(() => {}))));
          await page.addScriptTag({ path: process.env.AXE_PATH });
          const findings = await page.evaluate(async () => {
            const audit = await window.axe.run({ runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] });
            return audit.violations.map(({ id, nodes }) => ({ id, targets: nodes.map(({ target, failureSummary }) => [target, failureSummary]) }));
          });
          if (findings.length) {
            violations.push({ path, theme, findings });
            console.error(JSON.stringify({ path, theme, findings }));
          }
        }
      }
      await canvas.scrollIntoViewIfNeeded();
      await waitForPaint(canvas);
      const start = await pixels(canvas);
      await slider.press("End");
      assert.equal(await slider.inputValue(), "180");
      await waitForRotation(page, canvas, start);
      if (mobile) {
        await slider.scrollIntoViewIfNeeded();
        const bounds = await slider.boundingBox();
        assert.ok(bounds);
        await page.touchscreen.tap(bounds.x + bounds.width * 0.16, bounds.y + bounds.height / 2);
        assert.ok(Number(await slider.inputValue()) < 0, `${path} touch rotation`);
      }
      await viewer.getByRole("button", { name: `Reset ${label} rotation` }).click();
      assert.equal(await slider.inputValue(), "0");
      if (!mobile || engine === chromium) {
        await canvas.scrollIntoViewIfNeeded();
        const bounds = await canvas.boundingBox();
        const x = Math.round(bounds.x + bounds.width * 0.25);
        const y = Math.round(bounds.y + bounds.height * 0.5);
        const distance = Math.round(bounds.width * 0.35);
        if (mobile) {
          const touch = await page.context().newCDPSession(page);
          await touch.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x, y }] });
          await touch.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ x: x + distance, y }] });
          await touch.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
          await touch.detach();
        } else {
          await page.mouse.move(x, y);
          await page.mouse.down();
          await page.mouse.move(x + distance, y, { steps: 5 });
          await page.mouse.up();
        }
        assert.ok(Number(await slider.inputValue()) > 45, `${path} direct scene rotation`);
      }
      if (path === "/") {
        await page.getByRole("button", { name: "Pilot start" }).click();
        assert.match(await page.locator("#retrieval-example").innerText(), /Both plans start the pilot in week one/);
        await page.getByRole("button", { name: "Rollout timing" }).press("Enter");
        assert.match(await page.locator("#retrieval-example").innerText(), /Plan A finishes two weeks before Plan B/);
        const pipeline = page.getByRole("group", { name: "Workflow stages" });
        const detail = page.locator("#pipeline-detail");
        await detail.scrollIntoViewIfNeeded();
        await waitForPaint(detail.locator("canvas"));
        const previous = await pixels(detail.locator("canvas"));
        await pipeline.getByRole("button", { name: "Assembler" }).focus();
        await detail.getByRole("heading", { name: "Attach page citations" }).waitFor();
        await waitForRotation(page, detail.locator("canvas"), previous);
        const extractor = pipeline.getByRole("button", { name: "Extractor" });
        if (mobile) await extractor.tap();
        else await extractor.hover();
        await detail.getByRole("heading", { name: "Retrieve relevant passages" }).waitFor();
        await page.getByRole("button", { name: "Week 6" }).click();
        assert.match(await page.locator("#source-excerpt").innerText(), /week six/i);
      }
    }
    await page.goto(origin + "/privacy#controls");
    await page.locator("#controls").waitFor();
    await page.waitForFunction(() => {
      const top = document.querySelector("#controls")?.getBoundingClientRect().top;
      return top !== undefined && top >= 0 && top < innerHeight / 2;
    });
    await page.waitForSelector('.signal-site-index a[href="#controls"][aria-current="location"]');
    if (mobile) {
      await page.getByRole("button", { name: "Open navigation" }).tap();
      const menu = page.getByRole("navigation", { name: "Mobile navigation" });
      await menu.getByRole("link", { name: "Workspace" }).tap();
      await page.waitForURL("**/chat");
      await menu.waitFor({ state: "hidden" });
    } else {
      await page.goto(origin + "/");
      const footer = page.locator("footer canvas");
      await footer.scrollIntoViewIfNeeded();
      await waitForPaint(footer);
      const still = await pixels(footer);
      await page.evaluate(() => window.scrollBy({ top: -55, behavior: "instant" }));
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      assert.equal(await pixels(footer), still, "Reduced motion must stop footer parallax");
      await page.emulateMedia({ reducedMotion: "no-preference" });
      await waitForRotation(page, footer, still);
      const present = await pixels(footer);
      await page.evaluate(() => window.scrollBy({ top: -55, behavior: "instant" }));
      await waitForRotation(page, footer, present);
      const hero = page.locator(".signal-hero");
      await hero.scrollIntoViewIfNeeded();
      const scene = hero.locator("canvas");
      await waitForPaint(scene);
      await page.waitForTimeout(400);
      const beforeMove = await pixels(scene);
      await hero.hover({ position: { x: viewport.width * .75, y: 90 } });
      await waitForRotation(page, scene, beforeMove);
    }
    await page.route("**/runtime-summary", (route) => route.fulfill({ status: 503, json: { detail: "Test offline state" } }));
    await page.goto(origin + "/api-status");
    await page.getByRole("alert").filter({ hasText: "Test offline state" }).waitFor();
    await page.unroute("**/runtime-summary");
    await page.getByRole("button", { name: "Refresh", exact: true }).click();
    await page.getByRole("alert").filter({ hasText: "Test offline state" }).waitFor({ state: "hidden" });
    await page.getByText("Default model", { exact: true }).waitFor();
    assert.deepEqual(errors, []);
    console.log(`${engine.name()} ${viewport.width}×${viewport.height}: seven routes, both themes, 3D controls, workflow, citations, and navigation passed`);
    return violations;
  } finally {
    await browser.close();
  }
}

async function main() {
  const violations = [];
  for (const display of displays) violations.push(...await checkDisplay(...display));
  const robots = await fetch(origin + "/robots.txt");
  assert.ok(robots.ok);
  assert.match(await robots.text(), /Sitemap: https:\/\/[^\s]+\/sitemap\.xml/);
  const sitemap = await fetch(origin + "/sitemap.xml");
  assert.ok(sitemap.ok);
  assert.equal((await sitemap.text()).match(/<loc>/g)?.length, 5);
  assert.deepEqual(violations, [], JSON.stringify(violations, null, 2));
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
