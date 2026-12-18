import { useEffect, useRef, useState } from "react";
import type { HealthDesktopApi } from "../../shared/contracts";

interface BridgeRequest {
  channel: "guardian-health-bridge";
  direction: "request";
  id: string;
  method: keyof HealthDesktopApi;
  payload?: unknown;
}

const ALLOWED_METHODS = new Set<keyof HealthDesktopApi>([
  "songBan",
  "getStatus",
  "loadSnapshot",
  "saveSnapshot",
  "saveSnapshotChanges",
  "importSnapshot",
  "exportSnapshot",
  "resetSnapshot",
  "checkPeriodReminders",
  "getAgentConfig",
  "saveAgentConfig",
  "testAgentConnection",
  "loadMealRecipes",
  "planMeals",
  "suggestMeal",
  "chatWithAgent",
  "confirmAgentOperation",
  "cancelAgentOperation",
  "undoAgentWrite",
  "notify"
]);

function isBridgeRequest(value: unknown): value is BridgeRequest {
  if (!value || typeof value !== "object") return false;
  const request = value as Partial<BridgeRequest>;
  return (
    request.channel === "guardian-health-bridge" &&
    request.direction === "request" &&
    typeof request.id === "string" &&
    typeof request.method === "string" &&
    ALLOWED_METHODS.has(request.method as keyof HealthDesktopApi)
  );
}

export default function App() {
  const frameRef = useRef<HTMLIFrameElement>(null);
  const [databaseReady, setDatabaseReady] = useState(false);

  useEffect(() => {
    void window.healthDesktop?.getStatus().then(status => {
      setDatabaseReady(Boolean(status.databasePath));
    });

    const handleBridge = async (event: MessageEvent<unknown>) => {
      if (event.source !== frameRef.current?.contentWindow || !isBridgeRequest(event.data)) return;
      const request = event.data;
      try {
        const api = window.healthDesktop;
        if (!api) throw new Error("桌面桥接不可用");
        const method = api[request.method] as (payload?: unknown) => Promise<unknown>;
        const result = request.method === "chatWithAgent"
          ? await api.chatWithAgent(String(request.payload ?? ""), progress => {
              frameRef.current?.contentWindow?.postMessage(
                { channel: request.channel, direction: "progress", id: request.id, progress },
                "*"
              );
            })
          : await method.call(api, request.payload);
        frameRef.current?.contentWindow?.postMessage(
          {
            channel: "guardian-health-bridge",
            direction: "response",
            id: request.id,
            ok: true,
            result
          },
          "*"
        );
      } catch (error) {
        frameRef.current?.contentWindow?.postMessage(
          {
            channel: "guardian-health-bridge",
            direction: "response",
            id: request.id,
            ok: false,
            error: error instanceof Error ? error.message : "桌面桥接调用失败"
          },
          "*"
        );
      }
    };

    window.addEventListener("message", handleBridge);
    return () => window.removeEventListener("message", handleBridge);
  }, []);

  return (
    <iframe
      ref={frameRef}
      title="松伴 SongBan"
      src="./legacy/health-assistant-prototype.html"
      className="legacy-prototype"
      data-database-ready={String(databaseReady)}
    />
  );
}
