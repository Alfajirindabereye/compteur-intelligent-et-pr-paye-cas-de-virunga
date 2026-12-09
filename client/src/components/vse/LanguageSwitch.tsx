import { Check, Languages } from "lucide-react";

import { cn } from "@/lib/utils";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { LOCALES, type Locale } from "@/i18n";
import { useI18n } from "@/i18n/I18nContext";

/**
 * Sélecteur de langue du header : trois langues (Français par défaut,
 * Kiswahili, English). Le changement est immédiat sur toute l'interface et
 * mémorisé dans le navigateur.
 */
export function LanguageSwitch({ className }: { className?: string }) {
  const { locale, setLocale, t } = useI18n();
  const current = LOCALES.find(item => item.code === locale) ?? LOCALES[0];

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          aria-label={`${t("Changer la langue")} (${current.label})`}
          title={t("Changer la langue")}
          className={cn(
            "flex h-9 shrink-0 max-sm:h-11 max-sm:min-w-11 justify-center items-center gap-2 rounded-xl border border-border bg-card px-2 text-muted-foreground transition-colors duration-150 hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-blue-ink/60 focus-visible:ring-offset-1",
            className
          )}
        >
          <Languages aria-hidden className="h-5 w-5" />
          <span className="text-xs font-semibold uppercase tracking-[.1em]">
            {current.short}
          </span>
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-52">
        <DropdownMenuLabel className="text-xs font-semibold uppercase tracking-[.12em] text-muted-foreground">
          {t("Langue")}
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        {LOCALES.map(item => {
          const active = item.code === locale;
          return (
            <DropdownMenuItem
              key={item.code}
              onSelect={() => setLocale(item.code as Locale)}
              className={cn(
                "justify-between",
                active && "font-semibold text-brand-blue-ink"
              )}
            >
              <span>{item.label}</span>
              {active ? (
                <Check aria-hidden className="h-4 w-4" />
              ) : (
                <span className="text-xs font-semibold uppercase tracking-[.1em] text-muted-foreground">
                  {item.short}
                </span>
              )}
            </DropdownMenuItem>
          );
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
