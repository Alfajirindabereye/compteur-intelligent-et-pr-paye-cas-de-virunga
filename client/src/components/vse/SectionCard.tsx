import type { ReactNode } from "react";

import { cn } from "@/lib/utils";
import { t } from "@/i18n";

/** Carte de section du design system : même bordure, même rayon, même
 * hiérarchie typographique (sur-titre / titre / description) sur toutes les
 * pages. Remplace les cartes écrites au cas par cas.
 * Micro-interaction : la carte se soulève légèrement au survol, et apparaît
 * en fondu à l'affichage (voir `.vse-card` dans index.css).
 */
export function SectionCard({
  eyebrow,
  title,
  hint,
  icon,
  actions,
  children,
  className,
  bodyClassName,
  id,
}: {
  eyebrow?: string;
  title?: ReactNode;
  hint?: ReactNode;
  icon?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
  className?: string;
  bodyClassName?: string;
  id?: string;
}) {
  const hasHeader = Boolean(eyebrow || title || hint || actions || icon);
  return (
    <section
      id={id}
      className={cn(
        "vse-card rounded-xl border border-border bg-card text-card-foreground shadow-sm",
        className
      )}
    >
      {hasHeader && (
        <header className="flex flex-col gap-2 border-b border-border px-4 py-4 sm:flex-row sm:items-start sm:justify-between sm:px-6">
          <div className="flex min-w-0 items-start gap-2">
            {icon && (
              <span className="mt-1 shrink-0 text-muted-foreground">
                {icon}
              </span>
            )}
            <div className="min-w-0">
              {eyebrow && (
                <p className="text-xs font-semibold uppercase tracking-[.16em] text-muted-foreground">
                  {typeof eyebrow === "string" ? t(eyebrow) : eyebrow}
                </p>
              )}
              {title && (
                <h2 className="mt-1 text-lg font-semibold tracking-tight">
                  {title}
                </h2>
              )}
              {hint && (
                <p className="mt-1 text-xs leading-5 text-muted-foreground">
                  {typeof hint === "string" ? t(hint) : hint}
                </p>
              )}
            </div>
          </div>
          {actions && (
            <div className="flex shrink-0 flex-wrap items-center gap-2">
              {actions}
            </div>
          )}
        </header>
      )}
      <div className={cn("px-4 py-4 sm:px-6", bodyClassName)}>{children}</div>
    </section>
  );
}

/**
 * Carte d'indicateur : valeur mise en avant, unité, contexte, icône discrète.
 * Aucun aplat de couleur agressif — la couleur ne sert qu'à l'icône.
 */
export function KpiCard({
  label,
  value,
  unit,
  sub,
  icon,
  className,
  sparkline,
}: {
  label: string;
  value: ReactNode;
  unit?: string;
  sub?: ReactNode;
  icon?: ReactNode;
  className?: string;
  sparkline?: ReactNode;
}) {
  return (
    <div
      className={cn(
        "vse-card group flex flex-col rounded-xl border border-border bg-card p-4 shadow-sm hover:border-slate-300",
        className
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <p className="line-clamp-2 text-xs font-semibold uppercase tracking-[.08em] text-muted-foreground" title={label}>
          {label}
        </p>
        {icon && (
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-xl bg-muted text-muted-foreground transition-transform duration-200 group-hover:scale-105">
            {icon}
          </span>
        )}
      </div>
      <p className="mt-4 text-2xl font-semibold tracking-tight tabular-nums">
        {value}
        {unit && (
          <span className="ml-1 text-sm font-normal text-muted-foreground">
            {unit}
          </span>
        )}
      </p>
      <p className="mt-1 text-xs leading-4 text-muted-foreground">{sub}</p>
      {sparkline && <div className="mt-4 -mx-1">{sparkline}</div>}
    </div>
  );
}
