import { useCallback, useEffect, useState, type FormEvent } from "react";
import { AlertTriangle, ClipboardCopy, FileText, ListChecks, Loader2, MessageSquare, RefreshCw, TrendingUp, Wallet } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { t } from "@/i18n";
import {
  askStats,
  draftMessage,
  getAiUsage,
  getDailySummary,
  getForecast,
  getReviewItems,
  type AiUsage,
  type DailySummary,
  type Draft,
  type DraftKind,
  type Forecast,
  type ReviewItem,
  type StatAnswer,
} from "@/lib/adminAi";
import { formatDate, formatDateTime, formatFc, formatKwh, formatNumber } from "@/lib/format";

const SEVERITY: Record<ReviewItem["severity"], { label: string; tone: string }> = {
  CRITIQUE: { label: "Critique", tone: "border-red-500/40 bg-red-500/5 text-danger-ink" },
  ELEVEE: { label: "Élevée", tone: "border-amber-500/40 bg-amber-500/5 text-warning-ink" },
  MOYENNE: { label: "Moyenne", tone: "border-border bg-muted text-muted-foreground" },
};
const DRAFT_KINDS: { value: DraftKind; label: string }[] = [
  { value: "CREDIT_BAS", label: "Crédit bas" },
  { value: "HORS_LIGNE", label: "Compteur hors ligne" },
  { value: "VERIFICATION", label: "Visite de vérification" },
  { value: "PANNE_SECTEUR", label: "Panne dans le secteur" },
  { value: "LIBRE", label: "Message libre" },
];

function Block({ icon: Icon, title, children, action }: {
  icon: typeof ListChecks;
  title: string;
  children: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <div className="rounded-xl border border-border p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-sm font-semibold">
          <Icon aria-hidden className="h-4 w-4" />{t(title)}
        </h3>
        {action}
      </div>
      <div className="mt-4">{children}</div>
    </div>
  );
}

/**
 * IA de l'administration, en LECTURE SEULE : liste « à vérifier », résumé du jour, prévision,
 * questions sur des statistiques prédéfinies, brouillons de messages et coût estimé.
 * Rien ici ne coupe un compteur ni n'envoie de message : l'administrateur décide.
 */
export function AdminAI({ token }: { token: string }) {
  const [items, setItems] = useState<ReviewItem[] | null>(null);
  const [summary, setSummary] = useState<DailySummary | null>(null);
  const [usage, setUsage] = useState<AiUsage | null>(null);
  const [forecast, setForecast] = useState<Forecast | null>(null);
  const [forecastMeter, setForecastMeter] = useState("");
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<StatAnswer | null>(null);
  const [draftKind, setDraftKind] = useState<DraftKind>("CREDIT_BAS");
  const [draftMeter, setDraftMeter] = useState("");
  const [draftNote, setDraftNote] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [draftText, setDraftText] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");

  const run = async <T,>(key: string, task: () => Promise<T>): Promise<T | undefined> => {
    setBusy(key);
    setError("");
    try {
      return await task();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("Service momentanément indisponible."));
      return undefined;
    } finally {
      setBusy(null);
    }
  };

  const load = useCallback(async () => {
    setBusy("load");
    setError("");
    try {
      const [review, day, cost, prevision] = await Promise.all([
        getReviewItems(token), getDailySummary(token), getAiUsage(token), getForecast(token),
      ]);
      setItems(review.items);
      setSummary(day);
      setUsage(cost);
      setForecast(prevision);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("Service momentanément indisponible."));
    } finally {
      setBusy(null);
    }
  }, [token]);

  useEffect(() => {
    void load();
  }, [load]);

  const submitQuestion = async (event: FormEvent) => {
    event.preventDefault();
    if (!question.trim()) return;
    const result = await run("question", () => askStats(token, question.trim()));
    if (result) setAnswer(result);
  };
  const submitForecast = async (event: FormEvent) => {
    event.preventDefault();
    const result = await run("forecast", () => getForecast(token, forecastMeter.trim()));
    if (result) setForecast(result);
  };
  const submitDraft = async (event: FormEvent) => {
    event.preventDefault();
    const result = await run("draft", () => draftMessage(token, draftKind, draftMeter.trim(), draftNote.trim()));
    if (result) {
      setDraft(result);
      setDraftText(result.text);
    }
  };
  const peak = Math.max(1, ...(forecast?.forecast ?? []).map(day => day.kwh));

  return (
    <section className="rounded-xl border border-border bg-card shadow-sm" aria-labelledby="admin-ai-title">
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-border p-6">
        <div>
          <h2 id="admin-ai-title" className="flex items-center gap-2 text-lg font-semibold">
            <ListChecks aria-hidden className="h-5 w-5" />
            {t("Aide à la décision (IA, lecture seule)")}
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            {t("L'IA signale et propose ; elle ne coupe aucun compteur et n'envoie aucun message. Vous décidez.")}
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={() => void load()} disabled={busy === "load"}>
          {busy === "load" ? <Loader2 aria-hidden className="h-4 w-4 animate-spin" /> : <RefreshCw aria-hidden className="h-4 w-4" />}
          {t("Actualiser")}
        </Button>
      </div>
      {error && <p role="alert" className="px-6 pt-4 text-sm text-destructive">{error}</p>}

      <div className="grid gap-4 p-6 xl:grid-cols-2">
        <Block icon={FileText} title="Résumé du jour">
          {summary ? <p className="text-sm leading-6">{t(summary.text)}</p> : <p className="text-sm text-muted-foreground">{t("Chargement…")}</p>}
        </Block>

        <Block icon={Wallet} title="Usage de l'IA ce mois-ci">
          {usage ? (
            <dl className="grid grid-cols-2 gap-2 text-sm">
              <dt className="text-muted-foreground">{t("Questions")}</dt>
              <dd className="tabular-nums">{usage.questions} ({usage.by_engine.deepseek} DeepSeek · {usage.by_engine.local} {t("local")} · {usage.by_engine.secours} {t("secours")})</dd>
              <dt className="text-muted-foreground">{t("Coût estimé")}</dt>
              <dd className="tabular-nums">{formatNumber(usage.cost_usd, 2)} US$ · {formatFc(usage.cost_cdf)}</dd>
              <dt className="text-muted-foreground">{t("Projection du mois")}</dt>
              <dd className="tabular-nums">{formatNumber(usage.projected_month_usd, 2)} US$ · {formatFc(usage.projected_month_cdf)}</dd>
              <dt className="text-muted-foreground">{t("Modèle")}</dt>
              <dd>{usage.llm_configured ? usage.model : t("non configuré (moteur local)")}</dd>
              <dt className="text-muted-foreground">{t("Limite par personne")}</dt>
              <dd className="tabular-nums">{usage.daily_limit_per_user} {t("questions par jour")}</dd>
            </dl>
          ) : <p className="text-sm text-muted-foreground">{t("Chargement…")}</p>}
        </Block>

        <div className="xl:col-span-2">
          <Block icon={AlertTriangle} title="À vérifier">
            {items && items.length === 0 && <p className="text-sm text-muted-foreground">{t("Rien à vérifier pour le moment.")}</p>}
            {items && items.length > 0 && (
              <ul className="space-y-2">
                {items.map(item => (
                  <li key={`${item.kind}-${item.meter_id}`} className={`vse-alert-in rounded-xl border p-4 text-sm ${SEVERITY[item.severity].tone}`}>
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                      <span className="font-semibold">{t(SEVERITY[item.severity].label)}</span>
                      <span className="font-mono text-foreground">{item.meter_id}</span>
                      <span className="text-muted-foreground">{item.sector}</span>
                      {item.since && <span className="text-xs text-muted-foreground">{formatDateTime(item.since)}</span>}
                    </div>
                    <p className="mt-1 text-foreground">{t(item.reason)}</p>
                  </li>
                ))}
              </ul>
            )}
          </Block>
        </div>

        <Block icon={TrendingUp} title="Prévision sur 7 jours">
          <form onSubmit={submitForecast} className="flex flex-wrap items-end gap-2">
            <div className="min-w-0 flex-1">
              <Label htmlFor="ai-forecast-meter" className="text-xs">{t("Compteur (vide : tout le réseau)")}</Label>
              <Input id="ai-forecast-meter" value={forecastMeter} onChange={event => setForecastMeter(event.target.value)} className="mt-1 h-10" />
            </div>
            <Button type="submit" variant="outline" className="h-10" disabled={busy === "forecast"}>{t("Calculer")}</Button>
          </form>
          {forecast && (
            <div className="mt-4">
              <p className="text-xs text-muted-foreground">
                {forecast.scope === "réseau" ? t("Tout le réseau") : forecast.scope} · {t(forecast.method)}
              </p>
              {forecast.forecast.length > 0 ? (
                <>
                  <ul className="mt-2 space-y-1">
                    {forecast.forecast.map(day => (
                      <li key={day.date} className="grid grid-cols-[88px_1fr_88px] items-center gap-2 text-xs tabular-nums">
                        <span>{formatDate(day.date)}</span>
                        <span className="h-2 rounded-full bg-muted">
                          <span className="block h-2 rounded-full bg-brand-blue" style={{ width: `${(day.kwh / peak) * 100}%` }} />
                        </span>
                        <span className="text-right">{formatKwh(day.kwh)}</span>
                      </li>
                    ))}
                  </ul>
                  <p className="mt-2 text-sm font-semibold tabular-nums">
                    {t("Total prévu")} : {formatKwh(forecast.total_kwh ?? 0)} · {formatFc(forecast.total_fc ?? 0)}
                  </p>
                </>
              ) : <p className="mt-2 text-sm text-muted-foreground">{t("Pas encore assez de mesures pour prévoir.")}</p>}
            </div>
          )}
        </Block>

        <Block icon={MessageSquare} title="Question sur les statistiques">
          <form onSubmit={submitQuestion} className="flex gap-2">
            <Input
              value={question}
              onChange={event => setQuestion(event.target.value)}
              placeholder={t("Ex. : combien avons-nous encaissé cette semaine ?")}
              aria-label={t("Question sur les statistiques")}
              maxLength={300}
              className="h-10"
            />
            <Button type="submit" variant="outline" className="h-10" disabled={busy === "question" || !question.trim()}>{t("Demander")}</Button>
          </form>
          {answer && <p className="mt-4 text-sm leading-6" aria-live="polite">{t(answer.answer)}</p>}
          <p className="mt-2 text-xs text-muted-foreground">{t("Réponses tirées de requêtes prévues à l'avance ; aucune requête libre sur la base.")}</p>
        </Block>

        <div className="xl:col-span-2">
          <Block icon={FileText} title="Brouillon de message à un client">
            <form onSubmit={submitDraft} className="grid gap-2 sm:grid-cols-[1fr_1fr_2fr_auto] sm:items-end">
              <div>
                <Label htmlFor="ai-draft-kind" className="text-xs">{t("Sujet")}</Label>
                <select
                  id="ai-draft-kind"
                  value={draftKind}
                  onChange={event => setDraftKind(event.target.value as DraftKind)}
                  className="mt-1 h-10 w-full rounded-md border border-input bg-transparent px-2 text-sm"
                >
                  {DRAFT_KINDS.map(kind => <option key={kind.value} value={kind.value}>{t(kind.label)}</option>)}
                </select>
              </div>
              <div>
                <Label htmlFor="ai-draft-meter" className="text-xs">{t("Compteur")}</Label>
                <Input id="ai-draft-meter" value={draftMeter} onChange={event => setDraftMeter(event.target.value)} className="mt-1 h-10" />
              </div>
              <div>
                <Label htmlFor="ai-draft-note" className="text-xs">{t("Précision (facultatif)")}</Label>
                <Input id="ai-draft-note" value={draftNote} maxLength={300} onChange={event => setDraftNote(event.target.value)} className="mt-1 h-10" />
              </div>
              <Button type="submit" variant="outline" className="h-10" disabled={busy === "draft"}>{t("Rédiger")}</Button>
            </form>
            {draft && (
              <div className="mt-4 space-y-2">
                <textarea
                  value={draftText}
                  onChange={event => setDraftText(event.target.value)}
                  rows={4}
                  aria-label={t("Brouillon à relire")}
                  className="w-full rounded-md border border-input bg-transparent p-2 text-sm"
                />
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <p className="text-xs text-muted-foreground">{t(draft.note)}</p>
                  <Button type="button" variant="outline" size="sm" onClick={() => void navigator.clipboard?.writeText(draftText)}>
                    <ClipboardCopy aria-hidden className="h-4 w-4" />{t("Copier")}
                  </Button>
                </div>
              </div>
            )}
          </Block>
        </div>
      </div>
    </section>
  );
}
