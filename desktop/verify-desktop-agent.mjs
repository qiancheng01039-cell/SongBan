import { spawn } from "node:child_process";
import assert from "node:assert/strict";
import { createServer } from "node:http";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = resolve(dirname(fileURLToPath(import.meta.url)));
const packagedApp = process.argv[2];
const ELECTRON = packagedApp ? resolve(packagedApp) : resolve(ROOT, "node_modules", "electron", "dist", "electron.exe");
const SECRET = "mimo-test-secret-key";
const modelActions = ["午饭后沿操场快走", "早餐给燕麦搭配鸡蛋", "睡前把手机放到书桌上"];
const modelWeek = Array.from({ length: 7 }, (_, index) => ({
  exercise: ["沿河快走", "林间慢走", "肩颈舒展", "配合呼吸伸展", "公园骑行", "舒缓拉伸", "湖边散步"][index],
  meal: "早餐把燕麦配上鸡蛋",
  mind: "写下今天让自己放松的时刻"
}));
let updateRecordId = "";

function delay(ms) {
  return new Promise(resolveDelay => setTimeout(resolveDelay, ms).unref());
}

class CdpClient {
  static connect(url) {
    return new Promise((resolveConnect, rejectConnect) => {
      const socket = new WebSocket(url);
      const client = new CdpClient(socket);
      socket.addEventListener("open", () => resolveConnect(client), { once: true });
      socket.addEventListener("error", rejectConnect, { once: true });
    });
  }

  constructor(socket) {
    this.socket = socket;
    this.nextId = 1;
    this.pending = new Map();
    socket.addEventListener("message", event => {
      const message = JSON.parse(String(event.data));
      const handler = this.pending.get(message.id);
      if (!handler) return;
      this.pending.delete(message.id);
      if (message.error) handler.reject(new Error(message.error.message));
      else handler.resolve(message.result);
    });
  }

  call(method, params = {}, sessionId) {
    const id = this.nextId++;
    return new Promise((resolveCall, rejectCall) => {
      this.pending.set(id, { resolve: resolveCall, reject: rejectCall });
      this.socket.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
    });
  }
}

async function connectPage(debugUrl, appProcess) {
  const cdp = await CdpClient.connect(debugUrl);
  let lastTargets = [];
  for (let attempt = 0; attempt < 120; attempt += 1) {
    if (appProcess.exitCode !== null) throw new Error(`Electron exited early with ${appProcess.exitCode}`);
    const { targetInfos = [] } = await cdp.call("Target.getTargets");
    lastTargets = targetInfos;
    const target = targetInfos.find(item => item.type === "page" && (item.url.startsWith("file://") || item.url.includes("renderer/index.html")));
    if (target?.targetId) {
      const { sessionId } = await cdp.call("Target.attachToTarget", { targetId: target.targetId, flatten: true });
      await cdp.call("Runtime.enable", {}, sessionId);
      await cdp.call("Page.enable", {}, sessionId);
      return {
        async evaluate(pageFunction, argument) {
          const args = argument === undefined ? "" : JSON.stringify(argument);
          const result = await cdp.call("Runtime.evaluate", {
            expression: `(${pageFunction.toString()})(${args})`,
            awaitPromise: true,
            returnByValue: true
          }, sessionId);
          if (result.exceptionDetails) throw new Error(result.exceptionDetails.text || "Page evaluation failed");
          return result.result.value;
        },
        async screenshot(options) {
          const result = await cdp.call("Page.captureScreenshot", { format: "png", captureBeyondViewport: true }, sessionId);
          await writeFile(options.path, Buffer.from(result.data, "base64"));
        },
        close: () => cdp.socket.close()
      };
    }
    await new Promise(wait => setTimeout(wait, 250));
  }
  cdp.socket.close();
  throw new Error(`Electron renderer page did not appear: ${JSON.stringify(lastTargets)}`);
}

function textFromContent(content) {
  if (typeof content === "string") return content;
  if (Array.isArray(content)) return content.map(item => item?.text || "").join(" ");
  return "";
}

function openCompletionStream(response, model) {
  response.writeHead(200, { "content-type": "text/event-stream; charset=utf-8" });
  response.flushHeaders();
  const send = (delta, finishReason = null) => {
    const chunk = {
      id: "chatcmpl-mock-stream",
      object: "chat.completion.chunk",
      created: Math.floor(Date.now() / 1000),
      model,
      choices: [{ index: 0, delta, finish_reason: finishReason }]
    };
    response.write(`data: ${JSON.stringify(chunk)}\n\n`);
  };
  return {
    send,
    finish(reason = "stop") {
      send({}, reason);
      response.end("data: [DONE]\n\n");
    }
  };
}

function createMockMimo() {
  const uiStream = Promise.withResolvers();
  const advice = { actions: modelActions, stallWeekly: false, weeklyRequests: 0 };
  const server = createServer((request, response) => {
    if (!request.url?.endsWith("/chat/completions")) {
      response.writeHead(404).end();
      return;
    }
    let body = "";
    request.on("data", chunk => {
      body += chunk;
    });
    request.on("end", () => {
      const payload = JSON.parse(body);
      const messages = payload.messages || [];
      const lastUserIndex = messages.map(message => message.role).lastIndexOf("user");
      const hasToolResult = messages.slice(lastUserIndex + 1).some(message => message.role === "tool");
      const userText = [...messages].reverse()
        .filter(message => message.role === "user")
        .map(message => textFromContent(message.content))
        .find(Boolean) || "";
      const toolPayloadText = messages.slice(lastUserIndex + 1)
        .filter(message => message.role === "tool")
        .map(message => textFromContent(message.content))
        .join("\n");
      const hasGeneratedActions = /"actions":\s*\[/.test(toolPayloadText) && /"title":/.test(toolPayloadText);
      if (payload.stream && /界面响应测试/.test(userText)) {
        const stream = openCompletionStream(response, payload.model);
        stream.send({ role: "assistant" });
        uiStream.resolve(stream);
        return;
      }
      if (payload.stream && /流式中断测试/.test(userText)) {
        const stream = openCompletionStream(response, payload.model);
        stream.send({ role: "assistant", content: "中断前的临时正文" });
        setTimeout(() => response.destroy(), 750);
        return;
      }
      let input;
      if (userText.startsWith("{")) input = JSON.parse(userText);
      let message;
      if (input?.recent && Array.isArray(input.focus)) {
        advice.weeklyRequests++;
        // 故意不响应，让桌面端自己的 25 秒计时器终止请求。
        if (advice.stallWeekly) return;
        message = { role: "assistant", content: JSON.stringify(modelWeek) };
      } else if (input?.recent && typeof input.focus === "string") {
        message = { role: "assistant", content: JSON.stringify({ actions: advice.actions }) };
      } else if (payload.tools?.some(item => item.function?.name === "connection_probe")) {
        message = { role: "assistant", content: null, tool_calls: [{
          id: "connection-probe", type: "function", function: { name: "connection_probe", arguments: '{"ok":true}' }
        }] };
      } else if (/未来一周|一周计划|每日模块|生活计划/.test(userText) && !hasToolResult) {
        message = {
          role: "assistant",
          content: null,
          tool_calls: [{
            id: "call-weekly-plan",
            type: "function",
            function: {
              name: "generate_weekly_plan",
              arguments: JSON.stringify({ goal: "养身", style: "校园快手" })
            }
          }]
        };
      } else if (/预计日期：/.test(userText)) {
        message = { role: "assistant", content: "快到生理期了，给自己留一点休息时间，准备好温水和常用用品。" };
      } else if (/今天武汉天气|武汉天气|今天天气/.test(userText)) {
        message = { role: "assistant", content: "今天武汉多云，气温 20 到 27 摄氏度。以上信息来自公开天气来源。" };
      } else if (/生成行动|行动清单/.test(userText) && !hasToolResult) {
        message = {
          role: "assistant",
          content: null,
          tool_calls: [{
            id: "call-generate-actions",
            type: "function",
            function: {
              name: "generate_actions",
              arguments: JSON.stringify({ focus: "general" })
            }
          }]
        };
      } else if (hasGeneratedActions) {
        message = {
          role: "assistant",
          content: "**今天可执行**\n1. **完成一次 20 分钟低强度活动**\n2. **下一餐加入优质蛋白和蔬菜**\n3. **睡前完成 1 分钟复盘**"
        };
      } else if (hasToolResult) {
        message = {
          role: "assistant",
          content: "我已经根据你刚才的记录完成处理，并把它保存到对应日期。"
        };
      } else if (/改成|修改/.test(userText)) {
        message = {
          role: "assistant",
          content: null,
          tool_calls: [{
            id: "call-update-sleep",
            type: "function",
            function: {
              name: "update_health_record",
              arguments: JSON.stringify({ module: "sleep", recordId: updateRecordId, patch: { quality: "3" } })
            }
          }]
        };
      } else if (/删除/.test(userText)) {
        message = {
          role: "assistant",
          content: null,
          tool_calls: [{
            id: "call-delete-sleep",
            type: "function",
            function: {
              name: "delete_health_record",
              arguments: JSON.stringify({ module: "sleep", recordId: updateRecordId })
            }
          }]
        };
      } else if (/骑行|自行车/.test(userText)) {
        message = {
          role: "assistant",
          content: null,
          tool_calls: [{
            id: "call-create-cycling",
            type: "function",
            function: {
              name: "create_health_record",
              arguments: JSON.stringify({
                module: "wellness",
                data: { date: "2026-09-26", topic: "生活习惯", note: "今天骑行了1个小时自行车" }
              })
            }
          }]
        };
      } else if (/睡了|睡眠/.test(userText)) {
        message = {
          role: "assistant",
          content: null,
          tool_calls: [{
            id: "call-create-sleep",
            type: "function",
            function: {
              name: "create_health_record",
              arguments: JSON.stringify({
                module: "sleep",
                data: { date: "2026-09-24", bedtime: "23:00", wakeTime: "06:30", quality: "4", note: "Agent 模拟写入" }
              })
            }
          }]
        };
      } else {
        message = { role: "assistant", content: "连接正常" };
      }
      const finishReason = hasToolResult || !message.tool_calls ? "stop" : "tool_calls";
      if (payload.stream) {
        const stream = openCompletionStream(response, payload.model);
        const toolCalls = message.tool_calls?.map((call, index) => ({ ...call, index }));
        stream.send({ ...message, tool_calls: toolCalls });
        stream.finish(finishReason);
        return;
      }
      response.writeHead(200, { "content-type": "application/json" });
      response.end(JSON.stringify({
        id: "chatcmpl-mock",
        object: "chat.completion",
        created: Math.floor(Date.now() / 1000),
        model: payload.model || "mock-mimo",
        choices: [{ index: 0, message, finish_reason: finishReason }],
        usage: { prompt_tokens: 10, completion_tokens: 10, total_tokens: 20 }
      }));
    });
  });
  return new Promise(resolveServer => {
    server.listen(0, "127.0.0.1", () => resolveServer({ server, uiStream: uiStream.promise, advice }));
  });
}

async function waitForPage(browser, process) {
  for (let index = 0; index < 60; index += 1) {
    try {
      const page = browser.contexts()
        .flatMap(context => context.pages())
        .find(item => item.url().startsWith("file://") || item.url().startsWith("http://127.0.0.1"));
      if (page) return page;
    } catch {
      // Electron may still be starting.
    }
    if (process.exitCode !== null) throw new Error(`Electron exited early with ${process.exitCode}`);
    await new Promise(wait => setTimeout(wait, 250));
  }
  throw new Error("Electron page did not appear");
}

async function waitForExit(child, timeoutMs = 8000) {
  if (child.exitCode !== null || child.signalCode !== null) return;
  await new Promise(resolveExit => {
    const timeout = setTimeout(resolveExit, timeoutMs);
    child.once("exit", () => {
      clearTimeout(timeout);
      resolveExit();
    });
  });
}

async function removeUserData(path) {
  for (let attempt = 0; attempt < 8; attempt += 1) {
    try {
      await rm(path, { recursive: true, force: true });
      return;
    } catch (error) {
      if (attempt === 7) {
        console.warn(`Could not remove temporary user data: ${error.message}`);
        return;
      }
      await new Promise(resolveRetry => setTimeout(resolveRetry, 500));
    }
  }
}

async function waitForRenderer(page, check, description) {
  const deadline = Date.now() + 6000;
  while (Date.now() < deadline) {
    if (await page.evaluate(check)) return;
    await delay(50);
  }
  assert.fail(description);
}

async function main() {
  const { server: mock, uiStream, advice } = await createMockMimo();
  const port = mock.address().port;
  const userData = await mkdtemp(join(tmpdir(), "guardian-health-agent-"));
  let appProcess;
  let page;
  try {
    const launchArgs = ["--remote-debugging-port=0", "--remote-allow-origins=*", "--disable-gpu", "--disable-gpu-sandbox"];
    if (!packagedApp) launchArgs.unshift(".");
    appProcess = spawn(ELECTRON, launchArgs, {
      cwd: ROOT,
      windowsHide: true,
      env: { ...process.env, GUARDIAN_HEALTH_USER_DATA: userData, MIMO_API_KEY: "", ELECTRON_DISABLE_SECURITY_WARNINGS: "1" }
    });
    let electronOutput = "";
    appProcess.stderr.on("data", chunk => {
      electronOutput += String(chunk);
      console.error(`[electron] ${String(chunk).trim()}`);
    });
    const debugUrl = await new Promise((resolveUrl, rejectUrl) => {
      appProcess.stderr.on("data", chunk => {
        const match = String(chunk).match(/DevTools listening on (ws:\/\/[^\s]+)/);
        if (match) resolveUrl(match[1]);
      });
      appProcess.once("exit", code => rejectUrl(new Error(`Electron exited before CDP was ready: ${code}\n${electronOutput}`)));
      setTimeout(() => rejectUrl(new Error(`Timed out waiting for Electron CDP\n${electronOutput}`)), 15_000).unref();
    });
    page = await connectPage(debugUrl, appProcess);
    for (let attempt = 0; attempt < 60; attempt += 1) {
      const ready = await page.evaluate(() => Boolean(window.healthDesktop?.saveAgentConfig && window.healthDesktop?.chatWithAgent));
      if (ready) break;
      if (attempt === 59) throw new Error("Desktop bridge did not become ready");
      await new Promise(wait => setTimeout(wait, 250));
    }

    const onboardingState = await page.evaluate(async () => {
      let frameDocument = null;
      for (let attempt = 0; attempt < 30; attempt += 1) {
        frameDocument = document.querySelector("iframe")?.contentDocument || null;
        if (frameDocument?.getElementById("onboardingDialog")) break;
        await new Promise(resolveDelay => setTimeout(resolveDelay, 100));
      }
      if (!frameDocument) throw new Error("Chat iframe is not ready");
      for (let attempt = 0; attempt < 30; attempt += 1) {
        const dialog = frameDocument.getElementById("onboardingDialog");
        if (dialog?.open) {
          return {
            open: true,
            onboarded: Boolean(frameDocument.defaultView.__healthDemo.state.profile.onboarded),
            lifestyleDays: frameDocument.defaultView.__healthDemo.state.plan?.lifestyleDays?.length || 0
          };
        }
        await new Promise(resolveDelay => setTimeout(resolveDelay, 100));
      }
      return { open: false, onboarded: true, lifestyleDays: 0 };
    });
    assert.equal(onboardingState.open, true);
    assert.equal(onboardingState.onboarded, false);

    await page.evaluate(() => {
      const frameDocument = document.querySelector("iframe").contentDocument;
      const set = (id, value) => {
        const input = frameDocument.getElementById(id);
        input.value = String(value);
      };
      set("onboardingName", "测试用户");
      set("onboardingGender", "女");
      set("onboardingAge", 20);
      set("onboardingActivity", "medium");
      set("onboardingHeight", 178);
      set("onboardingWeight", 110);
      set("onboardingTargetWeight", 75);
      set("onboardingGoalDirection", "养身");
      set("onboardingSleepGoal", 7.5);
      set("onboardingExerciseGoal", 150);
      set("onboardingMealStyle", "校园快手");
      set("onboardingHealthGoal", "改善作息并逐步增加运动");
      frameDocument.getElementById("onboardingForm").requestSubmit();
    });

    const onboarded = await page.evaluate(async () => {
      const frameWindow = document.querySelector("iframe").contentWindow;
      const frameDocument = frameWindow.document;
      for (let attempt = 0; attempt < 30; attempt += 1) {
        const profile = frameWindow.__healthDemo.state.profile;
        if (profile.onboarded) {
          return {
            name: profile.name,
            lifestyleDays: frameWindow.__healthDemo.state.plan?.lifestyleDays?.length || 0,
            bodyRecorded: frameWindow.__healthDemo.state.records.body.some(row => row.plan === "首次健康档案"),
            dialogOpen: frameDocument?.getElementById("onboardingDialog")?.open || false
          };
        }
        await new Promise(resolveDelay => setTimeout(resolveDelay, 100));
      }
      throw new Error("Onboarding did not complete");
    });
    assert.equal(onboarded.name, "测试用户");
    assert.equal(onboarded.lifestyleDays, 7);
    assert.equal(onboarded.bodyRecorded, true);
    assert.equal(onboarded.dialogOpen, false);

    const savedConfig = await page.evaluate(async input => window.healthDesktop.saveAgentConfig(input), {
      baseUrl: `http://127.0.0.1:${port}/v1`,
      modelId: "mock-mimo",
      adapter: "langgraph-mimo",
      apiKey: SECRET,
      shareHealth: true
    });
    assert.equal(savedConfig.hasApiKey, true);
    assert.equal(savedConfig.keySource, "secure-storage");
    const connection = await page.evaluate(() => window.healthDesktop.testAgentConnection());
    assert.equal(connection.supportsTools, true);
    await page.evaluate(async () => {
      const snapshot = await window.healthDesktop.loadSnapshot();
      snapshot.reminders.agentAutoWrite = true;
      await window.healthDesktop.saveSnapshot(snapshot);
      await document.querySelector("iframe").contentWindow.renderMimoStatus();
    });
    const engineLabel = await page.evaluate(() => document.querySelector("iframe").contentDocument.getElementById("agentEngineLabel").textContent);
    assert.equal(engineLabel, "mock-mimo");

    const beforeCreate = await page.evaluate(async () => (await window.healthDesktop.loadSnapshot()).records.sleep.length);
    const createdReply = await page.evaluate(() => window.healthDesktop.chatWithAgent("昨晚睡了 7 小时 30 分"));
    assert.equal(createdReply.mode, "mimo");
    assert.equal(createdReply.fallbackToRules, undefined);
    assert.ok(createdReply.message.undoId);
    assert.equal(createdReply.snapshot.records.sleep.length, beforeCreate + 1);
    const createdRecord = createdReply.snapshot.records.sleep.at(-1);
    assert.equal(createdRecord.wakeTime, "06:30");
    updateRecordId = createdRecord.id;
    assert.equal(JSON.stringify(createdReply.snapshot).includes(SECRET), false);
    const createdUserMessage = createdReply.snapshot.messages.filter(item => item.role === "user").at(-1);
    assert.deepEqual(
      Object.keys(createdUserMessage || {}).sort(),
      ["createdAt", "id", "role", "text"],
      JSON.stringify(createdUserMessage)
    );

    const { actionReply, stages } = await page.evaluate(async () => {
      const stages = [];
      const actionReply = await window.healthDesktop.chatWithAgent("生成今天的行动清单", event => {
        if (event.type === "stage") stages.push(event.stage);
      });
      return { actionReply, stages };
    });
    assert.deepEqual(stages, ["waiting", "plan", "waiting"]);
    assert.equal(actionReply.message.actions.length, 3, JSON.stringify(actionReply.message));
    assert.deepEqual(actionReply.message.actions, modelActions);
    assert.deepEqual(actionReply.snapshot.actions.map(action => action.title), modelActions);
    assert.equal(actionReply.message.actions.every(action => typeof action === "string" && action.trim()), true);
    assert.doesNotMatch(actionReply.message.text, /\*\*|__|(^|\n)#{1,6}\s/, actionReply.message.text);
    assert.equal((actionReply.message.citations || []).some(item => item === "null"), false, JSON.stringify(actionReply.message.citations));

    advice.actions = ["本周一定减 2 斤", "今晚睡够 8 小时", "根据记录诊断疲劳", modelActions[0]];
    const filtered = await page.evaluate(() => window.healthDesktop.chatWithAgent("重新生成行动清单"));
    assert.deepEqual(filtered.message.actions, [modelActions[0]]);
    assert.deepEqual(filtered.snapshot.actions.map(action => action.title), [modelActions[0]]);
    console.log("PASS: three model actions accepted, three unsafe suggestions discarded, one valid action retained");

    const weatherReply = await page.evaluate(() => window.healthDesktop.chatWithAgent("今天武汉天气"));
    assert.match(weatherReply.message.text, /今天武汉多云/);
    assert.doesNotMatch(weatherReply.message.text, /健康行动|运动计划|饮食行动/);
    assert.equal(weatherReply.message.actions?.length || 0, 0, JSON.stringify(weatherReply.message));
    const weatherUserMessage = weatherReply.snapshot.messages.filter(item => item.role === "user").at(-1);
    assert.deepEqual(
      Object.keys(weatherUserMessage || {}).sort(),
      ["createdAt", "id", "role", "text"],
      JSON.stringify(weatherUserMessage)
    );

    const cyclingReply = await page.evaluate(() => window.healthDesktop.chatWithAgent("今天骑行了1个小时自行车"));
    const cyclingRecord = cyclingReply.snapshot.records.body.find(row => row.exerciseType === "骑行" && row.duration === 60);
    assert.ok(cyclingRecord, JSON.stringify(cyclingReply.message));
    assert.equal(cyclingRecord.date, "2026-09-26");
    assert.equal(
      cyclingReply.snapshot.records.wellness.some(row => String(row.note || "").includes("今天骑行了1个小时自行车")),
      false
    );

    const weeklyReply = await page.evaluate(() => window.healthDesktop.chatWithAgent("根据最近记录生成未来一周每日模块计划"));
    const weeklyDays = weeklyReply.snapshot.plan?.lifestyleDays || [];
    assert.equal(weeklyDays.length, 7);
    assert.equal(new Set(weeklyDays.map(day => day.focus)).size, 7);
    assert.equal(weeklyDays.every(day => day.action && day.exercise && day.meal && day.modules?.length >= 3), true, JSON.stringify(weeklyDays));
    assert.equal(weeklyReply.snapshot.plan?.weeklyAnalysis?.priority, "sleep", JSON.stringify(weeklyReply.snapshot.plan));
    assert.match(weeklyReply.message.citations?.join(" ") || "", /最近 7 天记录分析/);
    assert.equal(advice.weeklyRequests, 1);
    assert.equal(weeklyReply.snapshot.plan.weeklyAnalysis.planSource, "model");
    weeklyDays.forEach((day, index) => {
      assert.ok(day.exercise.endsWith(modelWeek[index].exercise));
      assert.equal(day.meal, modelWeek[index].meal);
      assert.equal(day.mind, modelWeek[index].mind);
    });
    console.log("PASS: planSource=model, all seven days contain the mock model's exercise, meal and mind");

    advice.stallWeekly = true;
    const started = performance.now();
    const timedOut = await Promise.race([
      page.evaluate(() => window.healthDesktop.chatWithAgent("根据最近记录重新生成未来一周每日模块计划")),
      delay(35_000).then(() => assert.fail("Weekly model timeout did not return a fallback plan"))
    ]);
    const elapsed = performance.now() - started;
    assert.ok(advice.weeklyRequests >= 2 && elapsed >= 24_500, `Fallback arrived too early: ${elapsed} ms`);
    assert.equal(timedOut.snapshot.plan.weeklyAnalysis.planSource, "template");
    const fallbackDays = timedOut.snapshot.plan.lifestyleDays;
    assert.equal(fallbackDays.length, 7);
    assert.equal(new Set(fallbackDays.map(day => day.focus)).size, 7);
    assert.equal(fallbackDays[6].focus, "复盘与休息");
    assert.deepEqual(fallbackDays.map(day => day.focus), weeklyDays.map(day => day.focus));
    assert.notEqual(fallbackDays[0].meal, modelWeek[0].meal);
    const savedPlan = await page.evaluate(async () => (await window.healthDesktop.loadSnapshot()).plan);
    assert.equal(savedPlan.weeklyAnalysis.planSource, "template");
    assert.deepEqual(savedPlan.lifestyleDays, fallbackDays);
    console.log(`PASS: stalled model after ${Math.round(elapsed)} ms, planSource=template, seven distinct focuses persisted`);

    const entryScroll = await page.evaluate(async () => {
      const frame = document.querySelector("iframe").contentWindow;
      frame.setView("overview");
      frame.scrollTo(0, frame.document.scrollingElement.scrollHeight);
      const previous = frame.scrollY;
      frame.document.querySelector('.nav-button[data-view="agent"]').click();
      await new Promise(done => frame.requestAnimationFrame(done));
      return { previous, current: frame.scrollY };
    });
    assert.ok(entryScroll.previous > 0);
    assert.equal(entryScroll.current, 0);

    const pending = await page.evaluate(() => {
      const frame = document.querySelector("iframe").contentWindow;
      frame.setView("agent");
      const input = frame.document.getElementById("chatInput");
      input.value = "界面响应测试";
      frame.document.getElementById("chatForm").requestSubmit();
      return frame.document.querySelector("#chatHistory").innerText.includes("界面响应测试") &&
        !frame.document.getElementById("chatProgress").hidden &&
        frame.document.getElementById("chatSendButton").disabled;
    });
    assert.equal(pending, true, "Sending should show the user message and progress immediately");
    const stream = await Promise.race([uiStream, delay(8000).then(() => assert.fail("No streaming request reached the model"))]);
    await waitForRenderer(page, () => {
      const doc = document.querySelector("iframe").contentDocument;
      return doc.getElementById("chatProgressLabel").textContent.includes("等待模型") &&
        /已用时 [1-9]/.test(doc.getElementById("chatElapsed").textContent);
    }, "Waiting status and elapsed time did not update while the model was idle");
    stream.send({ reasoning_content: "供应商的推理字段样本" });
    await waitForRenderer(page, () => {
      const doc = document.querySelector("iframe").contentDocument;
      return doc.getElementById("chatProgressLabel").textContent.includes("分析问题") &&
        !doc.getElementById("chatMessages").innerText.includes("供应商的推理字段样本");
    }, "A reasoning chunk should update the stage without exposing the reasoning field");

    const first = "第一段回复\n" + "用于验证滚动的回复内容。\n".repeat(36);
    const second = "\n第二段回复\n" + "继续验证滚动位置。\n".repeat(12);
    const last = "\n最后一段回复。";
    stream.send({ content: first });
    await waitForRenderer(page, () => {
      const doc = document.querySelector("iframe").contentDocument;
      const box = doc.getElementById("chatMessages");
      return doc.getElementById("chatDraft").innerText.includes("第一段回复") &&
        doc.getElementById("chatSendButton").disabled &&
        box.scrollHeight > box.clientHeight && box.scrollHeight - box.scrollTop - box.clientHeight <= 2;
    }, "The first text chunk did not render and follow the latest reply before completion");
    await page.evaluate(() => { document.querySelector("iframe").contentDocument.getElementById("chatMessages").scrollTop = 0; });
    await waitForRenderer(page, () => !document.querySelector("iframe").contentDocument.getElementById("chatJumpLatest").hidden,
      "Scrolling through chat history did not pause automatic following");
    stream.send({ content: second });
    await waitForRenderer(page, () => {
      const doc = document.querySelector("iframe").contentDocument;
      return doc.getElementById("chatDraft").innerText.includes("第二段回复") && doc.getElementById("chatMessages").scrollTop === 0;
    }, "The next chunk moved the user away from chat history");
    await page.evaluate(() => document.querySelector("iframe").contentDocument.getElementById("chatJumpLatest").click());
    stream.send({ content: last });
    await waitForRenderer(page, () => {
      const doc = document.querySelector("iframe").contentDocument;
      const box = doc.getElementById("chatMessages");
      return doc.getElementById("chatDraft").innerText.includes("最后一段回复") &&
        box.scrollHeight - box.scrollTop - box.clientHeight <= 2;
    }, "Jumping to the latest reply did not resume automatic following");
    stream.finish();
    await waitForRenderer(page, () => !document.querySelector("iframe").contentDocument.getElementById("chatSendButton").disabled,
      "The composer did not unlock after the streamed reply completed");
    const finished = await page.evaluate(async () => {
      const doc = document.querySelector("iframe").contentDocument;
      const snapshot = await window.healthDesktop.loadSnapshot();
      return { messages: snapshot.messages.slice(-2), progressHidden: doc.getElementById("chatProgress").hidden };
    });
    assert.equal(finished.progressHidden, true);
    assert.equal(finished.messages[0].text, "界面响应测试");
    assert.equal(finished.messages[1].mode, "mimo");
    assert.equal(finished.messages[1].text, first + second + last);

    await page.evaluate(() => { void document.querySelector("iframe").contentWindow.handleChatMessage("流式中断测试"); });
    await waitForRenderer(page, () => {
      const doc = document.querySelector("iframe").contentDocument;
      return doc.getElementById("chatDraft").innerText.includes("中断前的临时正文");
    }, "The interrupted stream did not render a draft before being disconnected");
    await waitForRenderer(page, () => !document.querySelector("iframe").contentDocument.getElementById("chatSendButton").disabled,
      "A disconnected stream did not release the composer");
    const afterDisconnect = await page.evaluate(async () => (await window.healthDesktop.loadSnapshot()).messages);
    assert.equal(afterDisconnect.filter(item => item.text === "流式中断测试").length, 1);
    assert.equal(afterDisconnect.at(-1).mode, "offline");
    assert.equal(afterDisconnect.some(item => item.text.includes("中断前的临时正文")), false);

    const resetChat = await page.evaluate(async () => {
      const frameWindow = document.querySelector("iframe").contentWindow;
      const frameDocument = frameWindow.document;
      frameWindow.confirm = () => true;
      frameDocument.getElementById("resetDemoButton").click();
      for (let attempt = 0; attempt < 30; attempt += 1) {
        const current = frameWindow.__healthDemo.state;
        if (current.profile.onboarded && current.messages.length && current.plan?.lifestyleDays?.length === 7) break;
        await new Promise(resolveDelay => setTimeout(resolveDelay, 100));
      }
      const current = frameWindow.__healthDemo.state;
      return {
        onboarded: current.profile.onboarded,
        messages: current.messages.length,
        lifestyleDays: current.plan?.lifestyleDays?.length || 0,
        sendDisabled: frameDocument.querySelector("#chatForm button[type='submit']").disabled
      };
    });
    assert.equal(resetChat.onboarded, true);
    assert.ok(resetChat.messages > 0);
    assert.equal(resetChat.lifestyleDays, 7);
    assert.equal(resetChat.sendDisabled, false);

    const afterResetReply = await page.evaluate(async () => {
      const frameWindow = document.querySelector("iframe").contentWindow;
      const frameDocument = frameWindow.document;
      frameWindow.handleChatMessage("恢复后帮我分析本周健康评分");
      for (let attempt = 0; attempt < 30; attempt += 1) {
        if (!frameDocument.querySelector(".chat-loading")) break;
        await new Promise(resolveDelay => setTimeout(resolveDelay, 100));
      }
      const text = frameDocument.querySelector("#chatMessages").innerText;
      return {
        requested: text.includes("恢复后帮我分析本周健康评分"),
        replied: frameWindow.__healthDemo.state.messages.at(-1)?.role === "agent",
        loading: Boolean(frameDocument.querySelector(".chat-loading"))
      };
    });
    assert.equal(afterResetReply.requested, true);
    assert.equal(afterResetReply.replied, true);
    assert.equal(afterResetReply.loading, false);

    const screenshotPath = join(tmpdir(), `guardian-health-qa-${Date.now()}.png`);
    await page.screenshot({ path: screenshotPath, fullPage: true });
    console.log(`QA screenshot: ${screenshotPath}`);
    console.log("PASS: onboarding, tool calls, streamed stages and text, scroll following, interrupted stream fallback, SQLite, and chat after demo reset");
  } finally {
    if (page) page.close();
    if (appProcess) {
      appProcess.kill();
      await Promise.race([waitForExit(appProcess), delay(3000)]);
    }
    mock.closeAllConnections();
    mock.close();
    await removeUserData(userData);
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
