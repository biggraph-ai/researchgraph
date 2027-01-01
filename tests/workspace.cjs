// Optional local smoke test using a disposable synthetic project.
const { spawn, execFileSync } = require("node:child_process");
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
  const secure = !process.argv.includes("--demo-only");
  const args = ["examples/workspace.sh"];
  const secret = () => require("node:crypto").randomBytes(24).toString("hex");
  const passwords = { Ada: secret(), Rae: secret() };
  let folder, vault;
  if (secure) {
    fs.mkdirSync("runs", { recursive: true });
    folder = fs.mkdtempSync("runs/auth-browser-");
    vault = folder + "/accounts.json";
    execFileSync(
      "python",
      [
        "-c",
        "import sys,json;from kgec.access import create; d=json.load(sys.stdin);create(sys.argv[1],'Ada',d['Ada'],'Rae',d['Rae'])",
        vault,
      ],
      { input: JSON.stringify(passwords) },
    );
  }
  let child;
  async function launch(command, args) {
    child = spawn(command, args, { stdio: ["ignore", "pipe", "inherit"] });
    const lines = createInterface({ input: child.stdout });
    for await (const line of lines) {
      if (line.startsWith("http://127.0.0.1:")) {
        await p.goto(line);
        return;
      }
    }
    throw Error("Synthetic workspace failed to start");
  }
  try {
    const b = (name) => p.getByRole("button", { name, exact: true }),
      click = async (name) => {
        await b(name).click();
        await p.waitForFunction(() => !document.querySelector("main").inert);
      };
    const login = async (name) => {
      await p.getByLabel("Account ID").fill(name);
      await p.getByLabel("Password").fill(passwords[name]);
      await click("Sign in");
    };
    if (secure) {
      const source = "examples/paragraphs.md",
        desk = folder + "/annotations";
      const map = folder + "/map.json";
      execFileSync("python", [
        "-m",
        "kgec",
        "reference-map",
        source,
        "examples/grounding.bib",
        map,
      ]);
      await launch("python", [
        "-m",
        "kgec",
        "annotate",
        source,
        desk,
        "--library",
        "examples/grounding.json",
        "--references",
        map,
        "--accounts",
        vault,
      ]);
      await login("Ada");
      await p.getByLabel("Include claim").check();
      await p.getByText("Synthetic token study", { exact: true }).waitFor();
      assert.equal(await p.getByLabel("Evidence quote").inputValue(), "");
      await click("Use passage");
      assert.equal(
        await p.getByLabel("Evidence block").inputValue(),
        "b:01:03",
      );
      assert.equal(
        await p.getByLabel("Evidence quote").inputValue(),
        "Dry run token counts were 90 for Method A and 100 for Method B.",
      );
      await click("Send for review");
      await click("Sign out");
      await login("Rae");
      await p.getByText("Synthetic token study", { exact: true }).waitFor();
      await p
        .getByLabel("Decision reason")
        .fill("The table supports the stated comparison.");
      await click("Accept annotation");
      await click("Sign out");
      await login("Ada");
      await click("Export reviewed graph");
      const output = fs.readdirSync(desk).find((x) => x.startsWith("graph-"));
      assert(output);
      child.kill("SIGINT");
      await launch("python", [
        "-m",
        "kgec",
        "workspace",
        source,
        desk + "/" + output,
        folder + "/writing",
        "--accounts",
        vault,
        "--author",
        "Ada",
      ]);
      await login("Ada");
    } else await launch("bash", args);
    await p.locator("textarea").waitFor();
    await p.getByText("Claim connections", { exact: true }).click();
    await p.getByText("Reviewed evidence · b:01:03", { exact: true }).waitFor();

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
    if (secure) {
      await p.getByText("Optional author validation").click();
      await p.getByLabel("This sounds like my writing").selectOption("4");
      await p
        .getByLabel("This preserves my intended meaning")
        .selectOption("5");
      await p.getByLabel("I consent").check();
      await click("Save ratings");
      const report = folder + "/summary.json";
      execFileSync("python", [
        "-m",
        "kgec",
        "validation-report",
        vault,
        folder + "/writing",
        report,
      ]);
      assert.equal(JSON.parse(fs.readFileSync(report)).rated, 1);
    }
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
    if (!secure) await p.getByLabel("Author ID").fill("Ada");
    await click("Approve as author");
    if (secure) {
      await click("Sign out");
      await login("Rae");
      assert((await b("Write").count()) === 0);
      assert((await b("Approve as author").count()) === 0);
    } else await p.getByLabel("Specialist ID").fill("Rae");
    await p.getByLabel("Exact quote").fill(text);
    await p
      .getByLabel("Reason for decision")
      .fill("Compared against the dry run table.");
    await p.getByRole("checkbox").check();
    await click("Approve");
    if (secure) {
      await click("Sign out");
      await login("Ada");
    }
    await click("Assembly");
    await click("Compile final");
    const file = p.waitForEvent("download");
    await click("Download manuscript.md");
    assert(fs.readFileSync(await (await file).path(), "utf8").includes(text));
    await p.reload();
    if (secure) await login("Ada");
    await p.locator("textarea").waitFor();
    assert.equal(await p.locator("textarea").inputValue(), text);
    console.log("E2E passed");
  } finally {
    child.kill("SIGINT");
    await browser.close();
  }
})();
