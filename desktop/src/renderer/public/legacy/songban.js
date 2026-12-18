(() => {
  if (!desktopBridgeAvailable()) return;
  const el = id => document.getElementById("sb" + id);
  const labels = {
    sitting: "坐姿", standing: "站姿", away: "离开画面", unknown: "待确认", reading: "阅读",
    writing: "书写", computer: "使用电脑", phone: "使用手机", drink: "饮水",
    start: "开始专注", end: "结束专注", complete: "确认完成", resume: "继续专注",
    pause: "暂停专注", book: "约定合书后提醒", later: "约定稍后提醒", cancel: "姿态变化或暂停，约定取消",
    dismiss: "已知晓提醒", deadline: "到达约定时间", book_closed: "检测到合书，再次提醒",
    remind: "该换个姿势了", uncertain: "观测中断，冻结计时", gap: "设备过期记录缺失"
  };
  const clock = value => [Math.floor(value / 60), value % 60].map(x => String(x).padStart(2, "0")).join(":");
  const time = ts => new Date(ts).toLocaleTimeString("zh-CN", { hour12: false });
  el("Focus").hidden = el("Pair").hidden = false;
  el("Focus").innerHTML = [
    '<div class="sb-flex"><h3 class="panel-title">学习专注</h3><button class="sb-link" id="sbDevice">连接松果 CAM</button></div>',
    '<div class="sb-row" id="sbIdle"><p class="panel-caption" id="sbHint"></p>',
    '<button class="button" id="sbSetup">配对设备</button></div>',
    '<form class="sb-row" id="sbStart" hidden><input id="sbTask" maxlength="48" aria-label="专注任务" placeholder="这次想完成什么？">',
    '<button class="button">开始专注</button></form>',
    '<div class="sb-row" id="sbActive" hidden><span id="sbTime"></span>',
    '<div class="sb-desc"><strong id="sbTitle"></strong><p class="panel-caption" id="sbPose"></p></div>',
    '<div class="sb-flex"><button class="button secondary" id="sbToggle"></button>',
    '<button class="button secondary" data-op="end">结束</button><button class="button" data-op="complete">确认完成</button></div></div>',
    '<div class="sb-flex" id="sbAlert" hidden><strong id="sbRemind"></strong>',
    '<button class="button secondary" data-op="book">合书再提醒</button>',
    '<button class="button secondary" data-op="later" id="sbDelay">延后 3 分钟</button>',
    '<button class="button" data-op="dismiss">知道了</button></div>',
    '<p id="sbStatus" class="panel-caption" role="status"></p>',
    '<p id="sbNext" class="panel-caption" role="status" hidden></p>',
    '<details id="sbDay"><summary>今日专注日记</summary><p id="sbText"></p>',
    '<ol id="sbEvents"></ol><button class="sb-link" id="sbAsk">请健康管家规划下一轮</button></details>'
  ].join("");
  el("Pair").innerHTML = [
    '<div class="sb-flex"><h3 class="panel-title">松果 CAM</h3><span id="sbLink"></span>',
    '<button class="sb-link" id="sbForget" hidden>解除配对</button></div>',
    '<p class="panel-caption" id="sbConnectHint">电脑和松果连接同一网络后，点设备上的「配对」，按屏幕填写。</p>',
    '<form class="sb-row" id="sbConnect">',
    '<label>设备地址<input id="sbHost" placeholder="192.168.1.10" required></label>',
    '<label>证书指纹<input id="sbPin" placeholder="16 位字母和数字" required autocomplete="off"></label>',
    '<label>配对码<input id="sbCode" type="password" inputmode="numeric" maxlength="6" autocomplete="off" required></label>',
    '<button class="button">配对</button></form>',
    '<section id="sbMap"><div class="sb-flex"><strong>面壁 MAP 密钥</strong>',
    '<span id="sbMapStatus" role="status"></span>',
    '<button type="button" class="sb-link" id="sbClearKey" hidden>清除设备密钥</button></div>',
    '<form id="sbKeyForm" class="sb-row">',
    '<button type="button" id="sbSavedKey" class="button" hidden>发送已保存的面壁密钥</button>',
    '<input type="password" id="sbMapKey" aria-label="面壁 MAP 密钥" maxlength="512" autocomplete="off" spellcheck="false" required placeholder="输入面壁个人 API Key">',
    '<button id="sbSendKey" type="submit" class="button">发送到松果</button></form>',
    '<p class="panel-caption" id="sbKeyHint"></p></section>',
    '<p class="panel-caption">专注时松果每 5 秒发图至面壁，在本地识别「你好，松伴」。唤醒或点「对话」后向面壁发送音视频，静默 60 秒结束。o5 可同步口述记录和提醒，连接失败时切到 o4.5 语音对话。请保持电脑端运行以接收提醒。</p>'
  ].join("");
  const setup = () => {
    setView("settings");
    el("Pair").scrollIntoView({ block: "start" });
    if (!current?.online) el("Host").focus();
    else if (!el("SavedKey").hidden) el("SavedKey").focus();
    else el("MapKey").focus();
  };
  el("Setup").onclick = el("Device").onclick = setup;
  el("Ask").onclick = () => prefillAgentChat("根据今天的专注日记，帮我安排下一轮学习和休息。");
  let pending = false;
  let current;
  let previousEvents = "";
  let voiceRevision = "";
  async function syncVoiceRecords(data) {
    if (!data.voiceSeq || !repository.desktopState || factoryResetting) return;
    const revision = data.device + ":" + data.voiceSeq;
    if (revision === voiceRevision) return;
    const base = repository.desktopState;
    await repository.pendingSave?.catch(() => {});
    if (factoryResetting || base !== repository.desktopState) return;
    const snapshot = await repository.loadDesktop();
    if (factoryResetting || base !== repository.desktopState) return;
    const changes = [];
    for (const [module, rows] of Object.entries(snapshot.records)) {
      if (!MODULES[module] || !Array.isArray(rows)) continue;
      const ids = new Set(state.records[module].map(row => row.id));
      for (const row of rows) {
        if (!String(row.id).startsWith("songban-") || ids.has(row.id)) continue;
        state.records[module].push({ ...row });
        (base.records[module] ??= []).push(row);
        changes.push(MODULES[module].short);
      }
    }
    voiceRevision = revision;
    if (changes.length) {
      renderOverview();
      renderRecordTable();
      renderAgentContext();
      if (activeView === "trends") renderTrends();
      showToast("松果已记录 · " + [...new Set(changes)].join("、"));
    }
  }
  function renderMap(data) {
    const source = data.state?.mapKey;
    const saved = modelConfig?.baseUrl === "https://api.modelbest.cn/v1" && modelConfig.hasApiKey;
    const idle = data.state?.mode === "idle";
    const editable = data.online && !data.simulated && idle && ["missing", "paired"].includes(source);
    el("Map").hidden = Boolean(data.simulated);
    el("MapStatus").textContent = data.online ? ({
      missing: "设备待配置", paired: "已保存在松果", local: "由设备本地管理"
    })[source] || "请更新设备到 0.3.2" : (data.host ? "等待设备上线" : "请先配对");
    el("KeyForm").hidden = data.online && (!source || source === "local");
    el("ClearKey").hidden = !editable || source !== "paired";
    el("SavedKey").hidden = !saved;
    el("SendKey").classList.toggle("secondary", Boolean(saved));
    el("MapKey").placeholder = saved ? "或输入另一枚面壁个人 API Key" : "输入面壁个人 API Key";
    for (const input of el("KeyForm").elements) input.disabled = !editable;
    let hint = "密钥经加密连接发送并保存在松果上。设备联网后可独立使用，在线解除配对时清除。";
    if (data.online && !source) hint = "更新松果上的松伴后，重新打开应用即可在这里发送密钥。";
    else if (source === "local") hint = "设备已通过终端或环境变量配置密钥。";
    else if (data.online && !idle) hint = "请先结束本轮专注，再修改密钥。";
    el("KeyHint").textContent = hint;
  }
  function render(data) {
    if (current?.device !== data.device) el("MapKey").value = "";
    current = data;
    const s = data.state;
    const active = Boolean(s && s.mode !== "idle");
    const sim = data.simulated;
    const status = data.online ? "已连接" : data.host ? "离线" : "未配对";
    el("Device").textContent = (sim ? "模拟设备" : "松果 CAM") + " · " + status;
    el("Device").classList.toggle("connected", data.online);
    el("Link").textContent = (data.host || "") + " " + status;
    el("Forget").hidden = !data.host;
    el("Connect").hidden = el("ConnectHint").hidden = data.online;
    renderMap(data);
    const missing = data.online && !sim && s.mapKey === "missing";
    el("Idle").hidden = Boolean(data.host) && (!missing || active);
    el("Setup").textContent = missing ? "配置密钥" : "配对设备";
    el("Hint").textContent = missing ? "发送面壁 MAP 密钥后可以开始专注。" : "连接后自动记录坐姿和站姿，连续 40 分钟时提醒休息。";
    el("Start").hidden = !data.online || active || missing;
    el("Active").hidden = !active;
    el("Alert").hidden = !(data.online && s?.ringing && s.mode === "running");
    el("Ask").hidden = Boolean(sim);
    let note = sim ? "模拟演示 · 12 秒提醒，最长延后 10 秒" :
      "开始后松果定时发图至面壁，在本地监听「你好，松伴」。连续坐或站 40 分钟提醒。";
    if (active) {
      el("Time").textContent = clock(s.seconds);
      el("Title").textContent = s.task;
      el("Pose").textContent = s.mode === "paused" ? "已暂停" :
        [labels[s.pose], s.activity === "unknown" ? "" : labels[s.activity], "连续同姿势时长"].filter(Boolean).join(" · ");
      el("Toggle").textContent = s.mode === "paused" ? "继续" : "暂停";
      el("Active").querySelectorAll("button").forEach(button => button.disabled = !data.online);
      el("Delay").textContent = sim ? "延后 10 秒" : "延后 3 分钟";
      el("Remind").textContent = s.proposal ? "确认约定 · " + labels[s.proposal] : "换个姿势，休息一下吧";
      if (!sim) note = s.mode === "paused" ? "观察已暂停" :
        ({ missing_key: "请结束本轮专注，在「我的设置」中配置面壁密钥", offline: "观测暂时中断，计时已冻结",
          waiting: "正在确认姿态", online: "MiniCPM-V 正在观察" })[s.vision] || "";
      if (s.promise) note += " · " + labels[s.promise] + "，最晚 " + clock(s.remaining);
      if (s.voice === "connecting") note += " · 正在连接 " + (s.voiceModel || "语音服务");
      if (s.voice === "talking") note += s.voiceModel ? " · " + s.voiceModel + " 对话中" : " · 对话中";
      if (s.voice === "idle" && s.wake === "listening") note += " · 说「你好，松伴」开始对话";
      if (s.wake === "unavailable") note += " · 请点松果上的「对话」";
      if (s.voice === "error") note += " · 语音暂不可用";
    }
    el("Status").textContent = data.error || (data.host ? note : "");
    el("Next").hidden = !data.nextReminder;
    if (data.nextReminder) {
      const { due, message } = data.nextReminder;
      const day = new Date(due).toDateString() === new Date().toDateString() ? "" : "明天 ";
      el("Next").textContent = (due <= Date.now() ? "提醒时间到" : "下次提醒 · " + day + time(due)) + " · " + message;
    }
    el("Text").textContent = data.diary.text;
    const key = JSON.stringify(data.diary.events);
    if (previousEvents !== key) {
      previousEvents = key;
      el("Events").replaceChildren(...data.diary.events.map(row => {
        const li = document.createElement("li");
        const stamp = document.createElement("time");
        stamp.textContent = time(row.ts);
        li.append(stamp, row.kind === "pose" ? labels[row.pose] : labels[row.kind], "  ", row.task);
        return li;
      }));
    }
  }
  async function action(action, extra = {}) {
    if (pending && action === "view") return;
    if (pending) return;
    pending = true;
    try {
      render(await desktopRequest("songBan", { action, ...extra }));
      await syncVoiceRecords(current);
      if (action === "pair") {
        el("Connect").reset();
        if (!current.simulated && current.state?.mapKey === "missing") setup();
        else setView("overview");
      }
      if (action === "configureMap") {
        el("MapKey").value = "";
        showToast(extra.source === "clear" ? "已清除松果上的密钥" : "密钥已保存在松果上，可以开始专注");
      }
      if (action === "start") el("Task").value = "";
    } catch (err) {
      if (action !== "view") showToast(err.message, "error");
      else el("Status").textContent = "设备服务暂不可用";
    } finally {
      pending = false;
    }
  }
  el("Connect").onsubmit = event => {
    event.preventDefault();
    const [host, port = "8765"] = el("Host").value.trim().split(":");
    void action("pair", { host, port: Number(port), pin: el("Pin").value.toUpperCase().replace(/[-\s]/g, ""),
      code: el("Code").value.trim() });
  };
  el("Start").onsubmit = event => {
    event.preventDefault();
    void action("start", { task: el("Task").value.trim() });
  };
  el("SavedKey").onclick = () => action("configureMap", { source: "saved", device: current.device });
  el("ClearKey").onclick = () => action("configureMap", { source: "clear", device: current.device });
  el("KeyForm").onsubmit = event => {
    event.preventDefault();
    void action("configureMap", { source: "manual", device: current.device, key: el("MapKey").value });
  };
  el("Forget").onclick = () => action("forget");
  el("Toggle").onclick = () => action(current.state.mode === "paused" ? "resume" : "pause");
  el("Focus").querySelectorAll("[data-op]").forEach(button => button.onclick = () => action(button.dataset.op));
  void action("view");
  setInterval(() => void action("view"), 1000);
})();
