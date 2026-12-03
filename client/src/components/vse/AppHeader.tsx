import { alertTitle } from "@/lib/alertLabels";
import { useState } from "react";
import {
  BellRing,
  ChevronDown,
  LogOut,
  Menu,
  Moon,
  Search,
  Settings,
  Sun,
  User,
  X,
} from "lucide-react";
import { t, intlLocale } from "@/i18n";

import { cn } from "@/lib/utils";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { StatusBadge } from "./StatusBadge";
import { LanguageSwitch } from "./LanguageSwitch";

export type HeaderAlert = {
  kind: string;
  severity?: string;
  message: string;
  created_at?: string | null;
};

export type HeaderSearchResult = {
  type: string;
  title: string;
  sub: string;
  target: string;
};

function initialsOf(name: string): string {
  const parts = name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2);
  if (parts.length === 0) return "AB";
  return parts.map(part => part[0]?.toUpperCase() ?? "").join("");
}

/**
 * Header sobre et discret : identité de l'application, page courante,
 * recherche (facultative), notifications, statut et profil.
 * Aucun doublon d'action, aucun émoji, un seul style de bouton.
 */
export function AppHeader({
  pageLabel,
  pageHint,
  online,
  lastSeen,
  alerts,
  search,
  onSearchChange,
  searchResults,
  onSelectResult,
  userName,
  meterId,
  theme,
  onToggleTheme,
  onLogout,
  onOpenMenu,
  onOpenAlerts,
  onOpenSettings,
}: {
  pageLabel: string;
  pageHint?: string;
  online: boolean;
  lastSeen?: string;
  alerts: HeaderAlert[];
  search: string;
  onSearchChange: (value: string) => void;
  searchResults: HeaderSearchResult[];
  onSelectResult: (target: string) => void;
  userName: string;
  meterId: string;
  theme: "light" | "dark";
  onToggleTheme: () => void;
  onLogout: () => void;
  onOpenMenu: () => void;
  onOpenAlerts: () => void;
  onOpenSettings: () => void;
}) {
  const [searchOpen, setSearchOpen] = useState(false);

  const iconButton =
    "flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border bg-card text-muted-foreground transition-colors duration-150 hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1";

  const searchField = (
    <div className="relative">
      <div className="flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-2 text-sm focus-within:border-brand-blue-ink/60 focus-within:ring-2 focus-within:ring-brand-blue-ink/15">
        <Search className="h-4 w-4 shrink-0 text-muted-foreground" />
        <input
          value={search}
          onChange={event => onSearchChange(event.target.value)}
          placeholder={t("Rechercher une recharge, une alerte…")}
          aria-label={t("Rechercher dans le tableau de bord")}
          className="min-h-6 w-full min-w-0 bg-transparent text-sm text-foreground outline-none placeholder:text-muted-foreground"
        />
        {search && (
          <button
            type="button"
            aria-label={t("Effacer la recherche")}
            onClick={() => onSearchChange("")}
            className="shrink-0 text-muted-foreground transition-colors duration-150 hover:text-foreground"
          >
            <X className="h-4 w-4" />
          </button>
        )}
      </div>
      {search.trim() !== "" && (
        <div className="absolute left-0 right-0 top-full z-50 mt-2 overflow-hidden rounded-lg border border-border bg-popover shadow-lg">
          {searchResults.length === 0 ? (
            <p className="px-4 py-3 text-xs text-muted-foreground">
              {t("Aucun résultat pour « {query} ».", { query: search.trim() })}
            </p>
          ) : (
            searchResults.map((result, index) => (
              <button
                key={`${result.type}-${index}`}
                type="button"
                onClick={() => {
                  onSelectResult(result.target);
                  setSearchOpen(false);
                }}
                className="flex w-full items-center justify-between gap-2 border-b border-border px-4 py-2.5 text-left transition-colors duration-150 last:border-b-0 hover:bg-muted focus-visible:outline-none focus-visible:bg-muted"
              >
                <span className="min-w-0">
                  <span className="block truncate text-sm font-medium">
                    {result.title}
                  </span>
                  <span className="block truncate text-[11px] text-muted-foreground">
                    {result.sub}
                  </span>
                </span>
                <span className="shrink-0 rounded border border-border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-[.1em] text-muted-foreground">
                  {result.type}
                </span>
              </button>
            ))
          )}
        </div>
      )}
    </div>
  );

  return (
    <header className="sticky top-0 z-30 border-b border-border bg-background/95 backdrop-blur">
      <div className="mx-auto flex max-w-[1500px] items-center gap-2 px-3 py-3 sm:gap-3 sm:px-5 lg:px-8">
        <button
          type="button"
          aria-label={t("Ouvrir le menu de navigation")}
          onClick={onOpenMenu}
          className={cn(iconButton, "lg:hidden")}
        >
          <Menu className="h-4 w-4" />
        </button>

        <img
          src="/img/vse-mark.svg"
          alt=""
          className="h-8 w-8 shrink-0 rounded-lg object-contain max-sm:hidden lg:hidden"
        />

        <div className="min-w-0 flex-1">
          <h1
            title={pageLabel}
            className="truncate text-sm font-semibold tracking-tight sm:text-base"
          >
            {pageLabel}
          </h1>
          <p className="hidden truncate text-xs text-muted-foreground sm:block">
            {pageHint ?? `Compteur ${meterId}`}
          </p>
        </div>

        <div className="hidden items-center gap-2 sm:flex">
          <StatusBadge tone={online ? "success" : "neutral"} pulse={online}>
            {online ? t("En ligne") : t("Hors ligne")}
          </StatusBadge>
          {!online && lastSeen && (
            <span className="hidden text-[11px] text-muted-foreground xl:inline">
              Vu {lastSeen}
            </span>
          )}
        </div>

        <div className="hidden w-56 xl:block 2xl:w-72">{searchField}</div>

        <button
          type="button"
          aria-label="Rechercher"
          onClick={() => setSearchOpen(open => !open)}
          className={cn(iconButton, "max-sm:hidden xl:hidden")}
        >
          <Search className="h-4 w-4" />
        </button>

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              aria-label={`Notifications (${alerts.length})`}
              className={cn(iconButton, "relative")}
            >
              <BellRing className="h-4 w-4" />
              {alerts.length > 0 && (
                <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full border border-card bg-amber-500 px-1 text-[9px] font-bold text-brand-navy">
                  {alerts.length}
                </span>
              )}
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-80 p-0">
            <div className="flex items-center justify-between border-b border-border px-4 py-2.5">
              <p className="text-sm font-semibold">{t("Notifications")}</p>
              <span className="text-[11px] text-muted-foreground">
                {alerts.length} alerte{alerts.length > 1 ? "s" : ""}
              </span>
            </div>
            <div className="max-h-72 overflow-y-auto">
              {alerts.length === 0 && (
                <p className="px-4 py-6 text-center text-xs text-muted-foreground">{t("Aucune alerte en cours.")}</p>
              )}
              {alerts.map((alert, index) => (
                <div
                  key={`${alert.kind}-${index}`}
                  className="flex items-start gap-2.5 border-b border-border px-4 py-3 last:border-b-0"
                >
                  <span
                    aria-hidden
                    className={cn(
                      "mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full",
                      (alert.severity ?? "").toUpperCase() === "CRITICAL" ||
                        (alert.severity ?? "").toUpperCase() === "CRITIQUE"
                        ? "bg-amber-500"
                        : "bg-amber-500"
                    )}
                  />
                  <div className="min-w-0">
                    <p className="text-xs font-semibold">
                      {alertTitle(alert.kind)}
                    </p>
                    <p className="mt-0.5 text-[11px] leading-4 text-muted-foreground">
                      {alert.message}
                    </p>
                    {alert.created_at && (
                      <p className="mt-1 text-[10px] text-muted-foreground">
                        {new Date(alert.created_at).toLocaleString(intlLocale())}
                      </p>
                    )}
                  </div>
                </div>
              ))}
            </div>
            <DropdownMenuItem
              onSelect={onOpenAlerts}
              className="justify-center border-t border-border text-xs font-medium"
            >{t("Voir toutes les alertes")}</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>

        <LanguageSwitch className="hidden sm:flex" />

        <button
          type="button"
          aria-label={t("Basculer le thème")}
          title={theme === "dark" ? t("Mode clair") : t("Mode sombre")}
          onClick={onToggleTheme}
          className={iconButton}
        >
          {theme === "dark" ? (
            <Sun className="h-4 w-4" />
          ) : (
            <Moon className="h-4 w-4" />
          )}
        </button>

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              className="flex h-9 items-center gap-2 rounded-lg border border-border bg-card pl-1 pr-2 transition-colors duration-150 hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
            >
              <span className="flex h-7 w-7 items-center justify-center rounded-md bg-brand-blue text-[11px] font-bold text-white">
                {initialsOf(userName)}
              </span>
              <span className="hidden max-w-28 truncate text-xs font-medium lg:block">
                {userName}
              </span>
              <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground max-sm:hidden" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-60">
            <DropdownMenuLabel className="font-normal">
              <span className="block text-sm font-semibold">{userName}</span>
              <span className="mt-0.5 block font-mono text-[11px] text-muted-foreground">
                {meterId}
              </span>
            </DropdownMenuLabel>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={onOpenSettings}>
              <User className="mr-2 h-4 w-4" />{t("Mon profil")}</DropdownMenuItem>
            <DropdownMenuItem onSelect={onOpenSettings}>
              <Settings className="mr-2 h-4 w-4" />{t("Paramètres")}</DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={onLogout} className="text-foreground">
              <LogOut className="mr-2 h-4 w-4 text-amber-500" />{t("Se déconnecter")}</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      {searchOpen && (
        <div className="border-t border-border px-4 py-2.5 sm:px-5 xl:hidden">
          {searchField}
        </div>
      )}
    </header>
  );
}
