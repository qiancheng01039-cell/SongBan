import { DatabaseSync } from "node:sqlite";
import type { HealthRecordModule, HealthSnapshot } from "../shared/contracts";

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

export function emptySnapshot(): HealthSnapshot {
  return {
    schemaVersion: 1,
    records: Object.fromEntries(MODULES.map(module => [module, []])) as unknown as Record<HealthRecordModule, unknown[]>,
    generatedRecipes: [],
    profile: {},
    plan: null,
    reminders: {},
    mimo: { adapter: "offline-rules" },
    actions: [],
    memory: [],
    messages: []
  };
}

function isSnapshot(value: unknown): value is HealthSnapshot {
  const candidate = value as Partial<HealthSnapshot> | null;
  return Boolean(
    candidate &&
      candidate.schemaVersion === 1 &&
      candidate.records &&
      Array.isArray((candidate.records as Record<string, unknown>).body)
  );
}

function redact(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(redact);
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>)
        .filter(([key]) => !/api[_-]?key|secret|token/i.test(key))
        .map(([key, item]) => [key, redact(item)])
    );
  }
  return value;
}

export class SqliteHealthRepository {
  readonly db: DatabaseSync;

  constructor(readonly databasePath: string) {
    this.db = new DatabaseSync(databasePath);
    this.db.exec("PRAGMA journal_mode = WAL;");
    this.db.exec(`
      CREATE TABLE IF NOT EXISTS app_state (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        schema_version INTEGER NOT NULL,
        payload TEXT NOT NULL,
        updated_at TEXT NOT NULL
      );
    `);
    if (!this.load()) this.save(emptySnapshot());
  }

  load(): HealthSnapshot | null {
    const row = this.db
      .prepare("SELECT payload FROM app_state WHERE id = 1")
      .get() as { payload?: string } | undefined;
    if (!row?.payload) return null;
    try {
      const parsed = JSON.parse(row.payload) as unknown;
      return isSnapshot(parsed) ? parsed : null;
    } catch {
      return null;
    }
  }

  save(snapshot: HealthSnapshot): HealthSnapshot {
    if (!isSnapshot(snapshot)) throw new Error("数据结构不符合 HealthSnapshot v1");
    const safe = redact(snapshot) as HealthSnapshot;
    this.db
      .prepare(
        `INSERT INTO app_state (id, schema_version, payload, updated_at)
         VALUES (1, ?, ?, ?)
         ON CONFLICT(id) DO UPDATE SET
           schema_version = excluded.schema_version,
           payload = excluded.payload,
           updated_at = excluded.updated_at`
      )
      .run(1, JSON.stringify(safe), new Date().toISOString());
    return safe;
  }

  reset(clearSettings: () => void): HealthSnapshot {
    this.db.exec("PRAGMA secure_delete = ON; BEGIN IMMEDIATE;");
    const blank = emptySnapshot();
    try {
      this.save(blank);
      clearSettings();
      this.db.exec("COMMIT;");
    } catch (error) {
      this.db.exec("ROLLBACK;");
      throw error;
    }
    this.db.exec("PRAGMA wal_checkpoint(TRUNCATE);");
    return blank;
  }

  exportPayload(snapshot: HealthSnapshot): Record<string, unknown> {
    const safe = redact(snapshot) as HealthSnapshot;
    return {
      ...safe,
      exportedAt: new Date().toISOString(),
      dataPolicy: "local-electron"
    };
  }

  importPayload(raw: string, restoreFocus?: (rows: unknown) => void): HealthSnapshot {
    let parsed: unknown;
    try {
      parsed = JSON.parse(raw);
    } catch {
      throw new Error("JSON 文件无法解析");
    }
    if (!isSnapshot(parsed)) throw new Error("文件结构不符合 HealthSnapshot v1");
    const { focusEvents, ...snapshot } = parsed as HealthSnapshot & { focusEvents?: unknown };
    this.db.exec("BEGIN IMMEDIATE");
    try {
      restoreFocus?.(focusEvents);
      const result = this.save(snapshot);
      this.db.exec("COMMIT");
      return result;
    } catch (error) {
      this.db.exec("ROLLBACK");
      throw error;
    }
  }

  close(): void {
    this.db.close();
  }
}
