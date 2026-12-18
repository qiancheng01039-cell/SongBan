import { safeStorage } from "electron";
import { createHash, randomUUID } from "node:crypto";
import { isIPv4 } from "node:net";
import { connect } from "node:tls";
import { request, Agent } from "node:https";
import type { DatabaseSync } from "node:sqlite";
import { z } from "zod";
import { VoiceInbox, voiceAction } from "./voice-inbox";

const pose = z.enum(["sitting", "standing", "unknown", "away"]);
const activity = z.enum(["reading", "writing", "computer", "phone", "drink", "unknown"]);
const op = z.enum(["start", "pause", "resume", "end", "complete", "book", "later", "dismiss"]);
const event = z.object({
  seq: z.int().positive(), ts: z.int().positive().max(8640000000000000),
  session: z.string().max(32), task: z.string().max(48),
  kind: z.union([op, z.enum(["interval", "pose", "drink", "remind", "deadline", "book_closed",
    "cancel", "uncertain", "gap"])]),
  pose, activity, seconds: z.number().min(0).max(60)
});
const deviceId = z.string().regex(/^[a-f0-9]{32}$/);
const keySource = z.enum(["missing", "paired", "local"]);
const state = z.object({
  mode: z.enum(["running", "paused", "idle"]), task: z.string().max(48),
  session: z.string().max(32), pose, activity, seconds: z.int().nonnegative(),
  threshold: z.int().positive(), ringing: z.boolean(), remaining: z.int().nonnegative(),
  promise: z.enum(["", "book", "later"]), proposal: z.enum(["", "book", "later"]),
  vision: z.string().max(32), voice: z.string().max(32),
  voiceModel: z.enum(["", "o5", "o4.5"]).optional(),
  wake: z.enum(["off", "listening", "unavailable"]).optional(), mapKey: keySource.optional()
});
const page = z.object({
  device: deviceId, simulated: z.boolean(), events: z.array(event).max(100),
  high: z.int().nonnegative(), more: z.boolean(), state,
  voiceActions: z.array(voiceAction).max(25).default([])
});
const address = z.object({
  host: z.string().refine(value => isIPv4(value) &&
    /^(127\.0\.0\.1$|10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)/.test(value)),
  port: z.int().min(1024).max(65535), pin: z.string().regex(/^[A-F0-9]{16}$/)
});
const credentials = z.object({
  token: z.string().regex(/^[a-f0-9]{64}$/), device: deviceId, simulated: z.boolean()
});
type Address = z.infer<typeof address>;
type Link = Address & z.infer<typeof credentials>;
type Observation = z.infer<typeof event>;


function post(peer: Address, path: string, body: object, token?: string): Promise<unknown> {
  // 先比对屏幕上的证书指纹，再把连接交给 HTTP 层发送配对码或令牌。
  return new Promise((resolve, reject) => {
    const socket = connect({ host: peer.host, port: peer.port, rejectUnauthorized: false,
      minVersion: "TLSv1.2" });
    const timer = setTimeout(() => socket.destroy(new Error("松果 CAM 连接超时")), 4500);
    socket.once("close", () => clearTimeout(timer));
    socket.once("error", () => reject(new Error("设备离线，连接后将自动补传")));
    socket.once("secureConnect", () => {
      const cert = socket.getPeerCertificate().raw;
      const pin = cert && createHash("sha256").update(cert).digest("hex").slice(0, 16).toUpperCase();
      if (!pin || pin !== peer.pin) {
        socket.destroy();
        reject(new Error("证书指纹不匹配，请核对松果屏幕"));
        return;
      }
      const agent = new Agent({ keepAlive: false });
      agent.createConnection = () => socket;
      const payload = Buffer.from(JSON.stringify(body));
      const req = request({ agent, host: peer.host, port: peer.port, method: "POST", path,
        headers: { "Content-Type": "application/json", "Content-Length": payload.length,
          ...(token ? { Authorization: "Bearer " + token } : {}) } }, res => {
        let raw = "";
        res.setEncoding("utf8");
        res.on("error", () => reject(new Error("设备传输中断")));
        res.on("data", chunk => {
          raw += chunk;
          if (raw.length > 128000) res.destroy(new Error("数据过长"));
        });
        res.on("end", () => {
          if (res.statusCode === 403) return reject(new Error("配对已失效，请在设备上刷新配对码"));
          if (res.statusCode !== 200) return reject(new Error("设备状态已变化，请刷新后重试"));
          try { resolve(JSON.parse(raw)); }
          catch { reject(new Error("设备响应格式错误")); }
        });
      });
      req.on("error", () => reject(new Error("设备通信中断，请核对当前状态")));
      req.end(payload);
    });
  });
}

const labels: Record<string, string> = { reading: "阅读", writing: "书写", computer: "电脑",
  phone: "手机", sitting: "坐姿", standing: "站姿" };

function diary(rows: Observation[]) {
  const totals: Record<string, number> = {};
  for (const item of rows) {
    if (item.kind !== "interval") continue;
    for (const name of [item.pose, item.activity]) {
      if (name in labels) totals[name] = (totals[name] || 0) + item.seconds;
    }
  }
  const count = (kind: string) => rows.filter(item => item.kind === kind).length;
  const durations = Object.entries(totals).map(([name, seconds]) =>
    labels[name] + (seconds < 60 ? Math.floor(seconds) + " 秒" : Math.floor(seconds / 60) + " 分钟"));
  const text = rows.length ? [
    durations.join("、") || "有效时长待确认",
    "观察到饮水 " + count("drink") + " 次，休息提醒 " +
      (count("remind") + count("deadline") + count("book_closed")) + " 次",
    "确认完成 " + count("complete") + " 项任务",
    count("gap") ? "部分记录已过设备保留期" : ""
  ].filter(Boolean).join("。") + "。" : "今天还没有专注记录。";
  const advice = count("remind") ? "下一轮学习前把水杯放在手边，收到提醒时换个姿势，活动一下再继续。"
    : "接下来可以选一项学习任务，专注一段后留出几分钟休息。";
  return { text, advice, events: rows.filter(row => row.kind !== "interval").slice(-50).reverse() };
}

export class SongBan {
  private link?: Link;
  private generation = 0;
  private busy?: Promise<void>;
  private timer?: NodeJS.Timeout;
  private live?: z.infer<typeof state>;
  private error = "";
  private restoreError = false;
  private lastSync = 0;

  constructor(private db: DatabaseSync, private alert: () => void,
              private savedMapKey: () => string | undefined, private inbox: VoiceInbox) {
    db.exec("CREATE TABLE IF NOT EXISTS focus_events(device TEXT, seq INTEGER, ts INTEGER, data TEXT, simulated INTEGER, PRIMARY KEY(device,seq));" +
      "CREATE INDEX IF NOT EXISTS focus_day ON focus_events(simulated,ts);" +
      "CREATE TABLE IF NOT EXISTS focus_pair(id INTEGER PRIMARY KEY, secret BLOB);");
    db.exec("DELETE FROM focus_events WHERE simulated=1");
  }

  start() {
    const row = this.db.prepare("SELECT secret FROM focus_pair WHERE id=1").get();
    if (row) {
      try {
        this.link = address.extend(credentials.shape).parse(JSON.parse(
          safeStorage.decryptString(Buffer.from(row.secret as Uint8Array))));
      } catch { this.restoreError = true; }
    }
    this.timer = setInterval(() => {
      this.inbox.check();
      void this.refresh();
    }, 2000);
    this.inbox.check();
    void this.refresh();
  }

  stop() {
    clearInterval(this.timer);
    this.generation++;
    this.link = this.live = undefined;
  }

  reset() {
    this.inbox.reset();
    this.db.exec("DELETE FROM focus_pair; DELETE FROM focus_events");
    this.disconnect();
  }

  private disconnect() {
    this.generation++;
    this.link = this.live = undefined;
    this.error = "";
    this.restoreError = false;
    this.lastSync = 0;
  }

  private today(simulated: boolean) {
    const start = new Date();
    start.setHours(0, 0, 0, 0);
    const end = new Date(start);
    end.setDate(end.getDate() + 1);
    const rows = this.db.prepare("SELECT data FROM focus_events WHERE simulated=? AND ts>=? AND ts<? ORDER BY ts,seq")
      .all(Number(simulated), +start, +end);
    return diary(rows.map(row => JSON.parse(String(row.data))));
  }

  summary() {
    const day = this.today(false);
    return day.text + day.advice;
  }

  private async pull(command?: object) {
    const link = this.link;
    if (!link) return;
    const g = this.generation;
    let after = Number(this.db.prepare("SELECT max(seq) AS n FROM focus_events WHERE device=?")
      .get(link.device)?.n || 0);
    for (let batch = 0; batch < 10; batch++) {
      const voiceAfter = this.inbox.cursor(link.device);
      const raw = await post(link, "/v1/sync", { after, voiceAfter, ...command }, link.token);
      if (g !== this.generation) return;
      command = undefined;
      const data = page.parse(raw);
      if (link.device !== data.device || link.simulated !== data.simulated || data.high < after)
        throw new Error("设备身份或记录序号已变化，请重新配对");
      const save = this.db.prepare("INSERT OR IGNORE INTO focus_events VALUES(?,?,?,?,?)");
      const insert = (item: Observation) => {
        save.run(link.device, item.seq, item.ts, JSON.stringify(item), Number(link.simulated));
        after = item.seq;
      };
      this.db.exec("BEGIN IMMEDIATE");
      try {
        for (const item of data.events) {
          if (item.seq <= after || item.seq > data.high) throw new Error("设备记录顺序异常");
          if (item.seq > after + 1) this.gap(insert, item.seq - 1);
          insert(item);
        }
        if (!data.more && after < data.high) this.gap(insert, data.high);
        if (!link.simulated) this.inbox.receive(link.device, data.voiceActions);
        this.db.exec("COMMIT");
      } catch (error) {
        this.db.exec("ROLLBACK");
        throw error;
      }
      if (data.state.ringing && !this.live?.ringing) this.alert();
      this.live = data.state;
      this.lastSync = Date.now();
      this.error = "";
      if (!data.more) break;
    }
  }

  private gap(insert: (item: Observation) => void, seq: number) {
    insert({ kind: "gap", ts: Date.now(), seq, pose: "unknown", activity: "unknown",
      task: "", session: "", seconds: 0 });
  }

  private async refresh(command?: object): Promise<void> {
    if (this.busy) {
      if (!command) return;
      const generation = this.generation;
      await this.busy;
      if (this.generation !== generation) throw new Error("设备已更换");
      return this.refresh(command);
    }
    const g = this.generation;
    this.busy = this.pull(command).catch(err => {
      if (g !== this.generation) return;
      this.error = err instanceof z.ZodError ? "设备协议版本不匹配" : err.message;
    }).finally(() => { this.busy = undefined; });
    await this.busy;
    if (command && this.error) throw new Error(this.error);
  }

  private async configureMap(input: Record<string, unknown>) {
    const link = this.link;
    if (!link || link.simulated || link.device !== input.device || !this.live || this.error ||
        Date.now() - this.lastSync >= 7500) throw new Error("请先连接已配对的松果 CAM");
    if (!this.live.mapKey) throw new Error("请先将松果 CAM 上的松伴更新到 0.3.2");
    if (this.live.mapKey === "local") throw new Error("此设备的密钥由板端本地管理");
    if (this.live.mode !== "idle") throw new Error("请先结束本轮专注");
    const clear = input.source === "clear";
    let key: unknown;
    if (!clear) {
      if (input.source === "saved") {
        key = this.savedMapKey();
        if (!key) throw new Error("电脑未保存面壁官方服务的密钥，请手动填写");
      } else if (input.source === "manual" && typeof input.key === "string") {
        key = input.key.trim();
      }
      if (typeof key !== "string" || !/^[!-~]{1,512}$/.test(key)) throw new Error("请填写有效的面壁 MAP 密钥");
    }
    const reply = await post(link, "/v1/map-key", {
      device: link.device, op: clear ? "clear" : "save", key
    }, link.token);
    if (link !== this.link) throw new Error("设备已更换，请重新确认密钥状态");
    const result = z.object({ device: deviceId, mapKey: keySource }).safeParse(reply);
    if (!result.success || result.data.device !== link.device ||
        result.data.mapKey !== (clear ? "missing" : "paired")) throw new Error("设备未确认密钥状态");
    await this.busy;
    if (link !== this.link || !this.live) throw new Error("设备连接已变化");
    this.live.mapKey = result.data.mapKey;
  }

  async handle(raw: unknown) {
    const input = z.object({ action: z.string() }).passthrough().parse(raw);
    if (input.action === "pair") {
      const peer = address.extend({ code: z.string().regex(/^[0-9]{6}$/) }).safeParse(raw);
      if (!peer.success) throw new Error("请核对局域网地址、16 位指纹和 6 位配对码");
      if (!safeStorage.isEncryptionAvailable()) throw new Error("系统加密存储不可用");
      const g = this.generation;
      const { code, ...target } = peer.data;
      const auth = credentials.parse(await post(target, "/v1/pair", { code }));
      if (g !== this.generation) throw new Error("配对已取消");
      if (auth.simulated !== (target.host === "127.0.0.1")) throw new Error("设备类型与地址不符");
      const link = { ...target, ...auth };
      if (link.simulated && this.link && !this.link.simulated) throw new Error("请先断开实际设备");
      const encrypted = safeStorage.encryptString(JSON.stringify(link));
      if (!link.simulated) this.db.prepare("INSERT OR REPLACE INTO focus_pair VALUES(1,?)").run(encrypted);
      this.disconnect();
      this.link = link;
      await this.busy;
      await this.refresh();
    } else if (input.action === "configureMap") {
      await this.configureMap(input);
    } else if (input.action === "forget") {
      const previous = this.link;
      this.db.exec("DELETE FROM focus_pair");
      this.disconnect();
      if (previous) await post(previous, "/v1/forget", {}, previous.token).catch(() => {});
    } else if (input.action !== "view") {
      const action = op.parse(input.action);
      if (!this.link || !this.live || this.error) throw new Error("请等待设备重新连接");
      await this.refresh({ op: action, id: randomUUID(), session: this.live.session,
        task: z.string().max(48).parse(input.task ?? "") });
    }
    return {
      host: this.link?.host, simulated: this.link?.simulated, device: this.link?.device,
      online: Boolean(this.live && !this.error && Date.now() - this.lastSync < 7500),
      state: this.live, lastSync: this.lastSync,
      voiceSeq: this.link ? this.inbox.cursor(this.link.device) : 0, nextReminder: this.inbox.next(),
      error: this.restoreError ? "请重新配对" : this.error,
      diary: this.today(Boolean(this.link?.simulated))
    };
  }

  backup() {
    return this.db.prepare("SELECT device,data FROM focus_events WHERE simulated=0 ORDER BY device,seq")
      .all().map(row => ({ device: row.device, data: JSON.parse(String(row.data)) }));
  }

  restore(raw: unknown) {
    if (raw === undefined) return;
    const rows = z.array(z.object({ device: deviceId, data: event })).parse(raw);
    const insert = this.db.prepare("INSERT OR IGNORE INTO focus_events VALUES(?,?,?,?,0)");
    for (const { device, data } of rows)
      insert.run(device, data.seq, data.ts, JSON.stringify(data));
  }
}
