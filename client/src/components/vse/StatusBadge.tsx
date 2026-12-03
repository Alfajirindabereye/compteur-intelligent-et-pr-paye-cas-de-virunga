import type { ReactNode } from "react";

import { cn } from "@/lib/utils";
import { t } from "@/i18n";

/**
 * Badge d'état sobre et réutilisable.
 * Un point de couleur + un libellé en petites capitales, encadré d'une bordure
 * fine : lisible, jamais criard, identique sur toutes les pages.
 */
export type StatusTone =
  | "success"
  | "neutral"
  | "warning"
  | "danger"
  | "info"
  | "brand";

const TONES: Record<StatusTone, { wrap: string; dot: string }> = {
  success: {
    wrap: "border-brand-blue-ink/40 bg-brand-blue-ink/10 text-slate-900",
    dot: "bg-brand-blue",
  },
  neutral: {
    wrap: "border-slate-300 bg-slate-100 text-slate-700",
    dot: "bg-slate-400",
  },
  warning: {
    wrap: "border-amber-500/40 bg-amber-500/10 text-slate-900",
    dot: "bg-amber-500",
  },
  // Avertissement = orange doux ; critique = orange plein avec texte navy
  // (seule couleur disponible pour signaler un danger dans la palette).
  danger: {
    wrap: "border-amber-500 bg-amber-500 text-slate-900",
    dot: "bg-slate-900",
  },
  info: {
    wrap: "border-slate-300 bg-slate-50 text-slate-700",
    dot: "bg-slate-500",
  },
  brand: {
    wrap: "border-brand-blue-ink/40 bg-brand-blue-ink/10 text-slate-900",
    dot: "bg-brand-blue",
  },
};

/** États normalisés du projet : même libellé partout. */
export const DEVICE_STATES = {
  CONNECTE: { label: "CONNECTÉ", tone: "success" as StatusTone },
  HORS_LIGNE: { label: "HORS LIGNE", tone: "neutral" as StatusTone },
  EN_ATTENTE: { label: "EN ATTENTE", tone: "warning" as StatusTone },
  INACTIF: { label: "INACTIF", tone: "neutral" as StatusTone },
  ERREUR: { label: "ERREUR", tone: "danger" as StatusTone },
} as const;

export type DeviceStateKey = keyof typeof DEVICE_STATES;

export function StatusBadge({
  tone = "neutral",
  children,
  className,
  pulse = false,
}: {
  tone?: StatusTone;
  children: ReactNode;
  className?: string;
  pulse?: boolean;
}) {
  const style = TONES[tone] ?? TONES.neutral;
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-[.1em] whitespace-nowrap",
        style.wrap,
        className
      )}
    >
      <span
        className={cn(
          "h-1.5 w-1.5 shrink-0 rounded-full",
          style.dot,
          pulse && "animate-pulse"
        )}
      />
      {children}
    </span>
  );
}

export function DeviceStateBadge({
  state,
  pulse = false,
  className,
}: {
  state: DeviceStateKey;
  pulse?: boolean;
  className?: string;
}) {
  const config = DEVICE_STATES[state] ?? DEVICE_STATES.HORS_LIGNE;
  return (
    <StatusBadge tone={config.tone} pulse={pulse} className={className}>
      {t(config.label)}
    </StatusBadge>
  );
}
