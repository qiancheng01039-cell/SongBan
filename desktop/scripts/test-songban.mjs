import { _electron } from "playwright-core";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createInterface } from "node:readline";
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";

const folder = mkdtempSync(join(tmpdir(), "songban-e2e-"));
const child = spawn("python", ["-B", "../board/main.py", "--simulate", "--port", "0"],
  { stdio: ["ignore", "pipe", "inherit"], windowsHide: true });
let app;
try {
  const [line] = await Promise.race([
    once(createInterface({input: child.stdout}), "line"),
    once(child, "exit").then(() => {throw new Error("模拟设备启动失败");})
  ]);
  const peer = JSON.parse(line);
  app = await _electron.launch({ args: ["."], env: { ...process.env, GUARDIAN_HEALTH_USER_DATA: folder } });
  const win = await app.firstWindow();
  win.setDefaultTimeout(9500);
  const frame = win.frameLocator("iframe");
  const button = selector => frame.locator(selector);
  await button("#sbSetup").waitFor();
  await frame.locator("body").evaluate(() => document.querySelector("#onboardingDialog")?.close());
  const call = data => win.evaluate(value => window.healthDesktop.songBan(value), data);
  await assert.rejects(call({ ...peer, action: "pair", pin: "A".repeat(16) }), /指纹/);
  await button("#sbSetup").click();
  await button("#sbHost").fill(peer.host + ":" + peer.port);
  await button("#sbPin").fill(peer.pin);
  await button("#sbCode").fill(peer.code);
  await button("#sbConnect button").click();
  await button("#sbTask").fill("读完第 2 章");
  await button("#sbStart button").click();
  await button("#sbToggle").click();
  await frame.getByRole("button", {name:"继续", exact:true}).waitFor();
  assert.equal((await call({action:"view"})).state.mode, "paused");
  await button("#sbToggle").click();
  await button("#sbAlert").waitFor({ timeout: 22000 });
  await button('[data-op="book"]').click();
  await button("#sbAlert").waitFor({state:"hidden"});
  await button("#sbAlert").waitFor({timeout: 15000});
  await button('[data-op="complete"]').click();
  await button("#sbTask").waitFor();
  const data = await call({action:"view"});
  assert.equal(data.state.mode, "idle");
  assert.ok(data.diary.events.some(row => row.kind === "book_closed"));
  assert.match(data.diary.text, /确认完成 1 项/);
  const db = new DatabaseSync(join(folder, "guardian-health.sqlite3"), {readOnly:true});
  assert.equal(db.prepare("SELECT COUNT(*) n FROM focus_events WHERE simulated=0").get().n, 0);
  assert.equal(db.prepare("SELECT COUNT(*) n FROM focus_pair").get().n, 0);
  db.close();
  await call({action:"forget"});
  const answer = await win.evaluate(() => window.healthDesktop.chatWithAgent("今天的专注日记"));
  assert.match(answer.message.text, /还没有专注记录/);
  console.log("PASS", data.diary.text);
} finally {
  child.kill();
  await app?.close();
  rmSync(folder, { recursive: true, force: true, maxRetries: 3 });
}
