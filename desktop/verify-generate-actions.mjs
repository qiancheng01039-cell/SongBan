import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const vite = await createServer({
  root: fileURLToPath(new URL(".", import.meta.url)),
  configFile: false,
  server: { middlewareMode: true, hmr: false, watch: null },
  optimizeDeps: { noDiscovery: true }
});
const { HealthAgentRuntime, localDate } = await vite
  .ssrLoadModule("/src/main/agent-runtime.ts").finally(() => vite.close());

const date = localDate();
const snapshot = {
  profile: { sleepGoal: 8, exerciseGoal: 150, name: "私有姓名" },
  records: {
    body: [{ date, duration: 20, exerciseType: "快走" }, { date: localDate(-7), duration: 50, exerciseType: "骑行" }],
    sleep: [{ date: localDate(-6), bedtime: "23:00", wakeTime: "06:30" }],
    nutrition: [{ date, foods: "燕麦、鸡蛋", meal: "早餐" }],
    mind: [{ date, mood: 3, trigger: "考试", note: "私有备注" }],
    wellness: [], finance: [{ date, item: "私有支出" }]
  },
  actions: [], reminders: {}
};
const before = structuredClone(snapshot.records);
let input;
let output;
const model = { async invoke(messages) {
  input = JSON.parse(messages.at(-1).content);
  if (output instanceof Error) throw output;
  return { content: JSON.stringify({ actions: output }) };
} };
const tools = new HealthAgentRuntime({}).makeTools(snapshot, model);
const invoke = async (name, args = {}) => JSON.parse(await tools.find(tool => tool.name === name).invoke(args));
async function generate(candidates, args) {
  output = candidates;
  const result = await invoke("generate_actions", args);
  assert.deepEqual(result, { actions: snapshot.actions });
  assert(result.actions.length <= 3);
  return result.actions.map(({ id, title, meta, done }, index) => {
    assert.match(id, /^act-[0-9a-f-]{36}$/);
    assert.equal(meta, `健康管家建议 · 第 ${index + 1} 条`);
    assert.equal(done, false);
    return title;
  });
}

const valid = ["睡前放下手机", "早餐给燕麦搭配鸡蛋", "考前停下来缓慢呼吸", "午饭后沿操场快走"];
const rejected = [
  null, 123, "太短", "跑".repeat(31), "这周努力减 2 斤", "今晚睡够 ８ 小时", "晚上睡够八小时",
  "今天去医院诊断", "请服用布洛芬", "睡前吃药放松", "调整剂量再服用", "每天服用十毫克", "结束治疗疗程",
  "关注糖尿病的情况", "今晚去做哮喘检查", "建议先去医 院检查"
];
assert.deepEqual(await generate([...rejected, valid[0], valid[0], { title: valid[1], done: true }]), valid.slice(0, 2));
assert.equal(input.focus, "general");
assert.deepEqual(input.recent, {
  sleepCount: 1, sleepHours: 7.5, exerciseMinutes: 20, exerciseTypes: { 快走: 1 },
  nutritionCount: 1, foods: { 燕麦: 1, 鸡蛋: 1 }, meals: { 早餐: 1 }, mood: 3, triggers: { 考试: 1 }, coverage: 29
});
assert.doesNotMatch(JSON.stringify(input), /私有|骑行/);
const mixed = ["运动以后减 2 斤", "今晚睡够 8 小时", "根据记录诊断疲劳", valid[1]];
assert.deepEqual(await generate(mixed), [valid[1]], "逐条过滤量化承诺和诊断，保留合格行动");
assert.deepEqual(await generate(valid.slice(0, 3)), valid.slice(0, 3), "三条合法行动必须全部保留");
assert.deepEqual(await generate(valid, { focus: "emotion" }), valid.slice(0, 3));
assert.equal(input.focus, "emotion");
assert.deepEqual(await generate(["走".repeat(30)]), ["走".repeat(30)]);
for (const [focus, first] of [["sleep", "睡前 30 分钟"], ["emotion", "做 5 分钟"], ["general", "完成一次"]]) {
  const fallback = await generate(rejected, { focus });
  assert.equal(fallback.length, 3);
  assert(fallback[0].startsWith(first));
  assert.deepEqual(await generate(new Error("offline"), { focus }), fallback);
}
assert.deepEqual(snapshot.records, before);
assert.equal((await invoke("analyze_health_trend")).recent.exerciseMinutes, 20);
assert.equal((await invoke("query_health_records", { module: "body" })).rows.length, 1);
console.log("PASS: read-only seven-day aggregates, per-action checks, limit, metadata and all fallbacks");
