import assert from "node:assert/strict";
import { dirname, resolve } from "node:path";
import { pathToFileURL, fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)));
const HTML = resolve(ROOT, "src/renderer/public/legacy/health-assistant-prototype.html");

async function main() {
  const browser = await chromium.launch({ channel: "msedge", headless: true });
  try {
    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    await page.goto(pathToFileURL(HTML).href);
    await page.evaluate(() => localStorage.clear());
    await page.reload();

    await page.locator('[data-view="agent"]').click();
    await page.evaluate(() => {
      const message = "我刚刚上传了最近的运动数据，帮我推荐未来一周的运动方案";
      window.__healthDemo.handleChatMessage(message);
      window.__healthDemo.handleChatMessage(message);
    });
    await page.waitForTimeout(100);

    const result = await page.evaluate(() => {
      const state = window.__healthDemo.state;
      return {
        matchingUserMessages: state.messages.filter(item => item.role === "user" && item.text.includes("上传了最近的运动数据")).length,
        reply: state.messages.at(-1),
        lifestyleDays: state.plan?.lifestyleDays || [],
        sendDisabled: document.querySelector("#chatSendButton").disabled
      };
    });

    assert.equal(result.matchingUserMessages, 1);
    assert.equal(result.sendDisabled, false);
    assert.equal(result.reply?.role, "agent");
    assert.doesNotMatch(result.reply?.text || "", /请补充运动时长/);
    assert.match(result.reply?.text || "", /未来 7 天运动安排/);
    assert.match(result.reply?.citations?.join(" ") || "", /最近 7 天运动/);
    assert.equal(result.lifestyleDays.length, 7);
    assert.equal(new Set(result.lifestyleDays.map(day => day.exercise)).size >= 6, true);

    await page.evaluate(() => window.__healthDemo.handleChatMessage("今天跑步了"));
    await page.waitForTimeout(50);
    assert.match(await page.locator("#chatMessages").innerText(), /请补充运动时长/);

    console.log("PASS: duplicate chat submissions, imported exercise context, and seven-day exercise planning");
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
