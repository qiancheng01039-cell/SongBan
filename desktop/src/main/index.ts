import { app, BrowserWindow, dialog, ipcMain, Notification, safeStorage, shell } from "electron";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import type {
  AgentChatProgress,
  AgentConnectionInput,
  MealPlannerInput,
  MealSuggestionInput,
  AgentReply,
  HealthSnapshot
} from "../shared/contracts";
import { HealthAgentRuntime } from "./agent-runtime";
import { SongBan } from "./songban";
import { VoiceInbox } from "./voice-inbox";
import { emptySnapshot, SqliteHealthRepository } from "./db";
import { PeriodReminderService } from "./period-reminders";
import { ModelConnection } from "./model-connection";
import { mergeSnapshot } from "./snapshot-changes";
import { mealRecipes, planMeals } from "./meal-planner";

app.setPath("userData", process.env.GUARDIAN_HEALTH_USER_DATA ||
  join(app.getPath("appData"), app.isPackaged ? "Guardian of Your Health" : "guardian-health-desktop"));

app.disableHardwareAcceleration();
app.commandLine.appendSwitch("disable-gpu-sandbox");
mkdirSync(app.getPath("userData"), { recursive: true });

const databasePath = join(app.getPath("userData"), "guardian-health.sqlite3");
const repository = new SqliteHealthRepository(databasePath);
const connection = new ModelConnection(app.getPath("userData"));
const songBan = new SongBan(repository.db,
  () => showNotification("松伴 · 休息一下", "换个姿势，活动一下吧。"),
  () => connection.savedMapKey(), new VoiceInbox(repository, showNotification));
let mainWindow: BrowserWindow | null = null;
let dataGeneration = 0;
const loadSnapshot = () => repository.load() ?? emptySnapshot();
const agentRuntime = new HealthAgentRuntime({
  getFocusSummary: () => songBan.summary(),
  getSnapshot: loadSnapshot,
  saveSnapshot: snapshot => repository.save(snapshot),
  commitSnapshot: (base, snapshot, generation) => {
    if (generation !== dataGeneration) throw new Error("健康数据已重新载入，请重新提交请求");
    return repository.save(mergeSnapshot(base, snapshot, loadSnapshot()));
  },
  getDataGeneration: () => dataGeneration,
  getAgentConfig: () => connection.runtime()
});

function showNotification(title: string, body: string): boolean {
  if (!Notification.isSupported()) return false;
  const notification = new Notification({ title, body });
  notification.on("click", () => {
    if (!mainWindow) return;
    if (mainWindow.isMinimized()) mainWindow.restore();
    mainWindow.show();
    mainWindow.focus();
  });
  notification.show();
  return true;
}

const reminderService = new PeriodReminderService(
  () => repository.load() ?? emptySnapshot(),
  snapshot => repository.save(snapshot),
  showNotification
);

function createWindow(): void {
  mainWindow = new BrowserWindow({
    width: 1440,
    height: 900,
    minWidth: 1024,
    minHeight: 700,
    show: false,
    backgroundColor: "#f7faf8",
    webPreferences: {
      preload: join(__dirname, "../preload/index.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: false,
      webSecurity: true,
      allowRunningInsecureContent: false
    }
  });

  mainWindow.once("ready-to-show", () => mainWindow?.show());
  mainWindow.on("closed", () => {
    mainWindow = null;
  });
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (url.startsWith("https://")) void shell.openExternal(url);
    return { action: "deny" };
  });

  if (process.env.VITE_DEV_SERVER_URL) {
    void mainWindow.loadURL(process.env.VITE_DEV_SERVER_URL);
  } else {
    void mainWindow.loadFile(join(__dirname, "../renderer/index.html"));
  }
}

function registerIpc(): void {
  ipcMain.handle("focus:device", (_event, input) => songBan.handle(input));
  ipcMain.handle("health:getStatus", () => ({
    schemaVersion: 1 as const,
    databasePath,
    secureStorageAvailable: safeStorage.isEncryptionAvailable()
  }));

  ipcMain.handle("health:loadSnapshot", (): HealthSnapshot => repository.load() ?? emptySnapshot());
  ipcMain.handle("health:saveSnapshot", (_event, snapshot: HealthSnapshot): HealthSnapshot => repository.save(snapshot));
  ipcMain.handle("health:saveSnapshotChanges", (_event, input: { base: HealthSnapshot; snapshot: HealthSnapshot }) =>
    repository.save(mergeSnapshot(input.base, input.snapshot, loadSnapshot())));
  ipcMain.handle("health:resetSnapshot", (): HealthSnapshot => {
    const reset = repository.reset(() => {
      connection.reset();
      songBan.reset();
    });
    dataGeneration += 1;
    agentRuntime.clearOperations();
    return reset;
  });
  ipcMain.handle("health:checkPeriodReminders", (): Promise<boolean> => reminderService.check());

  ipcMain.handle("health:exportSnapshot", async () => {
    const result = await dialog.showSaveDialog({
      title: "导出健康数据",
      defaultPath: `guardian-health-${new Date().toISOString().slice(0, 10)}.json`,
      filters: [{ name: "JSON", extensions: ["json"] }]
    });
    if (result.canceled || !result.filePath) return null;
    writeFileSync(
      result.filePath,
      JSON.stringify({ ...repository.exportPayload(loadSnapshot()), focusEvents: songBan.backup() }, null, 2),
      "utf8"
    );
    return result.filePath;
  });

  ipcMain.handle("health:importSnapshot", async () => {
    const result = await dialog.showOpenDialog({
      title: "恢复健康数据",
      filters: [{ name: "JSON", extensions: ["json"] }],
      properties: ["openFile"]
    });
    const filePath = result.filePaths[0];
    if (result.canceled || !filePath) return null;
    const snapshot = repository.importPayload(readFileSync(filePath, "utf8"), rows => songBan.restore(rows));
    dataGeneration += 1;
    agentRuntime.clearOperations();
    return snapshot;
  });

  ipcMain.handle("agent:getConfig", () => connection.status());
  ipcMain.handle("agent:saveConfig", (_event, input: AgentConnectionInput) => {
    const result = connection.save(input);
    agentRuntime.clearOperations();
    return result;
  });
  ipcMain.handle("agent:testConnection", (_event, input?: AgentConnectionInput) =>
    connection.test(input, config => agentRuntime.testConnection(config)));
  ipcMain.handle("meals:loadRecipes", () => mealRecipes());
  ipcMain.handle("meals:plan", (_event, input: MealPlannerInput) => planMeals(input));
  ipcMain.handle("meals:suggest", (_event, input: MealSuggestionInput) => agentRuntime.suggestMeal(input));
  ipcMain.handle("agent:chat", (event, message: string, requestId?: string): Promise<AgentReply> => {
    const frame = event.senderFrame;
    const onProgress = requestId && frame ? (progress: AgentChatProgress) => {
      if (!frame.detached && !frame.isDestroyed()) frame.send("agent:chatProgress", requestId, progress);
    } : undefined;
    return agentRuntime.chat(message, onProgress);
  });
  ipcMain.handle("agent:confirm", (_event, token: string): Promise<AgentReply> => agentRuntime.confirm(token));
  ipcMain.handle("agent:cancel", (_event, token: string): Promise<AgentReply> => agentRuntime.cancel(token));
  ipcMain.handle("agent:undo", (_event, undoId: string): Promise<AgentReply> => agentRuntime.undo(undoId));

  ipcMain.handle("health:notify", (_event, title: string, body: string) => showNotification(title, body));
}

app.whenReady().then(() => {
  if (process.platform === "win32") app.setAppUserModelId("com.guardianhealth.desktop");
  registerIpc();
  songBan.start();
  createWindow();
  reminderService.start();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

app.on("before-quit", () => {
  songBan.stop();
  reminderService.stop();
  repository.close();
});
