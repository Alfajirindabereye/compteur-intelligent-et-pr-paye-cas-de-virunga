import { alertTitle } from "@/lib/alertLabels";
import { useState } from "react";
import {
  Bell,
  AlertTriangle,
  Info,
  XCircle,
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
import { formatDateTime } from "@/lib/format";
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
    // 44 × 44 px sur téléphone (zone tactile), 36 px au-delà ; icônes de 20 px.
    "flex h-9 w-9 max-sm:h-11 max-sm:w-11 shrink-0 items-center justify-center rounded-xl border border-border bg-card text-muted-foreground transition-colors duration-150 hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1";

  const searchField = (
    <div className="relative">
      <div className="flex items-center gap-2 rounded-xl border border-border bg-card px-4 py-2 text-sm focus-within:border-brand-blue-ink/60 focus-within:ring-2 focus-within:ring-brand-blue-ink/15">
        <Search aria-hidden className="h-4 w-4 shrink-0" />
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
            title={t("Effacer la recherche")}
            onClick={() => onSearchChange("")}
            className="-m-2 flex h-11 w-11 shrink-0 items-center justify-center text-muted-foreground transition-colors duration-150 hover:text-foreground lg:h-8 lg:w-8"
          >
            <X aria-hidden className="h-4 w-4" />
          </button>
        )}
      </div>
      {search.trim() !== "" && (
        <div className="absolute left-0 right-0 top-full z-50 mt-2 overflow-hidden rounded-xl border border-border bg-popover shadow-sm">
          {searchResults.length === 0 ? (
            <p className="px-4 py-4 text-xs text-muted-foreground">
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
                className="flex w-full items-center justify-between gap-2 border-b border-border px-4 py-2 text-left transition-colors duration-150 last:border-b-0 hover:bg-muted focus-visible:outline-none focus-visible:bg-muted"
              >
                <span className="min-w-0">
                  <span className="block truncate text-sm font-normal">
                    {result.title}
                  </span>
                  <span className="block truncate text-xs text-muted-foreground">
                    {result.sub}
                  </span>
                </span>
                <span className="shrink-0 rounded border border-border px-2 py-1 text-xs font-semibold uppercase tracking-[.1em] text-muted-foreground">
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
      <div className="mx-auto flex max-w-[1500px] items-center gap-2 px-4 py-4 sm:gap-2 sm:px-6 lg:px-8">
        <button
          type="button"
          aria-label={t("Ouvrir le menu de navigation")}
          title={t("Ouvrir le menu de navigation")}
          onClick={onOpenMenu}
          className={cn(iconButton, "lg:hidden")}
        >
          <Menu aria-hidden className="h-5 w-5" />
        </button>

        <img
          src="/img/vse-mark.svg"
          alt=""
          className="h-8 w-8 shrink-0 rounded-xl object-contain max-sm:hidden lg:hidden"
        />

        <div className="min-w-0 flex-1">
          <h1
            title={pageLabel}
            className="truncate text-sm font-semibold tracking-tight"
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
            <span className="hidden text-xs text-muted-foreground xl:inline">
              Vu {lastSeen}
            </span>
          )}
        </div>

        <div className="hidden w-56 xl:block 2xl:w-72">{searchField}</div>

        <button
          type="button"
          aria-label={t("Rechercher")}
          title={t("Rechercher")}
          aria-expanded={searchOpen}
          onClick={() => setSearchOpen(open => !open)}
          className={cn(iconButton, "max-sm:hidden xl:hidden")}
        >
          <Search aria-hidden className="h-5 w-5" />
        </button>

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              aria-label={t("Alertes ({n})", { n: alerts.length })}
              title={t("Alertes ({n})", { n: alerts.length })}
              className={cn(iconButton, "relative")}
            >
              <Bell aria-hidden className="h-5 w-5" />
              {alerts.length > 0 && (
                <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full border border-card bg-amber-500 px-1 text-xs font-semibold text-brand-navy">
                  {alerts.length}
                </span>
              )}
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-80 p-0">
            <div className="flex items-center justify-between border-b border-border px-4 py-2">
              <p className="text-sm font-semibold">{t("Notifications")}</p>
              <span className="text-xs text-muted-foreground">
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
                  className="vse-alert-in flex items-start gap-2 border-b border-border px-4 py-4 last:border-b-0"
                >
                  {/* Icône + couleur selon la gravité (jamais la couleur seule). */}
                  {["CRITICAL", "CRITIQUE"].includes((alert.severity ?? "").toUpperCase()) ? (
                    <XCircle aria-hidden className="h-4 w-4 text-danger-ink" />
                  ) : (alert.severity ?? "").toUpperCase() === "INFO" ? (
                    <Info aria-hidden className="h-4 w-4 text-muted-foreground" />
                  ) : (
                    <AlertTriangle aria-hidden className="h-4 w-4 text-warning-ink" />
                  )}
                  <div className="min-w-0">
                    <p className="text-xs font-semibold">
                      {alertTitle(alert.kind)}
                    </p>
                    <p className="mt-1 text-xs leading-4 text-muted-foreground">
                      {alert.message}
                    </p>
                    {alert.created_at && (
                      <p className="mt-1 text-xs text-muted-foreground">
                        {formatDateTime(alert.created_at)}
                      </p>
                    )}
                  </div>
                </div>
              ))}
            </div>
            <DropdownMenuItem
              onSelect={onOpenAlerts}
              className="justify-center border-t border-border text-xs font-normal"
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
            <Sun aria-hidden className="h-5 w-5" />
          ) : (
            <Moon aria-hidden className="h-5 w-5" />
          )}
        </button>

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              aria-label={t("Mon compte : {name}", { name: userName })}
              title={t("Mon compte")}
              className="flex h-9 items-center gap-2 rounded-xl border border-border bg-card pl-1 pr-2 max-sm:h-11 transition-colors duration-150 hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1"
            >
              <span className="flex h-7 w-7 items-center justify-center rounded-xl bg-brand-blue text-xs font-semibold text-white">
                {initialsOf(userName)}
              </span>
              <span className="hidden max-w-28 truncate text-xs font-normal lg:block">
                {userName}
              </span>
              <ChevronDown aria-hidden className="h-4 w-4 shrink-0 max-sm:hidden" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-60">
            <DropdownMenuLabel className="font-normal">
              <span className="block text-sm font-semibold">{userName}</span>
              <span className="mt-1 block font-mono text-xs text-muted-foreground">
                {meterId}
              </span>
            </DropdownMenuLabel>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={onOpenSettings}>
              <User aria-hidden className="mr-2 h-4 w-4" />{t("Mon profil")}</DropdownMenuItem>
            <DropdownMenuItem onSelect={onOpenSettings}>
              <Settings aria-hidden className="mr-2 h-4 w-4" />{t("Paramètres")}</DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem onSelect={onLogout} className="text-foreground">
              <LogOut aria-hidden className="mr-2 h-4 w-4" />{t("Se déconnecter")}</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      {searchOpen && (
        <div className="border-t border-border px-4 py-2 sm:px-6 xl:hidden">
          {searchField}
        </div>
      )}
    </header>
  );
}
