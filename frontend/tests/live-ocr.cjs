const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require("playwright");
const { execFileSync } = require("node:child_process");

async function main() {
  const origin = new URL(process.env.FRONTEND_URL || "http://127.0.0.1:5173");
  assert.ok(["localhost", "127.0.0.1"].includes(origin.hostname));
  const buffer = execFileSync(process.env.PYTHON || "python", ["-c", [
    "from pypdf import PdfWriter",
    "import sys",
    "writer = PdfWriter()",
    "writer.append('cedar-mixed.pdf', pages=[0])",
    "writer.append('cedar-layout.pdf')",
    "writer.write(sys.stdout.buffer)",
  ].join("\n")], { cwd: path.resolve(__dirname, "../../backend/tests/fixtures") });
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage({viewport: {width:1440,height:1000}});
    await page.goto(new URL("/chat", origin).href);
    const wait = suffix => page.waitForResponse(r => r.url().endsWith(suffix) &&
      r.request().method() === "POST", {timeout: 185000});
    const uploaded = wait("/upload");
    await page.locator('input[type=file]').setInputFiles({ name:"cedar-live.pdf", mimeType:"application/pdf", buffer });
    const response = await uploaded;
    assert.equal(response.status(), 200);
    assert.equal((await response.json()).files[0].readable_pages, 2);
    const preferences = page.getByText("Answer preferences", {exact:true});
    await preferences.click();
    await page.getByLabel("Model", {exact:true}).selectOption(process.env.LIVE_MODEL || "openai/gpt-oss-120b");
    await page.getByLabel("Include Citation Sources", {exact:true}).check();
    await preferences.click();
    const cases = [
      ["How many crates does the warehouse store? Cite the page.", [/275/], [[2,/275 crates/]]],
      ["What are the capacity and reserved values for Paris in the depot table? Cite the page.",
        [/capacity.{0,45}2,?700/i,/reserved.{0,45}145/i], [[2,/Paris.*2700.*145/]]],
      ["Who is the Cedar project manager and how many crates does the warehouse store? Cite the page for each fact separately.",
        [/Alice/i,/275/], [[1,/Alice/],[2,/275 crates/]]],
    ];
    for (const [query, facts, sources] of cases) {
      const stream = wait("/ask/stream");
      const box = page.locator("textarea");
      await box.fill(query);
      await box.press("Enter");
      assert.equal((await stream).status(), 200);
      await page.getByRole("button",{name:"Stop",exact:true}).waitFor({state:"hidden",timeout:180000});
      const answer = page.locator(".answer-content").last();
      await answer.waitFor();
      const text = (await answer.innerText()).replace(/\s+/g," ");
      for (const fact of facts) assert.match(text, fact);
      for (const [number, evidence] of sources) {
        const citation = answer.locator(".answer-citation").filter({hasText:"cedar-live.pdf - Page "+number}).first();
        await citation.hover({timeout:5000});
        const preview = page.getByRole("tooltip").last();
        await preview.waitFor({timeout:5000});
        const excerpt = await preview.textContent();
        assert.match(excerpt, evidence);
        await page.keyboard.press("Escape");
        await preview.waitFor({state:"hidden",timeout:5000});
      }
    }
  } finally { await browser.close(); }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
