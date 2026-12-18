// 使用临时健康库和虚拟时钟，不触发 Windows 通知。
import assert from "node:assert/strict";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { buildSync } from "esbuild";

const folder = mkdtempSync(join(tmpdir(), "songban-voice-"));
const bundle = join(folder, "main.cjs");
const database = join(folder, "test.sqlite");
let repo;
try {
  buildSync({
    stdin: {
      contents: 'export * from "./voice-inbox"; export { SqliteHealthRepository } from "./db";',
      loader: "ts",
      resolveDir: join(import.meta.dirname, "../src/main")
    },
    platform: "node", format: "cjs", bundle: true, outfile: bundle
  });
  const { VoiceInbox, voiceAction, SqliteHealthRepository } = (await import(pathToFileURL(bundle))).default;
  const notices = [];
  const notify = (_, body) => { notices.push(body); return true; };
  repo = new SqliteHealthRepository(database);
  const legacy = repo.load();
  delete legacy.records.wellness;
  repo.save(legacy);
  let inbox = new VoiceInbox(repo, notify);
  const at = new Date(2026, 11, 18, 0, 1).getTime();
  const items = [
    { category: "reminder", minutes: 10, text: "休息" },
    { category: "reminder", minutes: 20, text: "喝水" },
    { category: "meal", text: "晚饭吃牛肉面" },
    { category: "water", text: "喝了0.3升水" },
    { category: "water", text: "喝了一杯水" },
    { category: "symptom", text: "肩膀有点酸" },
    { category: "sleep", text: "最近睡眠断断续续" },
    { category: "mood", text: "心情很好" },
    { category: "exercise", text: "跑步20分钟" },
    { category: "note", text: "周末去图书馆" }
  ].map((item, i) => voiceAction.parse({ ...item, seq: i + 1, ageMs: 120000 }));
  assert.throws(() => voiceAction.parse({ ...items[0], minutes: -1 }));
  repo.db.exec("BEGIN IMMEDIATE");
  inbox.receive("demo", items, at);
  repo.db.exec("ROLLBACK");
  assert.equal(inbox.cursor("demo"), 0);
  assert.equal(inbox.next(), undefined);
  inbox.receive("demo", items, at);
  inbox.receive("demo", items, at + 10000);
  assert.equal(inbox.cursor("demo"), items.length);
  const records = repo.load().records;
  assert.equal(records.nutrition[0].meal, "晚餐");
  assert.equal(records.nutrition[0].date, "2026-12-17");
  assert.equal(records.custom[0].value, 300);
  assert.deepEqual(records.wellness.map(row => row.topic), ["生活习惯", "身体感受", "随手记"]);
  assert.equal(records.wellness[1].note, "肩膀有点酸");
  assert.equal(records.wellness[1].habit, undefined);
  assert.equal(records.sleep[0].note, "最近睡眠断断续续");
  assert.equal(records.mind[0].trigger, "心情很好");
  assert.equal(records.body[0].exerciseType, "跑步");
  assert.equal(records.body[0].duration, 20);
  assert.equal(records.body[0].intensity, undefined);
  assert.equal(Object.values(records).flat().length, 8);
  repo.close();
  repo = new SqliteHealthRepository(database);
  inbox = new VoiceInbox(repo, notify);
  const first = at + 8 * 60000;
  assert.equal(inbox.next().due, first);
  inbox.check(first - 1);
  assert.deepEqual(notices, []);
  new VoiceInbox(repo, () => false).check(first);
  inbox.check(first);
  inbox.check(first + 1000);
  assert.deepEqual(notices, ["休息"]);
  inbox.check(at + 18 * 60000);
  inbox.check(at + 20 * 60000);
  assert.deepEqual(notices, ["休息", "喝水"]);
  assert.equal(inbox.next(), undefined);
  console.log("语音分类、跨日补同步、回滚、去重与重启后提醒通过");
} finally {
  repo?.close();
  rmSync(folder, { recursive: true, force: true });
}
