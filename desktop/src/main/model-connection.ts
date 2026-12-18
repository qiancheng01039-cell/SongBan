import { safeStorage } from "electron";
import { createHash, randomUUID } from "node:crypto";
import { existsSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { isIP } from "node:net";
import type { AgentConfigStatus, AgentConnectionInput, AgentConnectionResult, ModelRuntimeConfig } from "../shared/contracts";

interface StoredConnection {
  baseUrl: string;
  modelId: string;
  encryptedKey?: string;
  shareHealth: boolean;
  connection?: AgentConnectionResult;
}

const EMPTY: StoredConnection = { baseUrl: "", modelId: "", shareHealth: false };

function isLocal(url: URL): boolean {
  if (url.hostname === "localhost" || url.hostname === "[::1]") return true;
  return isIP(url.hostname) === 4 && url.hostname.startsWith("127.");
}

function normalize(input: AgentConnectionInput): Pick<StoredConnection, "baseUrl" | "modelId"> {
  if (typeof input?.baseUrl !== "string" || typeof input.modelId !== "string") throw new Error("请填写服务地址和模型 ID");
  const modelId = input.modelId.trim();
  const address = input.baseUrl.trim();
  if (!address && !modelId) return { baseUrl: "", modelId: "" };
  if (!address || !modelId || modelId.length > 150 || /\s/.test(modelId)) throw new Error("请同时填写有效的服务地址和模型 ID");
  let url: URL;
  try {
    url = new URL(address);
  } catch {
    throw new Error("服务地址格式有误，请填写 OpenAI 兼容的 Base URL");
  }
  if (url.username || url.password || url.search || url.hash ||
      (url.protocol !== "https:" && !(url.protocol === "http:" && isLocal(url)))) {
    throw new Error("远程服务请使用 HTTPS。本机服务可以使用 HTTP");
  }
  const path = url.pathname.replace(/\/+$/, "").replace(/\/chat\/completions$/, "");
  return { baseUrl: url.origin + (url.hostname === "api.modelbest.cn" && !path ? "/v1" : path), modelId };
}

function readJson(path: string): unknown {
  return JSON.parse(readFileSync(path, "utf8"));
}

export class ModelConnection {
  private readonly path: string;
  private readonly legacyPath: string;
  private lastTest?: { fingerprint: string; result: AgentConnectionResult };
  private resetVersion = 0;

  constructor(userData: string) {
    this.path = join(userData, "model-connection.json");
    this.legacyPath = join(userData, "agent-config.json");
  }

  private read(): StoredConnection {
    try {
      if (existsSync(this.path)) {
        const stored = readJson(this.path) as StoredConnection;
        return { ...stored, ...normalize(stored) };
      }
      const legacy = readJson(this.legacyPath) as AgentConnectionInput;
      return { ...EMPTY, ...normalize(legacy) };
    } catch {
      return EMPTY;
    }
  }

  private key(stored: StoredConnection): string | undefined {
    if (!stored.encryptedKey || !safeStorage.isEncryptionAvailable()) return undefined;
    try {
      return safeStorage.decryptString(Buffer.from(stored.encryptedKey, "base64"));
    } catch {
      return undefined;
    }
  }

  private write(stored: StoredConnection): void {
    const stage = this.path + "." + randomUUID();
    try {
      writeFileSync(stage, JSON.stringify(stored, null, 2), { encoding: "utf8", flag: "wx" });
      renameSync(stage, this.path);
    } finally {
      rmSync(stage, { force: true });
    }
  }

  private toRuntime(stored: StoredConnection, key = this.key(stored)): ModelRuntimeConfig {
    const { baseUrl, modelId } = stored;
    return {
      baseUrl,
      modelId,
      apiKey: key,
      enabled: Boolean(baseUrl && modelId && (key || isLocal(new URL(baseUrl)))),
      shareHealth: stored.shareHealth === true,
      supportsTools: stored.connection?.supportsTools === true
    };
  }

  runtime(input?: AgentConnectionInput): ModelRuntimeConfig {
    const stored = this.read();
    if (!input) return this.toRuntime(stored);
    const draft = normalize(input);
    const key = input.clearApiKey ? undefined : input.apiKey?.trim() || (draft.baseUrl === stored.baseUrl ? this.key(stored) : undefined);
    return this.toRuntime({ ...EMPTY, ...draft, shareHealth: input.shareHealth === true }, key);
  }

  savedMapKey(): string | undefined {
    const stored = this.read();
    if (stored.baseUrl !== "https://api.modelbest.cn/v1") return undefined;
    return this.key(stored);
  }

  status(): AgentConfigStatus {
    const stored = this.read();
    const { baseUrl, modelId, enabled, shareHealth, apiKey } = this.toRuntime(stored);
    return {
      baseUrl, modelId, enabled, shareHealth,
      adapter: baseUrl ? "openai-compatible" : "offline-rules",
      hasApiKey: Boolean(apiKey),
      keySource: apiKey ? "secure-storage" : "none",
      secureStorageAvailable: safeStorage.isEncryptionAvailable(),
      connection: enabled ? stored.connection : undefined
    };
  }

  private fingerprint(config: ModelRuntimeConfig): string {
    return createHash("sha256").update(JSON.stringify([config.baseUrl, config.modelId, config.apiKey])).digest("hex");
  }

  save(input: AgentConnectionInput): AgentConfigStatus {
    const previous = this.read();
    const config = this.runtime(input);
    if (input.apiKey?.trim() && !input.clearApiKey && !config.baseUrl) throw new Error("保存密钥前请填写服务地址");
    let encryptedKey = config.baseUrl && config.apiKey ? previous.encryptedKey : undefined;
    if (input.apiKey?.trim() && config.apiKey && !input.clearApiKey) {
      if (!safeStorage.isEncryptionAvailable()) throw new Error("Windows 安全存储不可用，密钥未保存");
      encryptedKey = safeStorage.encryptString(config.apiKey).toString("base64");
    }
    const sameEndpoint = config.baseUrl === previous.baseUrl && config.modelId === previous.modelId;
    const fingerprint = this.fingerprint(config);
    const unchanged = fingerprint === this.fingerprint(this.toRuntime(previous));
    this.write({
      baseUrl: config.baseUrl,
      modelId: config.modelId,
      encryptedKey,
      shareHealth: Boolean(config.baseUrl && input.shareHealth && (sameEndpoint || !previous.baseUrl)),
      connection: this.lastTest?.fingerprint === fingerprint ? this.lastTest.result : unchanged ? previous.connection : undefined
    });
    return this.status();
  }

  reset(): void {
    rmSync(this.legacyPath, { force: true });
    this.write(EMPTY);
    this.lastTest = undefined;
    this.resetVersion += 1;
  }

  async test(input: AgentConnectionInput | undefined, invoke: (config: ModelRuntimeConfig) => Promise<AgentConnectionResult>): Promise<AgentConnectionResult> {
    const resetVersion = this.resetVersion;
    let config: ModelRuntimeConfig;
    try {
      config = this.runtime(input);
    } catch (error) {
      return { ok: false, message: error instanceof Error ? error.message : "服务地址或模型 ID 有误" };
    }
    const result = await invoke(config);
    if (resetVersion !== this.resetVersion) return result;
    const fingerprint = this.fingerprint(config);
    this.lastTest = { fingerprint, result };
    const current = this.read();
    if (config.enabled && fingerprint === this.fingerprint(this.toRuntime(current))) this.write({ ...current, connection: result });
    return result;
  }
}
