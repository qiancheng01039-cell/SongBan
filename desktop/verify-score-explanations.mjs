import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const url = new URL("./src/renderer/public/legacy/health-assistant-prototype.html", import.meta.url);
const browser = await chromium.launch({ channel: "msedge", headless: true });
try {
  const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
  await page.goto(url.href);
  await page.locator('button[data-view="trends"]').click();
  const rows = page.locator("#dimensionList .dimension-row");
  await rows.first().waitFor();
  assert.equal(await rows.count(), 6);
  for (const key of ["sleep", "exercise", "nutrition", "mind", "wellness", "completeness"]) {
    await page.locator(`[data-dimension="${key}"]`).click();
    const dialog = page.locator("#scoreDialog[open]");
    const expected = await page.evaluate(key => {
      const { analytics, state } = window.__healthDemo;
      return analytics.summary(state).daily.filter(day => key in day.dimensions).map(day => day.explain[key]);
    }, key);
    assert(expected.length && expected.every(Boolean));
    assert.deepEqual(await dialog.locator("#scoreExplanationGrid div:not(.detail-key)").allTextContents(), expected);
    await dialog.locator("button").click();
  }

  const wellness = await page.evaluate(() => {
    const { analytics, state } = window.__healthDemo;
    const date = analytics.summary(state).currentDates.at(-1);
    const score = (...rows) => analytics.dateScore({
      records: { wellness: rows.map(row => ({ date, ...row })) }
    }, date).dimensions.wellness;
    const complete = { habit: "饮水", method: "少量多次", note: "今天精神更好" };
    return {
      unknown: score({ habit: "整理书包", method: "", note: "" }),
      unknownWithDetails: score({ ...complete, habit: "整理书包" }),
      mixed: score({ habit: "没有慢跑，改成了散步" }),
      original: ["喝够 8 杯水", "晒太阳", "久坐后拉伸", "早睡", "肩颈", "午休", "控糖", "少油"].map(habit => score({ habit })),
      complete: score(complete),
      twice: score(complete, { ...complete, habit: "拉伸" }),
      habits: ["今天吃了水果", "冥想", "戒奶茶", "公园慢跑", "规律作息"].map(habit => score({ habit })),
      negatives: ["今天没吃水果", "没有冥想", "今天喝了奶茶", "不想慢跑"].map(habit => score({ habit })),
      split: score({ habit: "早睡", method: complete.method }, { habit: "早睡", note: complete.note })
    };
  });
  assert.equal(wellness.unknown, 0);
  assert.equal(wellness.unknownWithDetails, 25);
  assert.equal(wellness.mixed, 60);
  assert.deepEqual(wellness.original, Array(8).fill(60));
  assert.equal(wellness.complete, 85);
  assert.ok(wellness.twice <= 95);
  assert.equal(wellness.twice, 85, "重复记录不能提高单日得分");
  assert.equal(wellness.split, 75, "不能跨记录合并做法和反思");
  assert.deepEqual(wellness.habits, [60, 60, 60, 60, 60]);
  assert.deepEqual(wellness.negatives, [0, 0, 0, 0]);
  console.log("PASS: wellness unknown=0, recognized=60, complete=85, two complete=85, split=75");

  const result = await page.evaluate(() => {
    const { analytics, state } = window.__healthDemo;
    const date = analytics.summary(state).currentDates.at(-1);
    state.profile.sleepGoal = 7.5;
    state.records = {
      sleep: [{ date, bedtime: "23:00", wakeTime: "06:12", quality: 4 }],
      wellness: [{ date, habit: "散步", note: "心情比之前好" }, { date, habit: "记饮水", method: "少量多次" }]
    };
    document.getElementById("trendMetric").dispatchEvent(new Event("change"));
    return analytics.dateScore(state, date);
  });
  assert.deepEqual(result.dimensions, { sleep: 86, wellness: 75, completeness: 40 });
  assert.equal(result.score, 70);
  assert.match(result.explain.sleep, /7\.2 小时.*7\.5 小时.*4\/5/);
  assert.match(result.explain.wellness, /饮水.*具体做法.*无反思记录/);
  assert.equal(result.explain.exercise, "本周无记录，不计入评分");
  const missing = page.locator('[data-dimension="exercise"]');
  assert.equal(await missing.locator("strong").innerText(), "—");
  await missing.focus();
  await page.keyboard.press("Enter");
  assert.equal(await page.locator("#scoreExplanation").innerText(), result.explain.exercise);
  await page.keyboard.press("Escape");
  assert.equal(await page.locator("#scoreDialog").isVisible(), false);
  console.log("PASS: daily score explanations, weekly details, missing records and keyboard controls");
} finally {
  await browser.close();
}
