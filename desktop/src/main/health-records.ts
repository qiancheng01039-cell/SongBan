import { randomUUID } from "node:crypto";
import type { HealthRecordModule, HealthSnapshot, PendingAgentOperation } from "../shared/contracts";

const MODULES: HealthRecordModule[] = [
  "body",
  "nutrition",
  "wellness",
  "mind",
  "sleep",
  "checkup",
  "period",
  "finance",
  "custom"
];

const TEXT_FIELDS: Record<HealthRecordModule, string[]> = {
  body: ["exerciseType", "intensity", "plan"],
  nutrition: ["meal", "foods", "quality", "recommendation"],
  wellness: ["topic", "habit", "method", "note"],
  mind: ["mood", "energy", "trigger", "practice", "note"],
  sleep: ["bedtime", "wakeTime", "quality", "note"],
  checkup: ["person", "item", "result", "status", "note"],
  period: ["phase", "flow", "symptom", "note"],
  finance: ["kind", "category", "item", "note"],
  custom: ["metric", "unit", "note"]
};

const NUMBER_FIELDS: Record<HealthRecordModule, string[]> = {
  body: ["height", "weight", "distance", "calories", "avgHeartRate", "duration"],
  nutrition: ["calories"],
  wellness: [],
  mind: ["mood", "energy"],
  sleep: ["quality"],
  checkup: [],
  period: ["cycleLength", "periodLength", "reminderLeadDays"],
  finance: ["amount"],
  custom: ["value", "target"]
};

const DATE_FIELDS = ["date", "expectedDate"];

const RANGES: Record<string, [number, number]> = {
  height: [100, 230],
  weight: [20, 400],
  distance: [-1000, 1000],
  calories: [0, 20000],
  avgHeartRate: [20, 260],
  duration: [0, 1440],
  mood: [1, 5],
  energy: [1, 5],
  quality: [1, 5],
  cycleLength: [21, 45],
  periodLength: [2, 10],
  reminderLeadDays: [0, 7],
  amount: [-100000000, 100000000],
  value: [-1000000000, 1000000000],
  target: [-1000000000, 1000000000]
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === "object" && !Array.isArray(value));
}

export function durationMinutesFromText(text: string): number | null {
  const hourMatch = text.match(/(\d+(?:\.\d+)?)\s*(?:个)?\s*(?:小时|钟头|h)/i);
  const minuteMatch = text.match(/(\d+(?:\.\d+)?)\s*(?:分钟|min)/i);
  const shorthandMinuteMatch = text.match(/(\d+(?:\.\d+)?)\s*分(?!钟)/i);
  const hours = hourMatch ? Number(hourMatch[1]) : 0;
  const minutes = minuteMatch ? Number(minuteMatch[1]) : shorthandMinuteMatch ? Number(shorthandMinuteMatch[1]) : 0;
  const total = Math.round(hours * 60 + minutes);
  return total > 0 && total <= 1440 ? total : null;
}

export function exerciseTypeFromText(text: string): string | null {
  if (/骑\s*行|骑\s*车|自行车/.test(text)) return "骑行";
  if (/跑步|慢跑|夜跑/.test(text)) return "跑步";
  if (/快走|步行|走路|散步/.test(text)) return "步行";
  if (/游泳/.test(text)) return "游泳";
  if (/瑜伽/.test(text)) return "瑜伽";
  if (/跳绳/.test(text)) return "跳绳";
  if (/力量|健身|举重|深蹲/.test(text)) return "力量训练";
  if (/羽毛球/.test(text)) return "羽毛球";
  if (/篮球/.test(text)) return "篮球";
  if (/足球/.test(text)) return "足球";
  if (/爬山|登山|徒步/.test(text)) return "徒步";
  return /运动|锻炼|训练/.test(text) ? "运动" : null;
}

export function normalizeAgentRecordInput(
  module: HealthRecordModule,
  data: Record<string, unknown>
): { module: HealthRecordModule; data: Record<string, unknown> } {
  const normalized = { ...data };
  const text = [normalized.exerciseType, normalized.plan, normalized.note, normalized.habit, normalized.method]
    .map(value => String(value || ""))
    .join(" ");
  const exerciseType = String(normalized.exerciseType || "").trim() || exerciseTypeFromText(text);
  const parsedDuration = durationMinutesFromText(text);
  const hasDuration = normalized.duration !== undefined && normalized.duration !== null && normalized.duration !== "";
  const isExercise = Boolean(exerciseType || hasDuration || parsedDuration);
  if (!isExercise) return { module, data: normalized };

  if (exerciseType) normalized.exerciseType = exerciseType;
  if (!hasDuration && parsedDuration !== null) normalized.duration = parsedDuration;
  if (normalized.intensity === undefined || normalized.intensity === "") normalized.intensity = "中";
  if (normalized.plan === undefined || normalized.plan === "") normalized.plan = "Agent 自然语言录入";
  return { module: "body", data: normalized };
}

function isDate(value: unknown): value is string {
  return typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(`${value}T00:00:00Z`));
}

function optionalDate(value: unknown): string | "" {
  return value === undefined || value === null || value === "" ? "" : isDate(value) ? value : "";
}

function validateRecord(module: HealthRecordModule, input: Record<string, unknown>): Record<string, unknown> {
  if (!MODULES.includes(module)) throw new Error("记录模块无效");
  const result: Record<string, unknown> = {};
  for (const field of DATE_FIELDS) {
    if (input[field] !== undefined) {
      if (!isDate(input[field])) throw new Error(`${field} 必须是有效日期`);
      result[field] = input[field];
    }
  }
  if (!result.date) throw new Error("date 必填");
  for (const field of TEXT_FIELDS[module]) {
    if (input[field] !== undefined && input[field] !== null) result[field] = String(input[field]).trim();
  }
  for (const field of NUMBER_FIELDS[module]) {
    if (input[field] === undefined || input[field] === null || input[field] === "") continue;
    const raw = Number(input[field]);
    const [min, max] = RANGES[field] ?? [-Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER];
    if (!Number.isFinite(raw) || raw < min || raw > max) throw new Error(`${field} 必须在 ${min} 到 ${max} 之间`);
    result[field] = raw;
  }
  for (const [key, value] of Object.entries(input)) {
    if (!(key in result) && ["id", "createdAt", "updatedAt", "source", "externalId", "importedAt", "sourceMeta"].includes(key)) {
      result[key] = value;
    }
  }
  const meaningful = Object.keys(result).some(key => !["date", "expectedDate"].includes(key) && result[key] !== "");
  if (!meaningful) throw new Error("请至少填写一项记录内容");
  return result;
}

export function createRecord(
  snapshot: HealthSnapshot,
  module: HealthRecordModule,
  data: Record<string, unknown>,
  id = `${module}-${randomUUID()}`
): Record<string, unknown> {
  const record = { id, ...validateRecord(module, data), createdAt: new Date().toISOString() };
  snapshot.records[module].push(record);
  return record;
}

export function updateRecord(
  snapshot: HealthSnapshot,
  module: HealthRecordModule,
  recordId: string,
  patch: Record<string, unknown>
): Record<string, unknown> {
  const rows = snapshot.records[module];
  const index = rows.findIndex(row => isRecord(row) && row.id === recordId);
  if (index < 0) throw new Error("找不到要修改的记录");
  const previous = rows[index] as Record<string, unknown>;
  const merged = validateRecord(module, { ...previous, ...patch, id: previous.id });
  rows[index] = { ...previous, ...merged, id: previous.id, updatedAt: new Date().toISOString() };
  return rows[index] as Record<string, unknown>;
}

export function deleteRecord(snapshot: HealthSnapshot, module: HealthRecordModule, recordId: string): Record<string, unknown> {
  const rows = snapshot.records[module];
  const index = rows.findIndex(row => isRecord(row) && row.id === recordId);
  if (index < 0) throw new Error("找不到要删除的记录");
  return rows.splice(index, 1)[0] as Record<string, unknown>;
}

export function findRecord(snapshot: HealthSnapshot, module: HealthRecordModule, recordId: string): Record<string, unknown> | null {
  return (snapshot.records[module].find(row => isRecord(row) && row.id === recordId) as Record<string, unknown>) || null;
}

export function summarizeSnapshot(snapshot: HealthSnapshot): Record<string, unknown> {
  const counts = Object.fromEntries(MODULES.map(module => [module, snapshot.records[module].length]));
  const bodyRows = snapshot.records.body.filter(isRecord);
  const latestBody = bodyRows[bodyRows.length - 1] as Record<string, unknown> | undefined;
  const sleepRows = snapshot.records.sleep.filter(isRecord);
  const latestSleep = sleepRows[sleepRows.length - 1] as Record<string, unknown> | undefined;
  return {
    counts,
    profile: snapshot.profile,
    latestBody,
    latestSleep,
    memory: snapshot.memory.slice(-8),
    actions: snapshot.actions.slice(-8),
    periodRecords: snapshot.records.period.slice(-4),
    reminders: snapshot.reminders
  };
}

export function describeRecord(module: HealthRecordModule, record: Record<string, unknown>): string {
  const date = optionalDate(record.date) || "未指定日期";
  const values = Object.entries(record)
    .filter(([key, value]) => !["id", "createdAt", "updatedAt", "source", "externalId", "importedAt", "sourceMeta", "date"].includes(key) && value !== "")
    .slice(0, 4)
    .map(([key, value]) => `${key}=${String(value)}`)
    .join(", ");
  return `${date} ${module}：${values || "记录已保存"}`;
}

export function buildPendingOperation(
  kind: PendingAgentOperation["kind"],
  module: HealthRecordModule,
  description: string,
  input: { recordId?: string; data?: Record<string, unknown>; patch?: Record<string, unknown> }
): PendingAgentOperation {
  return {
    token: randomUUID(),
    kind,
    module,
    description,
    recordId: input.recordId,
    data: input.data,
    patch: input.patch
  };
}
