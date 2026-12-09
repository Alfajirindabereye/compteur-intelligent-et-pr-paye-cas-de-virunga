import { useState } from "react";
import {
  Calculator,
  Check,
  Pencil,
  Pause,
  Play,
  Target,
  Trash2,
  X,
  AlertTriangle,
  CheckCircle2,
  XCircle,
} from "lucide-react";
import { t } from "@/i18n";
import { formatNumber } from "@/lib/format";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { EmptyState, LoadingState } from "@/components/vse/EmptyState";
import { SectionCard } from "@/components/vse/SectionCard";
import { StatusBadge, type StatusTone } from "@/components/vse/StatusBadge";
import {
  createEnergyPlan,
  deleteEnergyPlan,
  patchEnergyPlan,
  useDjangoEnergyPlans,
  type EnergyPlanMode,
  type EnergyPlanState,
} from "@/lib/djangoEnergy";

/**
 * « Programme d'énergie » : l'abonné fixe lui-même l'énergie qu'il veut
 * utiliser — pour la journée en cours ou sur une plage horaire
 * (ex. de 18 h à 22 h, 2 kWh). Le suivi (consommé, reste, projection) est
 * calculé par le serveur sur les relevés réels du compteur ; le programme
 * avertit à l'approche puis au dépassement, sans jamais couper l'alimentation.
 */

const STATUS_LABELS: Record<
  EnergyPlanState["status"],
  { label: string; tone: StatusTone }
> = {
  DEPASSE: { label: "Objectif dépassé", tone: "danger" },
  PROCHE: { label: "Objectif proche", tone: "warning" },
  EN_COURS: { label: "En cours", tone: "success" },
  A_VENIR: { label: "À venir", tone: "info" },
  TERMINE: { label: "Terminé", tone: "neutral" },
  INACTIF: { label: "En pause", tone: "neutral" },
};

const HOURS = Array.from({ length: 24 }, (_, hour) => hour);

const hourLabel = (hour: number) => `${String(hour).padStart(2, "0")}:00`;

// Deux décimales fixes, comme partout (lib/format.ts).
const formatKwh = (value: number) => formatNumber(value, 2);

function planTitle(plan: EnergyPlanState) {
  return plan.mode === "DAILY"
    ? t("{kwh} kWh pour aujourd'hui", { kwh: formatKwh(plan.target_kwh) })
    : `${formatKwh(plan.target_kwh)} kWh ${plan.period_label}`;
}

/** Barre de progression neutre : la couleur ne sert qu'à l'état réel. */
function PlanProgress({ plan }: { plan: EnergyPlanState }) {
  const percent = Math.max(0, Math.min(100, Math.round(plan.percent)));
  const barColor = plan.exceeded
    ? "bg-amber-500"
    : plan.near_limit
      ? "bg-amber-500"
      : "bg-brand-blue";
  return (
    <div>
      <div className="flex items-center justify-between text-xs text-muted-foreground">
        <span className="font-mono">{t("{kwh} kWh consommés", { kwh: formatKwh(plan.consumed_kwh) })}</span>
        <span className="font-mono">
          {plan.exceeded
            ? `+${formatKwh(plan.consumed_kwh - plan.target_kwh)} kWh au-delà de l'objectif`
            : `${formatKwh(plan.remaining_kwh)} kWh encore disponibles`}
        </span>
      </div>
      <div className="mt-1 h-2.5 w-full overflow-hidden rounded-full bg-muted">
        <div
          className={`h-full rounded-full transition-all duration-300 ${barColor}`}
          style={{ width: `${percent}%` }}
        />
      </div>
      <div className="mt-1 flex items-center justify-between text-xs text-muted-foreground">
        <span>{t("{percent} % de l'objectif", { percent })}</span>
        {plan.mode === "WINDOW" && plan.elapsed_percent !== null && (
          <span>{t("{percent} % de la plage écoulée", { percent: Math.round(plan.elapsed_percent) })}</span>
        )}
      </div>
    </div>
  );
}

function PlanCard({
  plan,
  busy,
  onToggle,
  onDelete,
  onSave,
}: {
  plan: EnergyPlanState;
  busy: boolean;
  onToggle: () => void;
  onDelete: () => void;
  onSave: (patch: {
    target_kwh: number;
    start_hour?: number | null;
    end_hour?: number | null;
  }) => void;
}) {
  const [editing, setEditing] = useState(false);
  // Suppression : action irréversible, confirmée par un second clic explicite.
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [target, setTarget] = useState(String(plan.target_kwh));
  const [start, setStart] = useState(plan.start_hour ?? 18);
  const [end, setEnd] = useState(plan.end_hour ?? 22);
  const status = STATUS_LABELS[plan.status] ?? STATUS_LABELS.EN_COURS;

  return (
    <div className="vse-card rounded-xl border border-border bg-card p-4 shadow-sm sm:p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="flex items-center gap-2 text-sm font-semibold">
            <Target aria-hidden className="h-4 w-4 shrink-0" />
            <span className="truncate">{planTitle(plan)}</span>
          </p>
          <p className="mt-1 text-xs text-muted-foreground">
            {plan.mode === "DAILY"
              ? t("Objectif de la journée, remis à zéro chaque minuit.")
              : t("Objectif récurrent sur cette plage, chaque jour.")}
          </p>
        </div>
        <StatusBadge tone={status.tone}>{status.label}</StatusBadge>
      </div>

      <div className="mt-4">
        <PlanProgress plan={plan} />
      </div>

      <p className="mt-2 text-xs leading-5 text-muted-foreground">{plan.message}</p>
      {plan.projection_kwh !== null && !plan.exceeded && (
        <p className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">
          <Calculator aria-hidden className="h-4 w-4 shrink-0" />
          {t("Au rythme actuel : environ")}{" "}
          <span className="font-mono font-semibold text-foreground">
            {formatKwh(plan.projection_kwh)} kWh
          </span>{" "}
          {plan.mode === "DAILY" ? t("en fin de journée.") : t("en fin de plage.")}
        </p>
      )}

      {editing ? (
        <div className="mt-4 space-y-2 rounded-xl border border-border bg-muted p-4">
          <div className="flex flex-wrap items-end gap-2">
            <label className="text-xs font-semibold uppercase tracking-[.12em] text-muted-foreground">
              {t("Objectif (kWh)")}
              <Input
                value={target}
                onChange={event => setTarget(event.target.value)}
                type="number"
                min="0.1"
                step="0.5"
                className="mt-1 h-9 w-28"
              />
            </label>
            {plan.mode === "WINDOW" && (
              <>
                <label className="text-xs font-semibold uppercase tracking-[.12em] text-muted-foreground">
                  De
                  <select
                    value={start}
                    onChange={event => setStart(Number(event.target.value))}
                    className="mt-1 block h-9 rounded-xl border border-border bg-card px-2 text-sm text-foreground"
                  >
                    {HOURS.map(hour => (
                      <option key={hour} value={hour}>
                        {hourLabel(hour)}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="text-xs font-semibold uppercase tracking-[.12em] text-muted-foreground">
                  À
                  <select
                    value={end}
                    onChange={event => setEnd(Number(event.target.value))}
                    className="mt-1 block h-9 rounded-xl border border-border bg-card px-2 text-sm text-foreground"
                  >
                    {HOURS.map(hour => (
                      <option key={hour} value={hour}>
                        {hourLabel(hour)}
                      </option>
                    ))}
                  </select>
                </label>
              </>
            )}
          </div>
          <div className="flex gap-2">
            <Button
              type="button"
              disabled={busy}
              className="h-9 bg-brand-blue hover:brightness-95"
              onClick={() => {
                const parsed = Number(target);
                if (!Number.isFinite(parsed) || parsed <= 0) return;
                onSave(
                  plan.mode === "WINDOW"
                    ? { target_kwh: parsed, start_hour: start, end_hour: end }
                    : { target_kwh: parsed }
                );
                setEditing(false);
              }}
            >
              <Check aria-hidden className="h-4 w-4" /> {t("Enregistrer")}
            </Button>
            <Button
              type="button"
              variant="outline"
              className="h-9"
              onClick={() => setEditing(false)}
            >
              <X aria-hidden className="h-4 w-4" /> {t("Annuler")}
            </Button>
          </div>
        </div>
      ) : (
        <div className="mt-4 flex flex-wrap gap-2">
          <Button
            type="button"
            variant="outline"
            disabled={busy}
            className="h-9"
            onClick={onToggle}
          >
            {plan.is_active ? (
              <>
                <Pause aria-hidden className="h-4 w-4" />{t("Mettre en pause")}</>
            ) : (
              <>
                <Play aria-hidden className="h-4 w-4" />{t("Reprendre le suivi")}</>
            )}
          </Button>
          <Button
            type="button"
            variant="outline"
            disabled={busy}
            className="h-9"
            onClick={() => setEditing(true)}
          >
            <Pencil aria-hidden className="h-4 w-4" />{t("Modifier")}</Button>
          {confirmDelete ? (
            <>
              <Button
                type="button"
                variant="destructive"
                disabled={busy}
                className="h-9"
                onClick={() => {
                  setConfirmDelete(false);
                  onDelete();
                }}
              >
                <Trash2 aria-hidden className="h-4 w-4" />{t("Oui, supprimer")}</Button>
              <Button
                type="button"
                variant="ghost"
                className="h-9"
                onClick={() => setConfirmDelete(false)}
              >
                {t("Annuler")}
              </Button>
            </>
          ) : (
            <Button
              type="button"
              variant="outline"
              disabled={busy}
              className="h-9 text-danger-ink hover:text-danger-ink"
              onClick={() => setConfirmDelete(true)}
            >
              <Trash2 aria-hidden className="h-4 w-4" />{t("Supprimer")}</Button>
          )}
        </div>
      )}
    </div>
  );
}

export function EnergyPlanPanel({
  token,
  onDone,
}: {
  token?: string | null;
  onDone?: () => void;
}) {
  const { data, error, isLoading } = useDjangoEnergyPlans(token);
  const [mode, setMode] = useState<EnergyPlanMode>("DAILY");
  const [target, setTarget] = useState("10");
  const [start, setStart] = useState(18);
  const [end, setEnd] = useState(22);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{
    kind: "ok" | "error";
    text: string;
  } | null>(null);

  const plans = data?.plans ?? [];
  const maxPlans = data?.max_plans ?? 10;
  const full = plans.length >= maxPlans;

  const run = async (action: () => Promise<unknown>, success?: string) => {
    setBusy(true);
    setMessage(null);
    try {
      await action();
      if (success) setMessage({ kind: "ok", text: success });
      onDone?.();
    } catch (cause) {
      setMessage({
        kind: "error",
        text:
          cause instanceof Error
            ? cause.message
            : t("Opération impossible pour le moment."),
      });
    } finally {
      setBusy(false);
    }
  };

  const submit = () => {
    if (!token) return;
    const parsed = Number(target);
    if (!Number.isFinite(parsed) || parsed <= 0) {
      setMessage({ kind: "error", text: t("Indiquez un objectif en kWh supérieur à zéro.") });
      return;
    }
    if (mode === "WINDOW" && start >= end) {
      setMessage({
        kind: "error",
        text: t("L'heure de début doit précéder l'heure de fin."),
      });
      return;
    }
    void run(
      async () => {
        await createEnergyPlan(token, {
          mode,
          target_kwh: parsed,
          ...(mode === "WINDOW" ? { start_hour: start, end_hour: end } : {}),
        });
      },
      mode === "DAILY"
        ? t("Objectif de {kwh} kWh défini pour aujourd'hui.", { kwh: formatKwh(parsed) })
        : t("Objectif de {kwh} kWh défini de {start} à {end}.", { kwh: formatKwh(parsed), start: hourLabel(start), end: hourLabel(end) })
    );
  };

  return (
    <SectionCard
      id="panel-plan"
      eyebrow="Maîtrise de la consommation"
      icon={<Target aria-hidden className="h-4 w-4" />}
      title={t("Objectif de kWh")}
      hint="Définissez l'énergie que vous voulez utiliser : pour la journée, ou de telle heure à telle heure. Le suivi s'appuie sur vos relevés réels ; un dépassement déclenche une alerte."
      actions={
        <StatusBadge tone="info">
          {plans.length}/{maxPlans} programmes
        </StatusBadge>
      }
      bodyClassName="space-y-4"
    >
      <form
        aria-label={t("Définir un objectif de consommation")}
        className="rounded-xl border border-border bg-muted p-4 sm:p-4"
        onSubmit={event => {
          event.preventDefault();
          submit();
        }}
      >
        <div className="flex flex-wrap gap-2" role="group" aria-label={t("Type d'objectif")}>
          {(
            [
              { code: "DAILY" as EnergyPlanMode, label: "Pour aujourd'hui" },
              { code: "WINDOW" as EnergyPlanMode, label: "De telle heure à telle heure" },
            ]
          ).map(option => {
            const active = mode === option.code;
            return (
              <button
                key={option.code}
                type="button"
                aria-pressed={active}
                onClick={() => setMode(option.code)}
                className={`rounded-xl border px-4 py-2 text-xs font-semibold transition-colors duration-150 ${
                  active
                    ? "border-brand-blue-ink bg-card text-foreground"
                    : "border-border bg-card text-muted-foreground hover:bg-muted"
                }`}
              >
                {option.label}
              </button>
            );
          })}
        </div>

        <div className="mt-4 flex flex-wrap items-end gap-2">
          <label className="text-xs font-semibold uppercase tracking-[.12em] text-muted-foreground">{t("Énergie voulue (kWh)")}<Input
              value={target}
              onChange={event => setTarget(event.target.value)}
              type="number"
              inputMode="decimal"
              min="0.1"
              step="0.5"
              placeholder="10"
              className="mt-1 h-10 w-32"
            />
          </label>
          {mode === "WINDOW" && (
            <>
              <label className="text-xs font-semibold uppercase tracking-[.12em] text-muted-foreground">
                {t("De")}
                <select
                  value={start}
                  onChange={event => setStart(Number(event.target.value))}
                  className="mt-1 block h-10 rounded-xl border border-border bg-card px-2 text-sm text-foreground"
                >
                  {HOURS.map(hour => (
                    <option key={hour} value={hour}>
                      {hourLabel(hour)}
                    </option>
                  ))}
                </select>
              </label>
              <label className="text-xs font-semibold uppercase tracking-[.12em] text-muted-foreground">
                {t("À")}
                <select
                  value={end}
                  onChange={event => setEnd(Number(event.target.value))}
                  className="mt-1 block h-10 rounded-xl border border-border bg-card px-2 text-sm text-foreground"
                >
                  {HOURS.map(hour => (
                    <option key={hour} value={hour}>
                      {hourLabel(hour)}
                    </option>
                  ))}
                </select>
              </label>
            </>
          )}
          <Button
            type="submit"
            disabled={busy || !token || full}
            className="h-10 bg-brand-blue hover:brightness-95"
          >
            <Target aria-hidden className="h-4 w-4" />{t("Définir l'objectif")}</Button>
        </div>

        <p className="mt-4 text-xs leading-5 text-muted-foreground">
          {t("Exemples : « 10 kWh pour aujourd'hui », ou « 2 kWh de 18 h à 22 h » pour maîtriser le pic du soir. Le programme avertit à l'approche puis au dépassement de l'objectif ; il ne coupe jamais l'alimentation — la coupure reste régie par votre solde.")}
        </p>
        {full && (
          <p className="mt-2 flex items-start gap-2 text-xs text-foreground">
            <AlertTriangle aria-hidden className="h-4 w-4 text-warning-ink" />
            {t("Vous avez atteint {n} programmes : supprimez-en un pour en créer un nouveau.", { n: maxPlans })}
          </p>
        )}
        {message && (
          <p
            className="mt-2 flex items-start gap-2 text-xs text-foreground"
            role={message.kind === "error" ? "alert" : "status"}
          >
            {message.kind === "error" ? (
              <XCircle aria-hidden className="h-4 w-4 text-danger-ink" />
            ) : (
              <CheckCircle2 aria-hidden className="h-4 w-4 text-success-ink" />
            )}
            {message.text}
          </p>
        )}
      </form>

      {isLoading && !data && <LoadingState label={t("Chargement de vos objectifs…")} />}

      {!isLoading && error && plans.length === 0 && (
        <EmptyState
          icon={<XCircle aria-hidden className="h-6 w-6 text-danger-ink" />}
          title={t("Objectifs indisponibles")}
          description={error.message}
          compact
        />
      )}

      {!isLoading && !error && plans.length === 0 && (
        <EmptyState
          icon={<Target aria-hidden className="h-6 w-6" />}
          title={t("Aucun objectif défini")}
          description={t("Fixez par exemple 10 kWh pour la journée : l'application compare ensuite votre consommation réelle à l'objectif et vous prévient avant le dépassement.")}
          compact
        />
      )}

      {plans.length > 0 && (
        <div className="space-y-4">
          {plans.map(plan => (
            <PlanCard
              key={plan.id}
              plan={plan}
              busy={busy || !token}
              onToggle={() => {
                if (!token) return;
                void run(() =>
                  patchEnergyPlan(token, plan.id, { is_active: !plan.is_active })
                );
              }}
              onDelete={() => {
                if (!token) return;
                void run(
                  () => deleteEnergyPlan(token, plan.id),
                  t("Programme supprimé.")
                );
              }}
              onSave={patch => {
                if (!token) return;
                void run(
                  () => patchEnergyPlan(token, plan.id, patch),
                  t("Objectif mis à jour.")
                );
              }}
            />
          ))}
        </div>
      )}
    </SectionCard>
  );
}
