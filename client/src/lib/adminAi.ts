import { parseJson } from "@/lib/djangoEnergy";

/** IA de l'administration : lecture seule, l'humain décide (backend : energy/admin_ai.py). */
export type ReviewItem = {
  severity: "CRITIQUE" | "ELEVEE" | "MOYENNE";
  kind: string;
  meter_id: string;
  sector: string;
  reason: string;
  since: string | null;
};
export type DayKwh = { date: string; kwh: number; fc?: number };
export type Forecast = {
  method: string;
  scope: string;
  history: DayKwh[];
  forecast: DayKwh[];
  total_kwh: number | null;
  total_fc?: number;
};
export type DailySummary = {
  date: string;
  text: string;
  revenue: { total_fc: number; online_fc: number; resellers_fc: number; reseller_sales: number };
  recharges: { count: number; kwh: number };
  alerts: { total: number; by_severity: Record<string, number> };
  offline_meters: number;
  total_meters: number;
  to_review: number;
};
export type StatAnswer = { intent: string | null; engine: string; answer: string };
export type DraftKind = "CREDIT_BAS" | "HORS_LIGNE" | "VERIFICATION" | "PANNE_SECTEUR" | "LIBRE";
export type Draft = { kind: DraftKind; engine: string; text: string; sent: false; note: string };
export type AiUsage = {
  month: string;
  questions: number;
  by_engine: { deepseek: number; local: number; secours: number };
  refused: number;
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: number;
  cost_cdf: number;
  projected_month_usd: number;
  projected_month_cdf: number;
  daily_limit_per_user: number;
  llm_configured: boolean;
  model: string;
};

const auth = (token: string) => ({ Authorization: `Bearer ${token}` });

async function get<T>(token: string, path: string): Promise<T> {
  return parseJson<T>(await fetch(path, { headers: auth(token) }));
}

async function post<T>(token: string, path: string, body: unknown): Promise<T> {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...auth(token) },
    body: JSON.stringify(body),
  });
  return parseJson<T>(response);
}

export const getReviewItems = (token: string) => get<{ items: ReviewItem[] }>(token, "/api/admin/ia/a-verifier/");
export const getDailySummary = (token: string) => get<DailySummary>(token, "/api/admin/ia/resume/");
export const getAiUsage = (token: string) => get<AiUsage>(token, "/api/admin/ia/usage/");
export const getForecast = (token: string, meterId = "") =>
  get<Forecast>(token, `/api/admin/ia/prevision/${meterId ? `?meter=${encodeURIComponent(meterId)}` : ""}`);
export const askStats = (token: string, question: string) => post<StatAnswer>(token, "/api/admin/ia/question/", { question });
export const draftMessage = (token: string, kind: DraftKind, meterId: string, note: string) =>
  post<Draft>(token, "/api/admin/ia/brouillon/", { kind, meter_id: meterId, note });
