import assert from "node:assert/strict";
import { spawn, spawnSync } from "node:child_process";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)));
const APP = resolve(ROOT, "dist", "win-unpacked", "松伴 SongBan.exe");

function stopApp(process) {
  if (!process || process.exitCode !== null) return;
  spawnSync("taskkill", ["/PID", String(process.pid), "/T", "/F"], { windowsHide: true });
}

async function main() {
  const app = spawn(APP, ["--remote-debugging-port=0", "--remote-allow-origins=*", "--disable-gpu"], {
    cwd: dirname(APP),
    windowsHide: true
  });
  let browser;
  try {
    const debugUrl = await new Promise((resolveUrl, rejectUrl) => {
      let output = "";
      app.stdout.on("data", chunk => {
        output += String(chunk);
        const marker = output.indexOf("DevTools listening on ");
        if (marker >= 0) resolveUrl(output.slice(marker + 21).trim().split(" ")[0]);
      });
      app.stderr.on("data", chunk => {
        output += String(chunk);
        const match = output.match(/DevTools listening on (ws:\/\/[^\s]+)/);
        if (match) resolveUrl(match[1]);
      });
      app.once("exit", code => rejectUrl(new Error(`Packaged app exited before CDP was ready: ${code}\n${output}`)));
      setTimeout(() => rejectUrl(new Error(`Timed out waiting for packaged app CDP\n${output}`)), 15_000).unref();
    });

    browser = await chromium.connectOverCDP(debugUrl);
    let page;
    for (let attempt = 0; attempt < 60; attempt += 1) {
      page = browser.contexts().flatMap(context => context.pages()).find(item =>
        item.url().startsWith("file://") || item.url().includes("renderer/index.html")
      );
      if (page) break;
      await new Promise(resolveWait => setTimeout(resolveWait, 250));
    }
    assert.ok(page, "Packaged renderer page did not appear");

    const frame = page.frameLocator("iframe.legacy-prototype");
    await frame.locator("#reminderWebAccess").waitFor({ state: "attached" });
    const status = await page.evaluate(() => window.healthDesktop.getStatus());
    const result = {
      databaseReady: Boolean(status.databasePath?.endsWith("guardian-health.sqlite3")),
      secureStorageAvailable: status.secureStorageAvailable,
      webToggle: await frame.locator("#reminderWebAccess").count() === 1,
      webStatus: (await frame.locator("body").innerText()).slice(0, 2000),
      navCount: await frame.locator(".nav-button").count()
    };
    assert.equal(result.databaseReady, true);
    assert.equal(result.secureStorageAvailable, true);
    assert.equal(result.webToggle, true);
    assert.match(result.webStatus, /本机数据模式|联网/);
    assert.equal(result.navCount, 5);

    try {
      await page.screenshot({ path: resolve(ROOT, "qa-packaged-fixed.png"), fullPage: true });
    } catch (error) {
      console.warn("Screenshot skipped: " + error.message);
    }
    console.log("PASS: packaged app, SQLite bridge, safeStorage, five views, and web consent UI");
  } finally {
    if (browser) await browser.close().catch(() => {});
    stopApp(app);
    await new Promise(resolveWait => setTimeout(resolveWait, 300));
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
