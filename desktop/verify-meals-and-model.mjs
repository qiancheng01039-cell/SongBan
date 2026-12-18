import assert from "node:assert/strict";
import { access, readFile, mkdtemp, rm, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { _electron } from "playwright-core";

const root = dirname(fileURLToPath(import.meta.url));
const packaged = process.argv[2];
const userData = await mkdtemp(join(tmpdir(), "guardian-meals-qa-"));
const catalogue = JSON.parse(await readFile(join(root, "src/renderer/public/meal-recipes.json"), "utf8"));
const submitted = JSON.parse(await readFile(join(root, "src/renderer/public/submitted-chinese-recipes.json"), "utf8"));
assert.ok(catalogue.length >= 1500);
assert.equal(new Set(catalogue.map(recipe => recipe.id)).size, catalogue.length);
assert.ok(catalogue.every(recipe => (recipe.source.url.startsWith("https://") || /^(?:curated|chinese)-/.test(recipe.id)) &&
  recipe.servings > 0 && recipe.steps.length && recipe.ingredientAmounts.some(item => item.qty > 0)));
assert.ok(catalogue.every(recipe => recipe.calories === null ? recipe.protein === null : recipe.nutritionSources.length > 0));
assert.ok(submitted.length >= 1100);
assert.equal(new Set(submitted.map(recipe => recipe.id)).size, submitted.length);
assert.ok(submitted.every(recipe => recipe.calories === null && recipe.protein === null && recipe.steps.length >= 3));
assert.equal(submitted.filter(recipe => recipe.tags.includes("食品安全提示") && !recipe.slots.length).length, 2);

let invalidSuggestion = false;
let finishFactoryChat;
let notifyFactoryChatStarted;
const factoryChatStarted = new Promise(done => { notifyFactoryChatStarted = done; });
const calls = [];
const server = createServer(async (request, response) => {
  const contents = [];
  for await (const chunk of request) contents.push(chunk);
  const body = JSON.parse(Buffer.concat(contents));
  calls.push({ key: request.headers.authorization, path: request.url, body });
  const send = (code, result) => {
    response.writeHead(code, { "Content-Type": "application/json" });
    response.end(JSON.stringify(result));
  };
  if (request.headers.authorization === "Bearer bad-key") return send(401, { error: { message: "rejected" } });
  const normal = { role: "assistant", content: "正常", tool_calls: [] };
  if (body.model === "text-only" && body.tools) return send(400, { error: { message: "no tools" } });
  if (body.tools?.some(item => item.function?.name === "connection_probe")) {
    normal.tool_calls = [{ id: "call_probe", type: "function", function: { name: "connection_probe", arguments: '{"ok":true}' } }];
    normal.content = null;
  }
  if (body.messages?.[0]?.content?.includes("recipeId")) {
    const input = JSON.parse(body.messages.at(-1).content);
    normal.content = JSON.stringify({
      recipeId: invalidSuggestion ? "invented-recipe" : input.candidates[0].id,
      portions: 1.25,
      reason: "假设目标450千卡"
    });
    await new Promise(done => setTimeout(done, 75));
  }
  if (body.messages?.at(-1)?.content === "根据最近一周的数据，来制定未来一周的方案") {
    normal.content = "由于您未提供具体数据，以下是假设的电商方案，销售额为 50 万元。";
  }
  if (body.messages?.at(-1)?.content === "delay this test") await new Promise(done => setTimeout(done, 500));
  if (body.messages?.at(-1)?.content === "重置期间的模型回复") {
    await new Promise(done => {
      finishFactoryChat = done;
      notifyFactoryChatStarted();
    });
    normal.content = "这条回复不应写入重置后的数据库";
  }
  send(200, {
    id: "chatcmpl-fixture", object: "chat.completion", created: 1, model: "actual-fixture",
    choices: [{ index: 0, message: normal, finish_reason: normal.tool_calls.length ? "tool_calls" : "stop" }],
    usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 }
  });
});

await new Promise(done => server.listen(0, "127.0.0.1", done));
const endpoint = "http://127.0.0.1:" + server.address().port;
const launch = () => _electron.launch({
  executablePath: packaged ? resolve(packaged) : join(root, "node_modules", "electron", "dist", "electron.exe"),
  args: packaged ? [] : [root],
  env: { ...process.env, GUARDIAN_HEALTH_USER_DATA: userData, MIMO_API_KEY: "must-not-be-used" },
  timeout: 20_000
});
let desktop;
try {
  desktop = await launch();
  let page = await desktop.firstWindow();
  await page.waitForFunction(() => window.healthDesktop?.getAgentConfig);
  const installed = await page.evaluate(() => window.healthDesktop.loadMealRecipes());
  assert.equal(installed.filter(recipe => recipe.collection === "submitted-chinese").length, submitted.length);
  assert.equal(new Set(installed.map(recipe => recipe.id)).size, installed.length);
  const get = () => page.evaluate(() => window.healthDesktop.getAgentConfig());
  assert.equal((await get()).enabled, false);
  await page.evaluate(async () => {
    const snapshot = await window.healthDesktop.loadSnapshot();
    snapshot.profile = { name: "隔离测试", age: 28, height: 168, weight: 64, gender: "女", onboarded: true };
    snapshot.memory.push({ id: "do-not-share", text: "private-fixture" });
    await window.healthDesktop.saveSnapshot(snapshot);
  });
  await page.reload();

  const first = { baseUrl: endpoint + "/v1/", modelId: "tool-ready", apiKey: "fixture-key" };
  const test = input => page.evaluate(value => window.healthDesktop.testAgentConnection(value), input);
  const save = input => page.evaluate(value => window.healthDesktop.saveAgentConfig(value), input);
  assert.equal((await test({ ...first, apiKey: "bad-key" })).ok, false);
  const verified = await test(first);
  assert.equal(verified.ok, true);
  assert.equal(verified.supportsTools, true);
  assert.equal(verified.reportedModelId, "actual-fixture");
  assert.equal((await get()).enabled, false);
  const saved = await save(first);
  assert.equal(saved.baseUrl, endpoint + "/v1");
  assert.equal(saved.connection.supportsTools, true);
  assert.equal(saved.keySource, "secure-storage");
  assert.equal((await test({ ...first, modelId: "text-only" })).supportsTools, false);
  const same = await save({ baseUrl: first.baseUrl, modelId: "text-only" });
  assert.ok(same.hasApiKey);
  const switched = await save({ baseUrl: endpoint + "/other", modelId: "tool-ready" });
  assert.equal(switched.hasApiKey, false);
  await test();
  assert.equal(calls.at(-1).key, "Bearer local");
  assert.ok(calls.every(call => call.key !== "Bearer must-not-be-used"));
  await save(first);

  const chat = message => page.evaluate(text => window.healthDesktop.chatWithAgent(text), message);
  const answer = await chat("测试普通聊天");
  assert.equal(answer.message.reportedModelId, "actual-fixture");
  assert.deepEqual(calls.at(-1).body.messages.filter(message => message.role === "user").map(message => message.content), ["测试普通聊天"]);
  assert.ok(!JSON.stringify(calls.at(-1).body).includes("private-fixture"));
  const requestCount = calls.length;
  const mealChat = await chat("帮我生成一周菜单");
  assert.ok(mealChat.mealPlanRequest);
  assert.equal(calls.length, requestCount);
  const weeklyPrompt = "根据最近一周的数据，来制定未来一周的方案";
  const emptyWeekly = await chat(weeklyPrompt);
  assert.equal(emptyWeekly.mode, "offline");
  assert.equal(emptyWeekly.snapshot.plan.weeklyAnalysis.recordedDays, 0);
  assert.match(emptyWeekly.message.text, /没有可用于制定计划的本地记录/);
  assert.equal(calls.length, requestCount);

  const startDates = await page.evaluate(async () => {
    const snapshot = await window.healthDesktop.loadSnapshot();
    const date = offset => {
      const day = new Date();
      day.setDate(day.getDate() + offset);
      return [day.getFullYear(), String(day.getMonth() + 1).padStart(2, "0"), String(day.getDate()).padStart(2, "0")].join("-");
    };
    snapshot.records.body.push({ id: "weekly-sport", date: date(-2), exerciseType: "快走", duration: 75 });
    snapshot.records.body.push({ id: "future-sport", date: date(2), exerciseType: "跑步", duration: 500 });
    snapshot.records.finance.push({ id: "out-of-scope", date: date(-3), amount: 500000 });
    snapshot.records.sleep.push({ id: "weekly-sleep", date: date(-1), bedtime: "23:00", wakeTime: "06:30" });
    snapshot.records.sleep.push({ id: "old-sleep", date: date(-9), bedtime: "23:00", wakeTime: "05:00" });
    snapshot.records.nutrition.push({ id: "weekly-meal", date: date(0), meal: "午餐", foods: "米饭和清炒青菜" });
    snapshot.plan.startDate = "2027-01-05";
    snapshot.plan.days = [{ date: "2027-01-05", meals: { breakfast: { recipeId: "chinese-millet-pumpkin", portions: 1 } } }];
    await window.healthDesktop.saveSnapshot(snapshot);
    return { tomorrow: date(1), eighth: date(7) };
  });
  const actualWeekly = await chat(weeklyPrompt);
  assert.equal(actualWeekly.mode, "offline");
  assert.equal(actualWeekly.snapshot.plan.weeklyAnalysis.recordedDays, 3);
  assert.equal(actualWeekly.snapshot.plan.weeklyAnalysis.exerciseMinutes, 75);
  assert.equal(actualWeekly.snapshot.plan.weeklyAnalysis.sleepHours, 7.5);
  assert.equal(actualWeekly.snapshot.plan.weeklyAnalysis.nutritionCount, 1);
  assert.equal(actualWeekly.snapshot.plan.lifestyleDays.length, 7);
  assert.equal(actualWeekly.snapshot.plan.lifestyleDays[0].date, startDates.tomorrow);
  assert.equal(actualWeekly.snapshot.plan.lifestyleDays[6].date, startDates.eighth);
  assert.equal(actualWeekly.snapshot.plan.days[0].date, "2027-01-05");
  assert.match(actualWeekly.message.text, /75 分钟/);
  assert.match(actualWeekly.message.text, /平均 7.5 小时/);
  assert.doesNotMatch(actualWeekly.message.text, /电商|销售额|500000/);
  assert.equal(calls.length, requestCount);

  const weeklyFrame = page.frameLocator("iframe");
  await weeklyFrame.locator('.nav-button[data-view="agent"]').click();
  await weeklyFrame.locator("#chatInput").fill(weeklyPrompt);
  await weeklyFrame.locator("#chatSendButton").click();
  const displayed = weeklyFrame.locator("#chatHistory .message.agent .message-text").last();
  await displayed.filter({ hasText: "接下来 7 天" }).waitFor();
  assert.match(await displayed.innerText(), /运动累计 75 分钟/);
  assert.doesNotMatch(await displayed.innerText(), /电商|销售额/);
  assert.equal(calls.length, requestCount);

  const business = await chat("根据最近一周的电商运营数据，制定未来一周的方案");
  assert.equal(business.mode, "mimo");
  assert.equal(calls.length, requestCount + 1);

  const pending = chat("delay this test");
  while (!calls.some(call => call.body.messages.at(-1)?.content === "delay this test")) await new Promise(done => setTimeout(done, 20));
  await page.evaluate(async () => {
    const base = await window.healthDesktop.loadSnapshot();
    const snapshot = structuredClone(base);
    snapshot.records.body.push({ id: "manual-record", date: "2026-12-10", weight: 71 });
    await window.healthDesktop.saveSnapshotChanges({ base, snapshot });
  });
  assert.ok((await pending).snapshot.records.body.some(record => record.id === "manual-record"));

  const basePlan = { startDate: "2026-12-29", style: "中式家常" };
  const plans = await page.evaluate(async plan => [
    await window.healthDesktop.planMeals({ ...plan, calories: 1500, protein: 70 }),
    await window.healthDesktop.planMeals({ ...plan, calories: 2600, protein: 100 })
  ], basePlan);
  const energy = plan => Object.values(plan.days[0].meals).reduce((total, meal) =>
    total + catalogue.find(recipe => recipe.id === meal.recipeId).calories * meal.portions, 0);
  assert.equal(plans[0].days.length, 7);
  assert.equal(plans[0].days[6].date, "2027-01-04");
  assert.ok(plans.every(plan => plan.days.every(day => Object.keys(day.meals).length === 3)));
  assert.ok(energy(plans[1]) > energy(plans[0]) + 200);
  const suggest = () => page.evaluate(() => window.healthDesktop.suggestMeal({ slot: "lunch", calories: 520 }));
  const noShareSuggestion = await suggest();
  assert.equal(noShareSuggestion.portions, 1);
  assert.equal(noShareSuggestion.reason, "");
  assert.ok(!Object.hasOwn(JSON.parse(calls.at(-1).body.messages.at(-1).content), "target"));
  await save({ ...first, shareHealth: true });
  assert.equal((await suggest()).portions, 1.25);
  assert.equal(JSON.parse(calls.at(-1).body.messages.at(-1).content).target, 520);
  await save({ ...first, shareHealth: false });
  invalidSuggestion = true;
  await assert.rejects(suggest(), /未通过/);
  invalidSuggestion = false;

  const frame = page.frameLocator("iframe");
  await frame.locator('.nav-button[data-view="settings"]').click();
  const settings = await frame.locator("#modelShareHealth").evaluate(checkbox => {
    const box = checkbox.getBoundingClientRect();
    const action = checkbox.ownerDocument.getElementById("saveMimoButton").getBoundingClientRect();
    return { width: box.width, height: box.height, checkboxBottom: box.bottom, actionTop: action.top };
  });
  assert.equal(settings.width, 16);
  assert.equal(settings.height, 16);
  assert.ok(settings.checkboxBottom <= settings.actionTop);
  await frame.locator('.nav-button[data-view="overview"]').click();
  await frame.locator("#openPlanPanelButton").click();
  await frame.locator("#bodyPlanForm button[type=submit]").click();
  await frame.locator("#planStatusText").filter({ hasText: /菜单草稿已生成|候选不足/ }).waitFor();
  const firstMeal = frame.locator("#meal-0-breakfast");
  const preClose = await firstMeal.inputValue();
  assert.ok(preClose);
  await frame.locator("#closePlanDialog").click();
  await frame.locator("#openPlanPanelButton").click();
  await frame.locator("#bodyPlanForm button[type=submit]").click();
  await frame.locator("#planStatusText").filter({ hasText: /菜单草稿已生成|候选不足/ }).waitFor();
  await frame.locator("#planAge").fill("19");
  await frame.locator("#planGender").selectOption("男");
  await frame.locator("#planHeight").fill("178");
  await frame.locator("#planWeight").fill("100");
  await frame.locator("#planTargetWeight").fill("80");
  await frame.locator("#planGoal").selectOption("减脂");
  await frame.locator("#planStyle").selectOption("校园快手");
  await frame.locator("#bodyPlanForm button[type=submit]").click();
  await frame.locator("#shufflePlanButton:not([disabled])").waitFor();
  const allChoices = () => frame.locator("select[data-plan-slot]").evaluateAll(elements => elements.map(element => element.value));
  let lastChoices = await allChoices();
  const seenChoices = new Set([lastChoices.join("|")]);
  for (let round = 0; round < 3; round++) {
    await frame.locator("#shufflePlanButton").click();
    await frame.locator("#planStatusText").filter({ hasText: /已换 21 \/ 21 餐/ }).waitFor();
    await frame.locator("#shufflePlanButton:not([disabled])").waitFor();
    const chosen = await allChoices();
    assert.equal(chosen.length, 21);
    assert.ok(chosen.every((id, index) => id.startsWith("chinese-") && id !== lastChoices[index]));
    assert.ok(!seenChoices.has(chosen.join("|")));
    seenChoices.add(chosen.join("|"));
    lastChoices = chosen;
  }
  const mealCard = frame.locator(".meal-card").first();
  await mealCard.getByText("食材与做法", { exact: true }).click();
  assert.doesNotMatch(await mealCard.innerText(), /USDA|原创搭配|营养估算来源/);
  const savedBeforeLibrary = await allChoices();
  const browse = frame.locator("#expandRecipeButton");
  const library = frame.locator("#recipeLibrary");
  const back = frame.locator("#recipeLibraryBack");
  const footerInsideDialog = button => button.evaluate(element =>
    element.getBoundingClientRect().bottom <= element.closest("dialog").getBoundingClientRect().bottom
  );
  await browse.click();
  await library.waitFor({ state: "visible" });
  assert.equal(await frame.locator("#planDays").isVisible(), false);
  assert.equal(await frame.locator("#bodyPlanForm").isVisible(), false);
  assert.equal(await frame.locator("#planDoneButton").isVisible(), false);
  assert.equal(await footerInsideDialog(back), true);
  await frame.locator("#recipeSearch").fill("确定找不到的测试菜名");
  assert.match(await frame.locator("#recipeLibraryResults").innerText(), /没有匹配/);
  await frame.locator("#recipeCuisineFilter").selectOption("submitted");
  await frame.locator("#recipeSearch").fill("天津煎饼馃子");
  const pancake = library.locator(".meal-card").first();
  assert.match(await pancake.innerText(), /煎饼果子|天津煎饼馃子/);
  await pancake.getByText("食材与做法", { exact: true }).click();
  assert.ok(await pancake.locator(".recipe-detail ul li").count() >= 3);
  assert.ok(await pancake.locator(".recipe-detail ol li").count() >= 5);
  await frame.locator("#recipeSearch").fill("白切鸡");
  const poachedChicken = library.locator(".meal-card").first();
  await poachedChicken.getByText("食材与做法", { exact: true }).click();
  assert.match(await poachedChicken.innerText(), /74℃/);
  await back.click();
  await frame.locator("#planDays").waitFor({ state: "visible" });
  assert.equal(await footerInsideDialog(frame.locator("#planDoneButton")), true);
  assert.equal(await browse.evaluate(button => document.activeElement === button), true);
  assert.deepEqual(await allChoices(), savedBeforeLibrary);
  const searchLunch = frame.locator('[data-meal-action="search"][data-day="0"][data-slot="lunch"]');
  await searchLunch.click();
  assert.match(await frame.locator("#recipeLibraryTitle").innerText(), /午餐/);
  assert.equal(await frame.locator("#recipeMealFilter").inputValue(), "lunch");
  await frame.locator("#recipeSearch").press("Escape");
  await library.waitFor({ state: "hidden" });
  assert.equal(await frame.locator("#planDialog").isVisible(), true);
  assert.equal(await searchLunch.evaluate(button => document.activeElement === button), true);
  assert.deepEqual(await allChoices(), savedBeforeLibrary);

  const secondDayLunch = frame.locator('[data-meal-action="search"][data-day="1"][data-slot="lunch"]');
  await secondDayLunch.click();
  assert.equal(await library.locator(`[data-use-recipe="${savedBeforeLibrary[4]}"]`).count(), 0);
  await frame.locator("#closePlanDialog").click();
  await library.waitFor({ state: "hidden" });
  assert.equal(await secondDayLunch.evaluate(button => document.activeElement === button), true);
  await secondDayLunch.click();
  await frame.locator("#recipeCuisineFilter").selectOption("submitted");
  await frame.locator("#recipeSearch").fill("宫保鸡丁盖饭");
  assert.match(await library.locator(".meal-card").first().innerText(), /宫保鸡丁盖饭/);
  const replacement = library.locator("[data-use-recipe]").first();
  const replacementId = await replacement.getAttribute("data-use-recipe");
  await replacement.click();
  await library.waitFor({ state: "hidden" });
  assert.equal(await secondDayLunch.evaluate(button => document.activeElement === button), true);
  const afterSearch = [...savedBeforeLibrary];
  afterSearch[4] = replacementId;
  assert.deepEqual(await allChoices(), afterSearch);

  const day0 = frame.locator(".plan-day").first();
  const localAdvice = day0.locator('[data-meal-action="suggest"]');
  const firstDayBefore = savedBeforeLibrary.slice(0, 3);
  await localAdvice.nth(0).click();
  await localAdvice.nth(1).click();
  await localAdvice.nth(2).click();
  const suggestions = day0.locator(".meal-suggestion strong");
  await suggestions.nth(2).waitFor();
  const names = await suggestions.allTextContents();
  assert.equal(names.length, 3);
  assert.equal(new Set(names).size, 3);
  assert.doesNotMatch(await day0.innerText(), /假设目标450/);
  await day0.locator('[data-meal-action="apply"][data-slot="lunch"]').click();
  assert.equal(await suggestions.count(), 2);
  await day0.locator('[data-meal-action="apply"][data-slot="dinner"]').click();
  const chosenAfterAdvice = (await allChoices()).slice(0, 3);
  assert.equal(new Set(chosenAfterAdvice).size, 3);
  assert.notEqual(chosenAfterAdvice[1], firstDayBefore[1]);
  assert.notEqual(chosenAfterAdvice[2], firstDayBefore[2]);
  assert.equal(chosenAfterAdvice[0], firstDayBefore[0]);
  await frame.locator("#planExcluded").fill("测试食材不存在");
  assert.equal(await suggestions.count(), 0);

  const selected = await firstMeal.inputValue();
  await frame.locator("#planStartDate").fill("2026-12-12");
  assert.match(await frame.locator(".plan-day-header").first().innerText(), /12 月 12 日/);
  await frame.locator("[data-meal-action=record]").first().click();
  assert.equal(await frame.locator("#field-date").inputValue(), "2026-12-12");
  await frame.locator("#recordDialog").press("Escape");
  await frame.locator("#planDoneButton").click();
  await frame.locator("#planDialog").waitFor({ state: "hidden" });
  const persisted = await page.evaluate(() => window.healthDesktop.loadSnapshot());
  assert.equal(persisted.plan.days[0].meals.breakfast.recipeId, selected);
  assert.equal(persisted.plan.days[0].date, "2026-12-12");
  assert.equal(persisted.plan.lifestyleDays[0].date, "2026-12-12");

  await frame.locator("#openPlanPanelButton").click();
  await frame.locator("[data-meal-action=record]").first().click();
  await frame.locator("#field-servings").fill("1.5");
  await frame.locator("#recordForm button[type=submit]").click();
  await frame.getByRole("button", { name: "查看或编辑记录" }).first().waitFor();
  await desktop.close();
  desktop = await launch();
  page = await desktop.firstWindow();
  await page.waitForFunction(() => window.healthDesktop?.getAgentConfig);
  const after = await page.evaluate(() => window.healthDesktop.loadSnapshot());
  assert.ok(after.records.nutrition.some(record => record.servings === 1.5));
  assert.equal((await get()).hasApiKey, true);
  await save({ baseUrl: "", modelId: "", clearApiKey: true });
  assert.equal((await get()).hasApiKey, false);
  const offlineFrame = page.frameLocator("iframe");
  await offlineFrame.locator('.nav-button[data-view="agent"]').click();
  const sendOffline = async text => {
    await offlineFrame.locator("#chatInput").fill(text);
    await offlineFrame.locator("#chatSendButton").click();
    await offlineFrame.locator("#chatSendButton").filter({ hasText: "发送" }).waitFor();
    return offlineFrame.locator("#chatHistory .message.agent .message-text").last().innerText();
  };
  assert.match(await sendOffline("你是什么模型"), /离线助手.*模型连接/);
  assert.match(await sendOffline("你好"), /^你好/);
  assert.match(await sendOffline("帮我记一条"), /想记哪一项/);

  const demoImport = join(root, "..", "exports", "demo-import");
  const settingsAfterRestart = offlineFrame.locator('.nav-button[data-view="settings"]');
  const importShortcut = offlineFrame.locator("#sportImportShortcut");
  const importFiles = offlineFrame.locator("#sportImportFile");
  const importPreview = offlineFrame.locator("#sportImportFiles");
  await settingsAfterRestart.click();
  await importShortcut.click();
  await importFiles.setInputFiles(join(demoImport, "guardian-demo-30-days.fit"));
  await importPreview.getByText("35 条记录", { exact: true }).waitFor();
  await offlineFrame.locator("#cancelSportImport").click();
  await importShortcut.click();
  await importFiles.setInputFiles(join(demoImport, "guardian-demo-health-30-days.zip"));
  await importPreview.getByText("266 条记录", { exact: true }).waitFor();
  assert.match(await offlineFrame.locator("#sportImportSummary").innerText(), /90\s*饮食/);
  await offlineFrame.locator("#confirmSportImport").click();
  await page.evaluate(() => document.querySelector("iframe").contentWindow.__healthDemo.repository.pendingSave);
  const snapshot = () => page.evaluate(() => window.healthDesktop.loadSnapshot());
  const imported = await snapshot();
  const demo = module => imported.records[module].filter(row => row.source?.startsWith("guardian-demo-health-30-days.zip"));
  const workouts = demo("body").filter(row => row.exerciseType);
  assert.equal(workouts.length, 35);
  assert.equal(new Set(workouts.map(row => row.exerciseType)).size, 8);
  assert.ok(workouts.some(row => row.duration === 1.25));
  assert.ok(workouts.every(row => row.calories > 0 && row.avgHeartRate > 0));
  assert.equal(demo("body").filter(row => row.weight).length, 15);
  assert.equal(demo("sleep").length, 30);
  assert.equal(demo("custom").length, 120);
  assert.equal(demo("mind").length, 10);
  assert.equal(demo("nutrition").length, 90);
  assert.deepEqual(new Set(demo("nutrition").map(row => row.meal)), new Set(["早餐", "午餐", "晚餐"]));
  await importShortcut.click();
  await importFiles.setInputFiles(join(demoImport, "guardian-demo-health-30-days.zip"));
  await importPreview.getByText("301 条将自动跳过", { exact: true }).waitFor();
  await offlineFrame.locator("#cancelSportImport").click();

  await save({ ...first, shareHealth: true });
  const legacyPath = join(userData, "agent-config.json");
  await writeFile(legacyPath, JSON.stringify({ ...first, apiKey: "legacy-fixture" }));
  const resetButton = offlineFrame.locator("#factoryResetButton");
  await resetButton.click();
  await offlineFrame.locator("#cancelFactoryReset").click();
  assert.deepEqual((await snapshot()).records, imported.records);
  assert.equal((await get()).hasApiKey, true);

  await offlineFrame.locator('.nav-button[data-view="agent"]').click();
  await offlineFrame.locator("#chatInput").fill("重置期间的模型回复");
  await offlineFrame.locator("#chatSendButton").click();
  await Promise.race([factoryChatStarted, new Promise((_, reject) => {
    setTimeout(() => reject(new Error("Expected the model request before reset")), 5000).unref();
  })]);
  await settingsAfterRestart.click();
  await resetButton.click();
  await offlineFrame.locator("#confirmFactoryReset").click();
  await offlineFrame.locator("#onboardingDialog").waitFor();
  assert.equal(await offlineFrame.locator("#onboardingAge").inputValue(), "");
  assert.equal(await offlineFrame.locator("#onboardingName").inputValue(), "");
  finishFactoryChat();
  await assert.rejects(access(legacyPath), { code: "ENOENT" });
  const assertFactoryState = async () => {
    const fresh = await snapshot();
    assert.ok(Object.values(fresh.records).every(rows => !rows.length));
    assert.deepEqual(fresh.profile, {});
    assert.deepEqual(fresh.reminders, {});
    assert.equal(fresh.plan, null);
    for (const field of ["actions", "memory", "messages", "generatedRecipes"]) assert.deepEqual(fresh[field], []);
    const config = await get();
    assert.equal(config.baseUrl, "");
    assert.equal(config.modelId, "");
    assert.equal(config.hasApiKey, false);
    assert.equal(config.shareHealth, false);
  };
  await assertFactoryState();
  await desktop.close();
  desktop = await launch();
  page = await desktop.firstWindow();
  await page.frameLocator("iframe").locator("#onboardingDialog").waitFor();
  await assertFactoryState();
  console.log("PASS: menus, model connection, FIT/ZIP imports, duplicate detection, factory reset, and restart");
} finally {
  finishFactoryChat?.();
  if (desktop) await desktop.close();
  server.closeAllConnections();
  await new Promise(done => server.close(done));
  await rm(userData, { recursive: true, force: true, maxRetries: 4, retryDelay: 200 });
}
