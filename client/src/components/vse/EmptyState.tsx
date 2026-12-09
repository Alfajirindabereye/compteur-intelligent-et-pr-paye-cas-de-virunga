import type { ReactNode } from "react";
import { Inbox } from "lucide-react";

import { cn } from "@/lib/utils";
import { Skeleton } from "@/components/ui/skeleton";

/**
 * État vide homogène : icône discrète, titre, explication actionnable,
 * et éventuellement une action. Remplaçait auparavant une simple ligne de
 * texte grisé perdue dans une grande carte.
 */
export function EmptyState({
  icon,
  title,
  description,
  action,
  className,
  compact = false,
}: {
  icon?: ReactNode;
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  className?: string;
  compact?: boolean;
}) {
  return (
    <div
      className={cn(
        "flex flex-col items-center justify-center rounded-xl border border-dashed border-border bg-muted text-center",
        compact ? "px-4 py-6" : "px-6 py-10",
        className
      )}
    >
      <span className="flex h-12 w-12 items-center justify-center rounded-full border border-border bg-card text-muted-foreground">
        {icon ?? <Inbox aria-hidden className="h-6 w-6" />}
      </span>
      <p className="mt-4 text-sm font-semibold">{title}</p>
      {description && (
        <p className="mt-1 max-w-sm text-xs leading-5 text-muted-foreground">
          {description}
        </p>
      )}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

/**
 * Chargement : squelettes discrets à la place d'une roue qui tourne. Le texte
 * reste lu par les lecteurs d'écran (role="status") sans encombrer l'écran.
 */
export function LoadingState({ label = "Chargement…", rows = 3 }: { label?: string; rows?: number }) {
  return (
    <div role="status" aria-live="polite" className="space-y-2 py-4">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className="flex items-center gap-4">
          <Skeleton className="h-8 w-8 shrink-0 rounded-xl" />
          <div className="flex-1 space-y-2">
            <Skeleton className="h-3 w-2/5 rounded-full" />
            <Skeleton className="h-3 w-4/5 rounded-full" />
          </div>
        </div>
      ))}
    </div>
  );
}

/** Squelette d'un graphique (barres de hauteurs variées), même hauteur que la courbe. */
export function ChartSkeleton({ label = "Chargement…" }: { label?: string }) {
  const heights = [40, 65, 50, 80, 55, 70, 35, 60, 75, 45, 85, 50];
  return (
    <div role="status" aria-live="polite" className="flex h-56 items-end gap-2 py-4">
      <span className="sr-only">{label}</span>
      {heights.map((height, index) => (
        <Skeleton key={index} className="flex-1 rounded-t-md rounded-b-none" style={{ height: `${height}%` }} />
      ))}
    </div>
  );
}

/** Squelette du tableau de bord complet, affiché pendant le premier chargement. */
export function DashboardSkeleton({ label = "Chargement…" }: { label?: string }) {
  return (
    <div role="status" aria-live="polite" className="min-h-screen bg-background lg:pl-64">
      <span className="sr-only">{label}</span>
      <div className="h-16 border-b border-border bg-card" />
      <div className="mx-auto max-w-[1500px] space-y-4 px-4 py-6 sm:px-6 lg:px-8">
        <div className="rounded-xl border border-border bg-card p-6">
          <Skeleton className="h-4 w-32 rounded-full" />
          <Skeleton className="mt-4 h-8 w-48" />
          <Skeleton className="mt-4 h-2 w-full max-w-md rounded-full" />
        </div>
        <div className="grid grid-cols-2 gap-4 lg:grid-cols-3 xl:grid-cols-5">
          {Array.from({ length: 5 }, (_, index) => (
            <div key={index} className="rounded-xl border border-border bg-card p-4">
              <Skeleton className="h-3 w-24 rounded-full" />
              <Skeleton className="mt-4 h-6 w-20" />
            </div>
          ))}
        </div>
        <div className="rounded-xl border border-border bg-card p-6">
          <ChartSkeleton label={label} />
        </div>
      </div>
    </div>
  );
}
