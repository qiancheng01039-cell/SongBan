import assert from "node:assert/strict";
import { mock } from "node:test";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const vite = await createServer({
  root: fileURLToPath(new URL(".", import.meta.url)),
  configFile: false,
  server: { middlewareMode: true, hmr: false, watch: null },
  optimizeDeps: { noDiscovery: true }
});
const { buildAgentWeeklyPlan, HealthAgentRuntime, localDate } = await vite
  .ssrLoadModule("/src/main/agent-runtime.ts").finally(() => vite.close());

const date = localDate();
const snapshot = {
  profile: { sleepGoal: 8, exerciseGoal: 150, name: "不应发送" }, messages: [],
  records: {
    body: [
      { date, exerciseType: "骑行", duration: 45 },
      { date: localDate(-6), exerciseType: "骑行", duration: 45 },
      { date: localDate(-7), exerciseType: "游泳", duration: 90 }
    ],
    sleep: Array.from({ length: 4 }, (_, i) => ({ date: localDate(-i), bedtime: "23:00", wakeTime: "07:00" })),
    nutrition: [{ date, meal: "早餐", foods: "燕麦、鸡蛋", recommendation: "不应发送" }],
    mind: [{ date, trigger: "备考", mood: 3 }, { date, trigger: "备考", mood: 4 }],
    wellness: []
  }
};
const days = Array.from({ length: 7 }, (_, i) => ({
  exercise: i === 6 ? "轻松散步" : "沿河骑行", meal: "燕麦搭配鸡蛋", mind: "写下备考时的感受"
}));
let input;
const model = { async invoke(messages) {
  input = JSON.parse(messages[1].content);
  return { content: JSON.stringify(days) };
} };
const planWith = model => buildAgentWeeklyPlan(snapshot, "养身", undefined, undefined, 1, model);
const template = planWith(null);
assert.equal(template.planSource, "template");
const result = await planWith(model);
assert.equal(result.planSource, "model");
assert.equal(result.priority, "mind");
assert.deepEqual(input.recent, {
  sleepCount: 4, sleepHours: 8, exerciseMinutes: 90, exerciseTypes: { 骑行: 2 },
  nutritionCount: 1, foods: { 燕麦: 1, 鸡蛋: 1 }, meals: { 早餐: 1 },
  mood: 3.5, triggers: { 备考: 2 }, coverage: 71
});
assert.doesNotMatch(JSON.stringify(input), /不应发送|游泳/);
assert.equal(result.lifestyleDays[0].exercise, "35 分钟沿河骑行");
assert.equal(result.lifestyleDays[6].focus, "复盘与休息");
assert.equal(new Set(result.lifestyleDays.map(day => day.focus)).size, 7);
for (const [index, day] of result.lifestyleDays.entries()) {
  assert.deepEqual(day, { ...template.lifestyleDays[index], ...days[index], exercise: index === 6 ? "轻松散步" : "35 分钟沿河骑行" });
  assert.equal(day.date, localDate(index + 1));
  assert.match(day.sleep, /^8 小时/);
}

for (const invalid of [
  "bad JSON", JSON.stringify(days.slice(1)),
  ...[{ meal: 42 }, { mind: " " }, { exercise: "快".repeat(41) }, { meal: "一周瘦五斤" },
    { mind: "治愈失眠" }, { exercise: "跑步90分钟" }, { focus: "更改重点" }]
    .map(patch => JSON.stringify([{ ...days[0], ...patch }, ...days.slice(1)]))
]) {
  assert.deepEqual(await planWith({ invoke: async () => ({ content: invalid }) }), template);
}
assert.deepEqual(await planWith({ invoke: async () => { throw new Error("network"); } }), template);
mock.timers.enable({ apis: ["setTimeout"] });
try {
  let signal;
  const stalled = planWith({ invoke(_, options) { signal = options.signal; return new Promise(() => {}); } });
  mock.timers.tick(24_999);
  assert.equal(signal.aborted, false);
  mock.timers.tick(1);
  const fallback = await stalled;
  assert.deepEqual(fallback, template);
  assert.equal(fallback.analysis.planSource, "template");
  assert.equal(fallback.lifestyleDays.length, 7);
  assert.equal(new Set(fallback.lifestyleDays.map(day => day.focus)).size, 7);
  assert.equal(signal.aborted, true);
} finally {
  mock.timers.reset();
}

const config = { enabled: true, shareHealth: false };
const runtime = new HealthAgentRuntime({
  getSnapshot: () => structuredClone(snapshot), getDataGeneration: () => 0,
  getAgentConfig: () => config, commitSnapshot: (_, next) => next
});
runtime.model = () => { throw new Error("未授权共享时不应调用模型"); };
const request = "根据最近记录生成未来一周每日模块计划";
assert.equal((await runtime.chat(request)).planSource, "template");
config.shareHealth = true;
runtime.model = () => model;
const reply = await runtime.chat(request);
assert.equal(reply.planSource, "model");
assert.equal(reply.snapshot.plan.weeklyAnalysis.planSource, "model");
assert.equal(reply.snapshot.messages.at(-1).planSource, "model");
assert.deepEqual(reply.snapshot.plan.lifestyleDays, result.lifestyleDays);
console.log("PASS: weekly aggregates, fixed schedule, validation, 25s timeout, sharing and source");
