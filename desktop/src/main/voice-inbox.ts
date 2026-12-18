import { z } from "zod";
import type { HealthRecordModule, HealthSnapshot } from "../shared/contracts";
import type { SqliteHealthRepository } from "./db";
import { createRecord, durationMinutesFromText, exerciseTypeFromText } from "./health-records";

const common = {
  seq: z.int().positive(),
  ageMs: z.int().nonnegative().transform(age => Math.min(age, 48 * 3600000)),
  // 板端限制 120 个 Unicode 码点，一个码点最多占两个 UTF-16 单元。
  text: z.string().trim().min(1).max(240)
};
export const voiceAction = z.discriminatedUnion("category", [
  z.object({ ...common, category: z.literal("reminder"), minutes: z.int().min(1).max(1440) }),
  z.object({ ...common, category: z.enum(["meal", "water", "symptom", "sleep", "mood", "exercise", "note"]) })
]);
type VoiceAction = z.infer<typeof voiceAction>;
type RecordAction = Exclude<VoiceAction, { category: "reminder" }>;

function recordFields({ category, text }: RecordAction): [HealthRecordModule, Record<string, unknown>] {
  switch (category) {
    case "meal": {
      const meal = text.match(/早餐|早饭|午餐|午饭|晚餐|晚饭|加餐/)?.[0]?.replace("饭", "餐");
      return ["nutrition", { meal, foods: text }];
    }
    case "water": {
      const amount = text.match(/(\d+(?:\.\d+)?)\s*(毫升|ml|升|l)(?![a-z])/i);
      if (amount) {
        const ml = Number(amount[1]) * (/^(升|l)$/i.test(amount[2]) ? 1000 : 1);
        if (ml > 0 && ml <= 100000) return ["custom", { metric: "饮水量", value: ml, unit: "mL", note: text }];
      }
      return ["wellness", { topic: "生活习惯", habit: text }];
    }
    case "symptom": return ["wellness", { topic: "身体感受", note: text }];
    case "sleep": return ["sleep", { note: text }];
    case "mood": return ["mind", { trigger: text, note: text }];
    case "exercise": {
      const exerciseType = exerciseTypeFromText(text);
      const duration = durationMinutesFromText(text);
      return ["body", { exerciseType: exerciseType ?? text, duration, plan: exerciseType ? text : undefined }];
    }
    case "note": return ["wellness", { topic: "随手记", note: text }];
  }
}

export class VoiceInbox {
  constructor(private repository: SqliteHealthRepository,
              private notify: (title: string, body: string) => boolean) {
    repository.db.exec(`
      CREATE TABLE IF NOT EXISTS voice_sync(device TEXT PRIMARY KEY, seq INTEGER NOT NULL);
      CREATE TABLE IF NOT EXISTS voice_reminders(
        device TEXT, seq INTEGER, due INTEGER NOT NULL, message TEXT NOT NULL, PRIMARY KEY(device,seq)
      );
    `);
  }

  cursor(device: string) {
    return Number(this.repository.db.prepare("SELECT seq FROM voice_sync WHERE device=?").get(device)?.seq ?? 0);
  }

  // 与本批专注事件共用事务。板端时钟可能偏移，按消息已过去的时长换算电脑时间。
  receive(device: string, items: VoiceAction[], now = Date.now()) {
    if (!items.length) return;
    const db = this.repository.db;
    let after = this.cursor(device);
    let snapshot: HealthSnapshot | undefined;
    for (const item of items) {
      if (item.seq <= after) continue;
      const ts = now - item.ageMs;
      if (item.category === "reminder") {
        db.prepare("INSERT OR IGNORE INTO voice_reminders VALUES(?,?,?,?)")
          .run(device, item.seq, ts + item.minutes * 60000, item.text);
      } else {
        snapshot ??= this.repository.load() ?? undefined;
        if (!snapshot) throw new Error("健康记录暂时无法读取");
        const date = new Date(ts);
        const day = new Date(ts - date.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
        const [module, fields] = recordFields(item);
        const id = `songban-${device}-${item.seq}`;
        snapshot.records[module] ??= [];
        if (!snapshot.records[module].some(row => (row as { id?: string })?.id === id)) {
          createRecord(snapshot, module, { ...fields, date: day, source: "松果语音" }, id);
        }
      }
      after = item.seq;
    }
    if (snapshot) this.repository.save(snapshot);
    db.prepare("INSERT OR REPLACE INTO voice_sync(device,seq) VALUES(?,?)").run(device, after);
  }

  check(now = Date.now()) {
    const db = this.repository.db;
    const due = db.prepare("SELECT device,seq,message FROM voice_reminders WHERE due<=? ORDER BY due").all(now);
    for (const row of due) {
      if (this.notify("松伴 · 定时提醒", String(row.message))) {
        db.prepare("DELETE FROM voice_reminders WHERE device=? AND seq=?").run(row.device, row.seq);
      }
    }
  }

  next() {
    return this.repository.db.prepare("SELECT due,message FROM voice_reminders ORDER BY due LIMIT 1").get();
  }

  reset() {
    this.repository.db.exec("DELETE FROM voice_reminders; DELETE FROM voice_sync;");
  }
}
