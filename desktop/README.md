# Guardian of Your Health Windows Desktop

## GitHub 调研结论

| 项目 | 可借鉴内容 | 不直接采用的部分 |
| --- | --- | --- |
| [health-compass](https://github.com/barun-saha/health-compass) | Electron 主进程/渲染进程隔离、React + Vite、SQLite、Planner + Executor Agent、electron-builder | Ollama 强依赖、PDF/Poppler 系统依赖、Apache-2.0 代码需保留许可声明 |
| [workout-cool](https://github.com/Snouzy/workout-cool) | 运动计划、训练记录、动作数据库的数据组织方式 | Next.js、PostgreSQL、Prisma、账号、订阅、Stripe、云分析 |
| [femtracker-agent](https://github.com/ChanMeng666/femtracker-agent) | Agent 分层、意图识别、健康数据工具调用、周期预测交互 | Supabase、Redis、LangGraph/Python 服务和云端隐私边界 |
| [medidiet-app](https://github.com/niksbanna/medidiet-app) | 营养目标、餐食计划、菜品选择和计划交互 | React Native、Gemini 强依赖、医疗疾病定位 |
| [health-reminder-assistant-client](https://github.com/wenbo030509/health-reminder-assistant-client) | Windows Electron 提醒、定时任务、桌面通知的产品边界 | 无明确许可证，不复制代码 |
| [apple-health-parser](https://github.com/cvyl/apple-health-parser) | Apple Health `export.xml` 的流式解析和数据归一化思路 | 包内许可标识与仓库元数据不一致，复用前必须再次核验 |
| [fit-decoder](https://github.com/ask77nl/fit-decoder) | JavaScript FIT/Garmin 文件解析 | 只作为候选解析器，先用固定 fixture 验证字段映射 |
| [ok-prosense-web](https://github.com/doytsujin/ok-prosense-web) | FIT/TCX/GPX 本地解析、内容识别格式、无上传的导入口设计 | 不采用其单页静态架构 |

## 选定架构

采用 `Electron + React + TypeScript + Vite + SQLite + electron-builder`，不以任何一个 GitHub 项目作为整包底座。

```text
Renderer: React + TypeScript + Vite
  - 现阶段通过 iframe 运行 health-assistant-prototype.html
  - 后续按“今日总览 -> 记录 -> 趋势 -> Agent -> 设置”逐步迁出模块
Preload: contextBridge 白名单 IPC
Main: Electron 窗口、文件对话框、通知、托盘、safeStorage、SQLite
Core: HealthRepository / AnalyticsEngine / HealthAgent / ImportPlugin
Agent: SafetyGate -> IntentPlanner -> ToolExecutor -> ResponseComposer
Provider: 本地规则（默认） / 用户自定义 OpenAI 兼容连接
```

### 为什么选择这套架构

1. 现有原型已经是完整的健康数据和交互规范，Electron 可以先把它包装成可提交的 Windows 程序，避免比赛阶段重写 UI。
2. `health-compass` 已验证 Electron 主进程承载 SQLite 与 Agent 工具调用是可行的，但它要求 Ollama 和 Poppler；本项目默认离线规则 Agent，不要求用户安装额外运行时。
3. `node:sqlite` 由 Node/Electron 运行时提供，可以避免 `sqlite3`/`better-sqlite3` 的 ABI 和 electron-rebuild 问题。若目标 Electron 版本运行时验证失败，仓库层只替换 `SqliteHealthRepository` 实现，不影响 UI 和 Agent 接口。
4. 数据库、导出、Agent 适配器全部位于主进程，渲染进程不能读取 API Key 或直接访问文件系统。

## 数据层边界

`HealthRepository` 是唯一持久化入口。正式表结构按模块拆分：

- `health_records`: `id`, `module`, `record_date`, `payload_json`, `source`, `external_id`, `created_at`, `updated_at`
- `meal_plans` / `meal_plan_days` / `meal_plan_items`
- `generated_recipes`
- `actions`
- `agent_memories`
- `agent_messages`
- `settings`

导入统一进入 `ImportPlugin`：

```ts
interface ImportPlugin {
  id: string;
  extensions: string[];
  sniff(input: Uint8Array, filename: string): boolean;
  parse(input: Uint8Array, filename: string): Promise<ImportedRecord[]>;
}
```

解析器先输出中间记录，再由 `ImportService` 做字段归一化、单位转换、`externalId` 去重和事务写入。支持范围按比赛演示优先级实现：CSV/TSV、Apple Health XML/ZIP、FIT、TCX、GPX、JSON。

## Agent 边界

Agent 不是独立聊天机器人，而是贯穿所有页面的分析与行动能力：

1. `SafetyGate` 检测急症、自伤等风险，直接返回就医/求助提示。
2. `IntentPlanner` 将自然语言转为结构化意图，如 `LOG_RECORD`、`QUERY_HISTORY`、`ANALYZE_TREND`、`GENERATE_MEAL_PLAN`。
3. `ToolExecutor` 只调用白名单工具：`HealthRepository`、`AnalyticsEngine`、`MealPlanService`、`ReminderService`。
4. `ResponseComposer` 输出解释、数据引用、行动清单和非诊断声明。

模型连接支持 OpenAI 兼容的 Chat Completions 接口。Base URL、模型 ID 和 Windows 加密后的密钥保存在同一份用户配置，密钥随服务地址绑定。旧版首次启动只带入完整的服务地址和模型 ID。连接测试分别显示文字和工具调用能力。健康数据分享由用户在设置中授权。

## 开发顺序

1. 用当前原型完成 Electron 外壳、SQLite 初始化、JSON 导出/恢复、Agent 配置安全存储。
2. 将原型中的 `HealthRepository`、`AnalyticsEngine`、`HealthAgent` 和导入器迁入 `src/core`，以单元测试固定计算结果。
3. 用 React 组件替换 iframe，保留现有布局和交互行为。
4. 增加 Windows 托盘、通知和定时提醒。
5. 接入 Mimo 适配器和固定演示数据，完成比赛版安装包。

## 运行

```powershell
cd desktop
npm install
npm run dev
npm run build:win
# 输出 dist/win-unpacked/Guardian of Your Health.exe

npm run package:win
# 输出 dist/Guardian-of-Your-Health-0.1.0-win-x64.zip

python scripts/generate-brand-assets.py
# 由根目录品牌 JPG 生成 build/icon.ico 和 NSIS BMP

npm run build:installer
# 输出 dist/Guardian-of-Your-Health-0.1.0-setup.exe
```

安装包使用根目录提供的 `Guardian of Your Health` 品牌图。程序、安装器和卸载器图标包含 `16` 到 `256` 像素七档尺寸，NSIS 使用完整组合标作为安装向导侧栏。

当前渲染端会自动同步根目录的 `health-assistant-prototype.html`，因此原型仍是单一 UI 来源，不会复制成两套逻辑。


## 本地食谱库

发布包使用 `src/renderer/public/meal-recipes.json`。同目录的 `recipe-data-notice.md` 说明版本、署名和许可，食谱详情中可打开对应来源。菜单页和桌面聊天均调用本地排餐接口。

重新导入使用 `python scripts/build-recipe-catalog.py <源数据目录>`，源数据目录包含：

- HowToCook 固定版本归档 `howtocook.zip`。版本号见导入脚本。
- Open Recipe Corpus 固定版本的 `data/recipes.jsonl`、`data/text/en.jsonl`，分别保存为 `recipes.jsonl` 和 `en.jsonl`。
- 简体中文翻译缓存 `zh-translations.jsonl`，每行是一个 JSON 数组，依次为上游英文文本和简体中文译文。可用 `scripts/translate-recipe-text.py` 从 Marian `Helsinki-NLP/opus-mt-en-zh` 版本 `408d9bc410a388e1d9aef112a2daba955b945255` 的 INT8 CTranslate2 转换生成。食谱保存译前文本供核对。排序、ID、去重和营养计算由导入脚本完成。
- USDA FoodData Central SR Legacy CSV 归档 `nutrition.zip`。

定量原创餐食的卡片数据维护在 `scripts/curated-meals.json`。运行 `node verify-meals-and-model.mjs` 可在隔离目录验证模型、隐私、食谱、计划、实际餐食和重启恢复。可传入打包后 Windows 可执行文件路径，验证同一套流程。
