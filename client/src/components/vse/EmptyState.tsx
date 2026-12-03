import type { ReactNode } from "react";
import { Inbox } from "lucide-react";

import { cn } from "@/lib/utils";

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
        "flex flex-col items-center justify-center rounded-lg border border-dashed border-border bg-muted text-center",
        compact ? "px-4 py-6" : "px-6 py-10",
        className
      )}
    >
      <span className="flex h-9 w-9 items-center justify-center rounded-full border border-border bg-card text-muted-foreground">
        {icon ?? <Inbox className="h-4 w-4" />}
      </span>
      <p className="mt-3 text-sm font-semibold">{title}</p>
      {description && (
        <p className="mt-1 max-w-sm text-xs leading-5 text-muted-foreground">
          {description}
        </p>
      )}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

/** Squelette de chargement homogène (aucun saut de mise en page). */
export function LoadingState({ label = "Chargement…" }: { label?: string }) {
  return (
    <div className="flex items-center justify-center gap-2 py-8 text-xs text-muted-foreground">
      <span className="h-3.5 w-3.5 animate-spin rounded-full border-2 border-border border-t-brand-blue-ink" />
      {label}
    </div>
  );
}
