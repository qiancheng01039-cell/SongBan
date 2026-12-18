import { randomUUID } from "node:crypto";
import type { HealthSnapshot } from "../shared/contracts";
import { localDate } from "./agent-runtime";

interface PeriodConfig {
  expectedDate: string;
  cycleLength: number;
  periodLength: number;
  reminderLeadDays: number;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value && typeof value === "object" && !Array.isArray(value));
}

function dayDifference(from: string, to: string): number {
  return Math.round((Date.parse(`${to}T00:00:00Z`) - Date.parse(`${from}T00:00:00Z`)) / 86_400_000);
}

function addDays(date: string, days: number): string {
  const value = new Date(`${date}T00:00:00Z`);
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
}

export function resolvePeriodConfig(snapshot: HealthSnapshot): PeriodConfig | null {
  const configured = snapshot.reminders?.periodCareConfig;
  if (isRecord(configured) && typeof configured.expectedDate === "string") {
    return {
      expectedDate: configured.expectedDate,
      cycleLength: Number.isFinite(Number(configured.cycleLength)) ? Number(configured.cycleLength) : 28,
      periodLength: Number.isFinite(Number(configured.periodLength)) ? Number(configured.periodLength) : 5,
      reminderLeadDays: Number.isFinite(Number(configured.reminderLeadDays)) ? Number(configured.reminderLeadDays) : 0
    };
  }
  const records = snapshot.records.period.filter(isRecord).sort((a, b) => String(a.date).localeCompare(String(b.date)));
  const last = records.at(-1);
  if (!last || typeof last.date !== "string") return null;
  const expectedDate = typeof last.expectedDate === "string" ? last.expectedDate : last.date;
  return {
    expectedDate,
    cycleLength: Number.isFinite(Number(last.cycleLength)) ? Number(last.cycleLength) : 28,
    periodLength: Number.isFinite(Number(last.periodLength)) ? Number(last.periodLength) : 5,
    reminderLeadDays: Number.isFinite(Number(last.reminderLeadDays)) ? Number(last.reminderLeadDays) : 1
  };
}

export class PeriodReminderService {
  private timer: NodeJS.Timeout | null = null;

  constructor(
    private readonly loadSnapshot: () => HealthSnapshot,
    private readonly saveSnapshot: (snapshot: HealthSnapshot) => HealthSnapshot,
    private readonly notify: (title: string, body: string) => boolean
  ) {}

  async check(): Promise<boolean> {
    const snapshot = this.loadSnapshot();
    if (snapshot.reminders?.period === false) return false;
    const config = resolvePeriodConfig(snapshot);
    if (!config) return false;
    const today = localDate(0);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(config.expectedDate) || !Number.isFinite(Date.parse(config.expectedDate))) return false;
    const reminderDate = addDays(config.expectedDate, -config.reminderLeadDays);
    const daysUntil = dayDifference(today, config.expectedDate);
    const daysSinceReminder = dayDifference(reminderDate, today);
    if (daysSinceReminder < 0 || daysSinceReminder > 14) return false;
    const events = Array.isArray(snapshot.reminders.periodCareEvents) ? snapshot.reminders.periodCareEvents : [];
    const alreadyRecorded = events.some(event =>
      isRecord(event) && event.expectedDate === config.expectedDate && event.dueDate === reminderDate
    );
    if (alreadyRecorded) return false;

    const careMessage = daysUntil <= 0
      ? "今天记得照顾好自己，按需要休息并记录感受。"
      : "经期预计临近，可以提前准备常用物品，并给自己留一点休息时间。";
    const title = daysUntil <= 0 ? "经期关怀提醒" : "经期准备提醒";
    const delivered = this.notify(title, careMessage);
    const event = {
      id: `period-care-${randomUUID()}`,
      expectedDate: config.expectedDate,
      dueDate: reminderDate,
      status: delivered ? "delivered" : "recorded",
      careMessage,
      createdAt: new Date().toISOString(),
      missed: daysSinceReminder > 1
    };
    snapshot.reminders = {
      ...(snapshot.reminders || {}),
      periodCareEvents: [...events, event].slice(-20)
    };
    snapshot.messages.push({
      id: `msg-${randomUUID()}`,
      role: "system",
      text: careMessage,
      citations: [`预计日期 ${config.expectedDate}`, "经期关怀提醒"],
      mode: "offline",
      createdAt: new Date().toISOString()
    });
    this.saveSnapshot(snapshot);
    return true;
  }

  start(): void {
    void this.check();
    if (this.timer) clearInterval(this.timer);
    this.timer = setInterval(() => void this.check(), 6 * 60 * 60 * 1000);
    this.timer.unref();
  }

  stop(): void {
    if (this.timer) clearInterval(this.timer);
    this.timer = null;
  }
}
