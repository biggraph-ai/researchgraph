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
  if (secure) {
    fs.mkdirSync("runs", { recursive: true });
    const folder = fs.mkdtempSync("runs/auth-browser-");
    const vault = folder + "/accounts.json";
    execFileSync(
      "python",
      [
        "-c",
        "import sys,json;from kgec.access import create; d=json.load(sys.stdin);create(sys.argv[1],'Ada',d['Ada'],'Rae',d['Rae'])",
        vault,
      ],
      { input: JSON.stringify(passwords) },
    );
    args.push("--accounts", vault);
  }
  const child = spawn("bash", args, {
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
    const login = async (name) => {
      await p.getByLabel("Account ID").fill(name);
      await p.getByLabel("Password").fill(passwords[name]);
      await click("Sign in");
    };
    if (secure) await login("Ada");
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
