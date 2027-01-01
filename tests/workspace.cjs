// Optional local smoke test using a disposable synthetic project.
const { spawn } = require("node:child_process");
const { createInterface } = require("node:readline");
const { chromium } = require("playwright-core"),
  fs = require("fs"),
  assert = require("assert");
(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH || "/usr/bin/chromium",
  });
  const p = await browser.newPage({ viewport: { width: 1340, height: 865 } });
  p.setDefaultTimeout(4000);
  p.on("pageerror", (e) => console.error(e.message));
  const child = spawn("bash", ["examples/workspace.sh"], {
    stdio: ["ignore", "pipe", "inherit"],
  });
  const lines = createInterface({ input: child.stdout });
  try {
    let url;
    for await (const line of lines) {
      if (line.startsWith("http://127.0.0.1:")) {
        url = line;
        break;
      }
    }
    assert(url, "Synthetic workspace failed to start");
    await p.goto(url);
    const b = (name) => p.getByRole("button", { name, exact: true }),
      click = async (name) => {
        await b(name).click();
        await p.waitForFunction(() => !document.querySelector("main").inert);
      };
    await p.locator("textarea").waitFor();

    await p.setViewportSize({ width: 375, height: 812 });
    assert(
      await p.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await p.setViewportSize({ width: 1340, height: 865 });
    const text =
      "Under dry conditions, Method A used 10% fewer tokens than Method B [7].";
    await p.locator("textarea").fill(text);
    await click("Save revision");
    await click("Pangram");
    await click("Lock saved revision");
    await p.getByText("Local preflight").waitFor();
    await click("Write");
    await click("Submit");
    await click("Assembly");
    await click("Build assembly");
    assert(await b("Compile final").isDisabled());
    await click("Create preview");
    await click("Review paragraph");
    await p.getByLabel("Author ID").fill("Ada");
    await click("Approve as author");
    await p.getByLabel("Specialist ID").fill("Rae");
    await p.getByLabel("Exact quote").fill(text);
    await p
      .getByLabel("Reason for decision")
      .fill("Compared against the dry run table.");
    await p.getByRole("checkbox").check();
    await click("Approve");
    await click("Assembly");
    await click("Compile final");
    const file = p.waitForEvent("download");
    await click("Download manuscript.md");
    assert(fs.readFileSync(await (await file).path(), "utf8").includes(text));
    await p.reload();
    await p.locator("textarea").waitFor();
    assert.equal(await p.locator("textarea").inputValue(), text);
    console.log("E2E passed");
  } finally {
    child.kill("SIGINT");
    await browser.close();
  }
})();
