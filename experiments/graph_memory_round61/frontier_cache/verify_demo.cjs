const assert = require("node:assert/strict");
const { pathToFileURL } = require("node:url");
const path = require("node:path");
const { chromium } = require("playwright");

(async () => {
  const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || "msedge" });
  try {
    const page = await browser.newPage({ viewport: { width: 900, height: 900 } });
    const faults = [];
    page.on("pageerror", error => faults.push(error.message));
    await page.goto(pathToFileURL(path.join(__dirname, "demo.html")).href);
    const decision = page.locator("#decision");
    assert.match(await decision.innerText(), /из памяти/);
    await page.locator("#priority").fill("3");
    assert.match(await decision.innerText(), /заново запросить/);
    await page.selectOption("#case", { index: 2 });
    assert.match(await decision.innerText(), /заново запросить/);
    await page.locator("#priority").fill("0");
    assert.match(await decision.innerText(), /из памяти/);
    await page.selectOption("#case", { index: 0 });
    assert.equal(await page.locator("#change").isHidden(), true);
    assert.match(await decision.innerText(), /из памяти/);
    await page.setViewportSize({ width: 390, height: 844 });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    assert.deepEqual(faults, []);
    process.stdout.write("Verified three trace examples, two tie interventions and mobile width.\n");
  } finally {
    await browser.close();
  }
})().catch(err => { process.stderr.write(String(err)); process.exitCode = 1; });
