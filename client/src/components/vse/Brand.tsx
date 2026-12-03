import { useEffect, useState } from "react";
import { Moon, Sun } from "lucide-react";

import { t } from "@/i18n";

/** Identité du projet (Virunga Smart Energy) et bascule clair / sombre, partagées par toutes les pages. */
export function useTheme() {
  const [theme, setTheme] = useState<"light" | "dark">(() => {
    if (typeof window === "undefined") return "light";
    try {
      return (localStorage.getItem("virunga-theme") as "light" | "dark") || "light";
    } catch {
      return "light";
    }
  });
  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    try {
      localStorage.setItem("virunga-theme", theme);
    } catch {
      // stockage indisponible : le thème reste valable pour cette visite
    }
  }, [theme]);
  const toggle = () => setTheme(prev => (prev === "dark" ? "light" : "dark"));
  return { theme, toggle };
}

export function ThemeToggle() {
  const { theme, toggle } = useTheme();
  return (
    <button
      aria-label={t("Basculer le thème")}
      title={theme === "dark" ? t("Mode clair") : t("Mode sombre")}
      onClick={toggle}
      className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border border-border bg-card text-muted-foreground hover:bg-muted"
    >
      {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
    </button>
  );
}

export function Brand({ dark = false, subtitle }: { dark?: boolean; subtitle?: string }) {
  return (
    <div className="flex min-w-0 items-center gap-3">
      <img src="/img/vse-mark.svg" alt="" className="h-10 w-10 shrink-0 rounded-lg object-contain" />
      <div className="min-w-0">
        <p className={`truncate text-sm font-black tracking-[.16em] ${dark ? "text-slate-100" : "text-foreground"}`}>
          VIRUNGA SMART ENERGY
        </p>
        <p className="truncate text-[10px] tracking-[.14em] text-muted-foreground">
          {subtitle ?? t("COMPTEUR PRÉPAYÉ · NORD-KIVU")}
        </p>
      </div>
    </div>
  );
}
