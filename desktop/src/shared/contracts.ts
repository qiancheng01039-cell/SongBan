export type HealthRecordModule =
  | "body"
  | "nutrition"
  | "wellness"
  | "mind"
  | "sleep"
  | "checkup"
  | "period"
  | "finance"
  | "custom";

export interface HealthSnapshot {
  schemaVersion: 1;
  records: Record<HealthRecordModule, unknown[]>;
  generatedRecipes: unknown[];
  profile: Record<string, unknown>;
  plan: Record<string, unknown> | null;
  reminders: Record<string, unknown>;
  mimo: {
    baseUrl?: string;
    modelId?: string;
    adapter?: string;
  };
  actions: unknown[];
  memory: unknown[];
  messages: unknown[];
}

export interface AgentConnectionInput {
  baseUrl: string;
  modelId: string;
  adapter?: string;
  apiKey?: string;
  clearApiKey?: boolean;
  shareHealth?: boolean;
}

export interface ModelRuntimeConfig {
  baseUrl: string;
  modelId: string;
  apiKey?: string;
  enabled: boolean;
  shareHealth: boolean;
  supportsTools: boolean;
}

export interface AgentConfigStatus {
  baseUrl: string;
  modelId: string;
  adapter: string;
  hasApiKey: boolean;
  secureStorageAvailable: boolean;
  keySource: "secure-storage" | "none";
  enabled: boolean;
  shareHealth: boolean;
  connection?: AgentConnectionResult;
}

export interface PendingAgentOperation {
  token: string;
  kind: "create" | "update" | "delete";
  module: HealthRecordModule;
  recordId?: string;
  description: string;
  patch?: Record<string, unknown>;
  data?: Record<string, unknown>;
}

export type PlanSource = "model" | "template";

export interface AgentMessage {
  id: string;
  role: "user" | "agent" | "system";
  text: string;
  citations?: string[];
  actions?: string[];
  disclaimer?: string;
  mode?: "mimo" | "offline";
  planSource?: PlanSource;
  modelId?: string;
  reportedModelId?: string;
  pendingOperation?: PendingAgentOperation;
  undoId?: string;
  createdAt?: string;
}

export interface AgentReply {
  message: AgentMessage;
  planSource?: PlanSource;
  snapshot: HealthSnapshot;
  mode: "mimo" | "offline";
  fallbackToRules?: boolean;
  mealPlanRequest?: { goal?: string; style?: string };
}

export type AgentChatProgress =
  | { type: "stage"; stage: "waiting" | "analyzing" | "records" | "web" | "plan" | "tool" | "offline" }
  | { type: "text"; delta: string };

export interface AgentConnectionResult {
  ok: boolean;
  message: string;
  supportsTools?: boolean;
  modelId?: string;
  reportedModelId?: string;
}

export type MealSlot = "breakfast" | "lunch" | "dinner";

export interface MealRecipe {
  id: string;
  name: string;
  aliases?: string[];
  collection?: "submitted-chinese";
  slots: MealSlot[];
  ingredients: string;
  steps: string[];
  servings: number;
  minutes?: number | null;
  cuisine: string;
  method: string;
  tags: string[];
  allergens: string[];
  calories: number | null;
  protein: number | null;
  source: {
    url: string;
    title: string;
    license: string;
    credit: string;
    revision: string;
    translated?: boolean;
    referenceUrl?: string;
    referenceLabel?: string;
  };
  nutritionSources?: string[];
}

export interface MealPlannerInput {
  startDate: string;
  style: string;
  calories?: number | null;
  protein?: number | null;
  excluded?: string[];
  generation?: number;
  previousDays?: MealDay[];
  recentRecipeIds?: string[];
}

export interface PlannedMeal {
  recipeId: string;
  portions: number;
}

export interface MealDay {
  date: string;
  meals: Partial<Record<MealSlot, PlannedMeal>>;
}

export interface MealPlanResult {
  days: MealDay[];
  limited: boolean;
  changedMeals?: number;
}

export interface MealSuggestionInput {
  slot: MealSlot;
  currentRecipeId?: string;
  excludedRecipeIds?: string[];
  excluded?: string[];
  calories?: number | null;
  protein?: number | null;
}

export interface MealSuggestion extends PlannedMeal {
  reason: string;
}

export interface HealthDesktopApi {
  songBan(input: unknown): Promise<unknown>;
  getStatus(): Promise<{
    schemaVersion: 1;
    databasePath: string;
    secureStorageAvailable: boolean;
  }>;
  loadSnapshot(): Promise<HealthSnapshot>;
  saveSnapshot(snapshot: HealthSnapshot): Promise<HealthSnapshot>;
  saveSnapshotChanges(input: { base: HealthSnapshot; snapshot: HealthSnapshot }): Promise<HealthSnapshot>;
  importSnapshot(): Promise<HealthSnapshot | null>;
  exportSnapshot(): Promise<string | null>;
  resetSnapshot(): Promise<HealthSnapshot>;
  checkPeriodReminders(): Promise<boolean>;
  getAgentConfig(): Promise<AgentConfigStatus>;
  saveAgentConfig(input: AgentConnectionInput): Promise<AgentConfigStatus>;
  testAgentConnection(input?: AgentConnectionInput): Promise<AgentConnectionResult>;
  loadMealRecipes(): Promise<MealRecipe[]>;
  planMeals(input: MealPlannerInput): Promise<MealPlanResult>;
  suggestMeal(input: MealSuggestionInput): Promise<MealSuggestion>;
  chatWithAgent(message: string, onProgress?: (progress: AgentChatProgress) => void): Promise<AgentReply>;
  confirmAgentOperation(token: string): Promise<AgentReply>;
  cancelAgentOperation(token: string): Promise<AgentReply>;
  undoAgentWrite(undoId: string): Promise<AgentReply>;
  notify(title: string, body: string): Promise<boolean>;
}

declare global {
  interface Window {
    healthDesktop: HealthDesktopApi;
  }
}
