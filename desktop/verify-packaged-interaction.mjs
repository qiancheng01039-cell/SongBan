import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { mkdtemp, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)));
const APP = resolve(ROOT, "dist", "win-unpacked", "松伴 SongBan.exe");

function stopApp(process) {
  if (!process || process.exitCode !== null) return;
  spawnSync("taskkill", ["/PID", String(process.pid), "/T", "/F"], { windowsHide: true });
}

async function main() {
  const userData = await mkdtemp(join(tmpdir(), "guardian-health-interaction-"));
  const app = spawn(APP, ["--remote-debugging-port=0", "--remote-allow-origins=*", "--disable-gpu"], {
    cwd: dirname(APP),
    windowsHide: true,
    env: {
      ...process.env,
      GUARDIAN_HEALTH_USER_DATA: userData,
      MIMO_API_KEY: "",
      ELECTRON_ENABLE_LOGGING: "1"
    }
  });
  let browser;
  try {
    const debugUrl = await new Promise((resolveUrl, rejectUrl) => {
      let output = "";
      const inspect = chunk => {
        output += String(chunk);
        const marker = output.indexOf("DevTools listening on ");
        if (marker < 0) return;
        const rest = output.slice(marker + 21);
        const match = rest.match(/ws:\/\/\S+/);
        if (match) resolveUrl(match[0]);
      };
      app.stdout.on("data", inspect);
      app.stderr.on("data", inspect);
      app.once("exit", code => rejectUrl(new Error(`Packaged app exited before CDP was ready: ${code}\n${output}`)));
      setTimeout(() => rejectUrl(new Error(`Timed out waiting for packaged app CDP\n${output}`)), 20_000).unref();
    });

    browser = await chromium.connectOverCDP(debugUrl);
    let page;
    for (let attempt = 0; attempt < 80; attempt += 1) {
      page = browser.contexts().flatMap(context => context.pages()).find(item =>
        item.url().startsWith("file://") || item.url().includes("renderer/index.html")
      );
      if (page) break;
      await new Promise(resolveWait => setTimeout(resolveWait, 250));
    }
    assert.ok(page, "Packaged renderer page did not appear");

    const frame = page.frameLocator("iframe.legacy-prototype");
    await frame.locator("#onboardingDialog").waitFor({ state: "attached" });
    const onboardingDialog = frame.locator("#onboardingDialog");
    const visible = await onboardingDialog.evaluate(element => {
      const wasOpen = element.open;
      if (!wasOpen) element.showModal();
      const rect = element.getBoundingClientRect();
      const result = rect.width >= 320 && rect.height >= 240 && getComputedStyle(element).visibility !== "hidden";
      if (!wasOpen) element.close();
      return result;
    });
    assert.equal(visible, true, "onboarding dialog must not be an invisible click-blocking layer");

    await onboardingDialog.waitFor({ state: "visible" });
    if (await onboardingDialog.getAttribute("open") !== null) {
      const profile = { Name: "联调", Age: "21", Height: "168", Weight: "60", SleepGoal: "8", ExerciseGoal: "150" };
      for (const [field, value] of Object.entries(profile)) {
        await frame.locator("#onboarding" + field).fill(value);
      }
      await frame.locator("#onboardingForm button[type=submit]").click();
      await onboardingDialog.waitFor({ state: "hidden" });
    }

    await frame.locator("#sbSetup").click();
    await frame.locator("#sbConnect").waitFor({state:"visible"});
    await frame.locator('button[data-view="records"]').click();
    assert.equal(
      await frame.locator("#view-records").evaluate(element => element.classList.contains("active")),
      true
    );
    await frame.locator("#addRecordButton").click();
    assert.equal(await frame.locator("#recordDialog").getAttribute("open") !== null, true);
    await frame.locator("#cancelRecordButton").click();
    await frame.locator('button[data-view="settings"]').click();
    assert.equal(
      await frame.locator("#view-settings").evaluate(element => element.classList.contains("active")),
      true
    );

    console.log("PASS: packaged onboarding is visible and navigation, record, and settings buttons respond");
  } finally {
    if (browser) await browser.close().catch(() => {});
    stopApp(app);
    await new Promise(resolveWait => setTimeout(resolveWait, 300));
    await rm(userData, { recursive: true, force: true }).catch(() => {});
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
