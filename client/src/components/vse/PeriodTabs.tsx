import { cn } from "@/lib/utils";
import { t } from "@/i18n";

/**
 * Sélecteur de période du design system (onglets).
 * Chaque onglet a un état actif, un état survol, un état focus et une
 * transition courte ; la période « personnalisée » ouvre deux champs de date.
 */
export type PeriodKey = "24h" | "7j" | "30j" | "custom";

export const PERIODS: { key: PeriodKey; label: string; short: string }[] = [
  { key: "24h", label: "Dernières 24 h", short: "24 h" },
  { key: "7j", label: "7 derniers jours", short: "7 j" },
  { key: "30j", label: "30 derniers jours", short: "30 j" },
  { key: "custom", label: "Période personnalisée", short: "Personnalisée" },
];

export function PeriodTabs({
  value,
  onChange,
  from,
  to,
  onRangeChange,
  className,
}: {
  value: PeriodKey;
  onChange: (key: PeriodKey) => void;
  from?: string;
  to?: string;
  onRangeChange?: (from: string, to: string) => void;
  className?: string;
}) {
  return (
    <div className={cn("flex flex-col gap-2", className)}>
      <div
        role="tablist"
        aria-label={t("Période d'analyse")}
        className="inline-flex w-full flex-wrap gap-1 rounded-lg border border-border bg-muted/50 p-1 sm:w-auto"
      >
        {PERIODS.map(period => {
          const active = period.key === value;
          return (
            <button
              key={period.key}
              type="button"
              role="tab"
              aria-selected={active}
              title={period.label}
              onClick={() => onChange(period.key)}
              className={cn(
                "flex-1 rounded-md px-3 py-1.5 text-xs font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 sm:flex-none",
                active
                  ? "bg-card text-foreground shadow-sm"
                  : "text-muted-foreground hover:bg-card/60 hover:text-foreground"
              )}
            >
              <span className="hidden sm:inline">{period.label}</span>
              <span className="sm:hidden">{period.short}</span>
            </button>
          );
        })}
      </div>
      {value === "custom" && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-card p-2 text-xs">
          <label className="flex items-center gap-2">
            <span className="text-muted-foreground">Du</span>
            <input
              type="date"
              value={from ?? ""}
              max={to || undefined}
              onChange={event =>
                onRangeChange?.(event.target.value, to ?? "")
              }
              className="rounded-md border border-input bg-background px-2 py-1 font-mono text-xs text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            />
          </label>
          <label className="flex items-center gap-2">
            <span className="text-muted-foreground">Au</span>
            <input
              type="date"
              value={to ?? ""}
              min={from || undefined}
              onChange={event =>
                onRangeChange?.(from ?? "", event.target.value)
              }
              className="rounded-md border border-input bg-background px-2 py-1 font-mono text-xs text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            />
          </label>
        </div>
      )}
    </div>
  );
}
