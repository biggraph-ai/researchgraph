// Optional local browser test of the editing page, with a synthetic paper by default.
// Needs playwright-core. Usage: node tests/editor.cjs [folder for screenshots] [paper.pdf]
const { chromium } = require("playwright-core");
const { execFileSync, spawn } = require("node:child_process");
const { randomBytes } = require("node:crypto");
const assert = require("node:assert");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const PORT = 8799;
const key = randomBytes(32).toString("hex");
const base = `http://127.0.0.1:${PORT}`;
const [shots, given] = process.argv.slice(2);

(async () => {
  const folder = fs.mkdtempSync(path.join(os.tmpdir(), "kgec-editor-"));
  const file = given || path.join(folder, "paper.pdf");
  if (!given)
    execFileSync("python", [
      "-c",
      "import sys; sys.path.insert(0, '.'); from tests.test_editor import paper_pdf; open(sys.argv[1], 'wb').write(paper_pdf())",
      file,
    ]);
  const server = spawn(
    "python",
    ["-m", "kgec.service", "--data", `${folder}/data`, "--port", PORT, "--local-author", "ana"],
    { env: { ...process.env, KGEC_SERVICE_KEY: key }, stdio: ["ignore", "pipe", "inherit"] },
  );
  let browser;
  try {
    const link = await new Promise((resolve, reject) => {
      server.stdout.on("data", (d) => resolve(String(d).match(/http\S+/)[0]));
      server.on("exit", reject);
    });
    for (let n = 0; ; n++) {
      if ((await fetch(`${base}/health`).catch(() => ({}))).ok) break;
      assert(n < 50, "the service did not start");
      await new Promise((r) => setTimeout(r, 100));
    }
    const api = async (name, body) => {
      const reply = await fetch(`${base}/api/${name}`, {
        method: "POST",
        headers: { "X-KGEC-Key": key, "X-User-Id": "ana" },
        body: JSON.stringify(body),
      });
      assert(reply.ok, `${name}: ${await reply.clone().text()}`);
      return reply.json();
    };
    browser = await chromium.launch({
      executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium",
    });
    const page = await browser.newPage({ viewport: { width: 1360, height: 860 } });
    page.setDefaultTimeout(8000);
    const problems = [];
    page.on("pageerror", (e) => problems.push(e.message));
    const press = (name, within = page) =>
      within.getByRole("button", { name, exact: true }).click();
    const state = (text) =>
      page.waitForFunction((t) => document.getElementById("state").textContent.includes(t), text);
    const shot = (name) => shots && page.screenshot({ path: `${shots}/${name}.png` });
    const dialog = page.locator("dialog");
    const area = page.locator("textarea");

    await page.goto(link);
    await page.getByLabel("New paper").fill("Caches");
    await press("Create");
    await page.setInputFiles("#file", file);
    await press("Upload");
    await page.getByText("ran across a page or column").waitFor();
    const { paper } = (await api("paper_list", {})).papers[0];
    const prose = async () =>
      (await api("paper_document", { paper })).paragraphs.filter((p) => p.kind === "prose");
    const block = (p) => page.locator(`[id="${p.paragraph}"]`);
    await shot("1-paper");

    // Edit with feedback beside the paragraph.
    let p = (await prose()).find((x) => x.joined.length);
    await block(p).locator(".edit").click();
    await area.fill(`In 42 runs, ${p.text}`);
    await page.getByText("Numbers changed").waitFor();
    await shot("2-edit");
    await page.keyboard.press("Control+Enter");
    await state("Saved");
    assert((await prose()).some((x) => x.text.startsWith("In 42 runs,")));

    // Split at the cursor, then join again.
    const count = (await prose()).length;
    await block(p).locator(".edit").click();
    await area.evaluate((el) => el.setSelectionRange(11, 11));
    await press("Split at cursor");
    await state("Split");
    assert.equal((await prose()).length, count + 1);
    await block(p).locator(".edit").click();
    await press("Join with a later paragraph");
    await press("Join");
    await state("Joined");
    assert.equal((await prose()).length, count);

    // Pin, change, compare, restore.
    await press("Versions");
    await dialog.getByPlaceholder("First submission").fill("Draft 1");
    await press("Pin", dialog);
    const row = dialog.locator("li", { hasText: "Draft 1" });
    await row.waitFor();
    await press("Close", dialog);
    await block(p).locator(".edit").click();
    await area.fill("Short text.");
    await press("Save");
    await state("Saved");
    await press("Versions");
    await press("Compare", row);
    await dialog.getByText("1 paragraph changed").waitFor();
    await shot("3-compare");
    await press("Back to versions", dialog);
    await press("Restore", row);
    await press("Replace the current text?", row);
    await state("Restored");
    assert((await prose()).some((x) => x.text.startsWith("In 42 runs,")));

    // A suggestion arrives while the author is typing. Nothing typed may be lost.
    const other = (await prose()).at(-1);
    await block(p).locator(".edit").click();
    await area.press("End");
    await page.keyboard.type(" Typed");
    await api("paragraph_suggest", {
      paper,
      paragraph: other.paragraph,
      text: `Better words describe this whole idea. ${other.text}`,
      note: "<img src=x onerror=alert(1)>",
    });
    await page.getByText("1 suggestion to review").waitFor({ state: "attached", timeout: 12000 });
    await page.keyboard.type(" more");
    assert((await area.inputValue()).includes("Typed more"));
    // Someone else saves the same paragraph. Both texts stay available.
    p = (await prose()).find((x) => x.paragraph === p.paragraph);
    await api("paragraph_save", {
      paper,
      paragraph: p.paragraph,
      text: "Saved elsewhere.",
      expected_revision: p.revision,
    });
    await page.getByText("changed somewhere else").waitFor({ timeout: 12000 });
    assert((await area.inputValue()).includes("Typed more"));
    await shot("4-conflict");
    await press("Use the saved text");
    assert.equal(await area.inputValue(), "Saved elsewhere.");
    await press("Cancel");
    await press("Open the first one");
    await press("Accept");
    await state("Saved");
    await block(other).getByText("AI wording").waitFor();
    await block(other).locator(".edit").click();
    await page.getByText("Put these sentences in your own words").waitFor();
    await shot("5-wording");
    await press("Cancel");

    // Export.
    await press("Export");
    await press("Draft an AI-use statement", dialog);
    await dialog.getByText("appears in 1 paragraph").waitFor();
    await press("Create file", dialog);
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      dialog.getByRole("link", { name: /^Download/ }).click(),
    ]);
    assert(download.suggestedFilename().endsWith("author-approved.docx"));
    await press("Close", dialog);

    // A phone, and a service that stops while there is unsaved text.
    await page.setViewportSize({ width: 390, height: 800 });
    await block(p).locator(".edit").click();
    await shot("6-phone");
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await area.fill("Keep me.");
    server.removeAllListeners("exit");
    server.kill();
    await press("Save");
    await page.getByText("Your text is still here").waitFor();
    assert.equal(await area.inputValue(), "Keep me.");
    assert.deepEqual(problems, []);
    console.log("Editing page passed");
  } finally {
    await browser?.close();
    server.removeAllListeners("exit");
    server.kill();
    fs.rmSync(folder, { recursive: true, force: true });
  }
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
