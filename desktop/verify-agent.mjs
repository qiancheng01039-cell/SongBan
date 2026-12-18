import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)));
const HTML = resolve(ROOT, "src/renderer/public/legacy/health-assistant-prototype.html");

async function main() {
  const browser = await chromium.launch({ channel: "msedge", headless: true });
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  await page.goto(pathToFileURL(HTML).href);
  await page.evaluate(() => localStorage.clear());
  await page.reload();

  assert.equal(await page.evaluate(() => window.__healthDemo.state.generatedRecipes.length), 24);
  await page.locator("#openPlanButton").click();
  await page.locator("#expandRecipeButton").click();

  // 浏览食谱库只打开列表，不生成新食谱。
  assert.equal(await page.locator("#recipeLibrary").isVisible(), true);
  assert.equal(
    await page.evaluate(() => window.__healthDemo.state.generatedRecipes.length),
    24,
    "浏览食谱库不应新增生成食谱"
  );
  assert.match(await page.locator("#planPreviewChips").innerText(), /45 道菜谱/);

  // 用现有菜名的前两个字搜索，确认列表经过筛选且包含该菜。
  const sampleName = await page.evaluate(() => window.__healthDemo.state.generatedRecipes[0].name);
  const cards = page.locator("#recipeLibraryResults .meal-card");
  const initialCount = await cards.count();
  await page.locator("#recipeSearch").fill(sampleName.slice(0, 2));
  assert.match(await page.locator("#recipeLibraryResults .recipe-library-summary").innerText(), /找到 \d+ 道食谱/);
  const matchCount = await cards.count();
  assert.ok(matchCount > 0, "搜索应至少命中一道");
  assert.ok(matchCount < initialCount, "搜索应缩小结果范围");
  assert.equal(await cards.getByText(sampleName, { exact: true }).isVisible(), true);
  await page.locator("#recipeSearch").fill("");

  const lifestyle = await page.evaluate(() => window.__healthDemo.state.plan.days);
  assert.equal(lifestyle.length, 7);
  assert.equal(new Set(lifestyle.map(day => day.date)).size, 7);
  assert.equal(lifestyle.every(day => day.date && ["breakfast", "lunch", "dinner"].every(slot => day.meals?.[slot]?.recipeId)), true);
  await page.reload();
  assert.equal(await page.evaluate(() => window.__healthDemo.state.generatedRecipes.length), 24);

  await page.locator('[data-view="records"]').click();
  await page.locator('[data-module="body"]').click();
  await page.locator("#addRecordButton").click();
  await page.locator("#field-date").fill("2026-09-24");
  await page.locator("#field-distance").fill("-2.5");
  await page.locator("#field-duration").fill("10");
  await page.locator('#recordForm button[type="submit"]').click();
  assert.equal(
    await page.evaluate(() => window.__healthDemo.state.records.body.at(-1).distance),
    -2.5
  );

  await page.locator('[data-module="period"]').click();
  await page.locator("#addRecordButton").click();
  for (const id of ["cycleLength", "periodLength", "reminderLeadDays", "expectedDate"]) {
    assert.equal(await page.locator(`#field-${id}`).count(), 1, id);
  }
  await page.locator("#cancelRecordButton").click();

  await page.locator('[data-view="agent"]').click();
  await page.evaluate(() => window.__healthDemo.handleChatMessage("今天跑步了"));
  await page.waitForTimeout(50);
  assert.match(await page.locator("#chatMessages").innerText(), /请补充运动时长/);

  const combinedBody = await page.evaluate(
    () => window.__healthDemo.agent.extractRecord("帮我填写一下，我身高178，体重220斤，今天骑行了1个小时自行车")
  );
  assert.equal(combinedBody.type, "body");
  assert.equal(combinedBody.data.height, 178);
  assert.equal(combinedBody.data.weight, 110);
  assert.equal(combinedBody.data.exerciseType, "骑行");
  assert.equal(combinedBody.data.duration, 60);

  const mixedDuration = await page.evaluate(
    () => window.__healthDemo.agent.extractRecord("今天骑自行车1小时30分钟")
  );
  assert.equal(mixedDuration.type, "body");
  assert.equal(mixedDuration.data.exerciseType, "骑行");
  assert.equal(mixedDuration.data.duration, 90);

  await browser.close();
  console.log("PASS: recipes, negative distance, period fields, exercise parsing, and offline Agent fallback");
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
