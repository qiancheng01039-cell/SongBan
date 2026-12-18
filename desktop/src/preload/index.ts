import { contextBridge, ipcRenderer } from "electron";
import { randomUUID } from "node:crypto";
import type { AgentChatProgress, HealthDesktopApi, HealthSnapshot } from "../shared/contracts";

const api: HealthDesktopApi = {
  songBan: input => ipcRenderer.invoke("focus:device", input),
  getStatus: () => ipcRenderer.invoke("health:getStatus"),
  loadSnapshot: () => ipcRenderer.invoke("health:loadSnapshot"),
  saveSnapshot: (snapshot) => ipcRenderer.invoke("health:saveSnapshot", snapshot),
  saveSnapshotChanges: (input) => ipcRenderer.invoke("health:saveSnapshotChanges", input),
  importSnapshot: () => ipcRenderer.invoke("health:importSnapshot"),
  exportSnapshot: () => ipcRenderer.invoke("health:exportSnapshot"),
  resetSnapshot: () => ipcRenderer.invoke("health:resetSnapshot"),
  checkPeriodReminders: () => ipcRenderer.invoke("health:checkPeriodReminders"),
  getAgentConfig: () => ipcRenderer.invoke("agent:getConfig"),
  saveAgentConfig: (input) => ipcRenderer.invoke("agent:saveConfig", input),
  testAgentConnection: (input) => ipcRenderer.invoke("agent:testConnection", input),
  loadMealRecipes: () => ipcRenderer.invoke("meals:loadRecipes"),
  planMeals: (input) => ipcRenderer.invoke("meals:plan", input),
  suggestMeal: (input) => ipcRenderer.invoke("meals:suggest", input),
  chatWithAgent: async (message, onProgress) => {
    if (!onProgress) return ipcRenderer.invoke("agent:chat", message);
    const requestId = randomUUID();
    const receiveProgress = (_event: Electron.IpcRendererEvent, id: string, progress: AgentChatProgress) => {
      if (id === requestId) onProgress(progress);
    };
    ipcRenderer.on("agent:chatProgress", receiveProgress);
    try {
      return await ipcRenderer.invoke("agent:chat", message, requestId);
    } finally {
      ipcRenderer.removeListener("agent:chatProgress", receiveProgress);
    }
  },
  confirmAgentOperation: (token: string) => ipcRenderer.invoke("agent:confirm", token),
  cancelAgentOperation: (token: string) => ipcRenderer.invoke("agent:cancel", token),
  undoAgentWrite: (undoId: string) => ipcRenderer.invoke("agent:undo", undoId),
  notify: (title: string, body: string) => ipcRenderer.invoke("health:notify", title, body)
};

contextBridge.exposeInMainWorld("healthDesktop", api);

export type PreloadHealthApi = Pick<HealthDesktopApi, keyof HealthDesktopApi> & {
  loadSnapshot: () => Promise<HealthSnapshot>;
};
