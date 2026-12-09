import { useEffect, useState, type ReactNode } from "react";
import { ChevronDown, ChevronRight, X } from "lucide-react";
import { t } from "@/i18n";

import { cn } from "@/lib/utils";
import { NAV_ITEMS, type NavChild, type NavId, type NavItem } from "./nav";

/**
 * Contenu de navigation commun à la barre latérale (bureau) et au tiroir
 * (mobile / tablette) : une seule source, donc un seul langage visuel.
 * Chaque entrée possède un état actif, survol, focus et une transition courte.
 *
 * Interaction : appuyer sur une rubrique affiche ses sous-rubriques dans la
 * barre latérale (hauteur animée + entrées en cascade). Appuyer sur une
 * sous-rubrique ouvre la page correspondante et fait défiler jusqu'à la
 * section visée. Réappuyer sur la rubrique referme le sous-menu.
 */
export function SidebarNav({
  active,
  onSelect,
  items = NAV_ITEMS,
}: {
  active: NavId;
  onSelect: (id: NavId, target?: string) => void;
  items?: NavItem[];
}) {
  // Rubrique dépliée : une seule à la fois, celle qui est affichée par défaut.
  const [openGroup, setOpenGroup] = useState<NavId | null>(active);

  useEffect(() => {
    setOpenGroup(active);
  }, [active]);

  const toggleGroup = (item: NavItem) => {
    // Autre rubrique : on affiche sa page, l'effet déplie son sous-menu.
    if (item.id !== active) {
      onSelect(item.id);
      return;
    }
    setOpenGroup(current => (current === item.id ? null : item.id));
  };

  const pickChild = (item: NavItem, child: NavChild) => {
    onSelect(item.id, child.target);
  };

  return (
    <nav
      aria-label={t("Navigation principale")}
      className="flex-1 space-y-1 overflow-y-auto px-4 pb-2"
    >
      {items.map(item => {
        const Icon = item.icon;
        const isActive = item.id === active;
        const children = item.children ?? [];
        const hasChildren = children.length > 1;
        const isOpen = hasChildren && openGroup === item.id;
        const subnavId = `subnav-${item.id}`;
        return (
          <div key={item.id}>
            <button
              type="button"
              aria-current={isActive ? "page" : undefined}
              aria-expanded={hasChildren ? isOpen : undefined}
              aria-controls={hasChildren ? subnavId : undefined}
              title={t(item.hint)}
              onClick={() => (hasChildren ? toggleGroup(item) : onSelect(item.id))}
              className={cn(
                "group relative flex w-full items-center gap-2 rounded-xl px-4 py-2 text-sm transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-blue-ink/70",
                isActive
                  ? "bg-white/10 font-semibold text-white"
                  : "font-normal text-slate-300 hover:bg-white/5 hover:text-white"
              )}
            >
              <span
                aria-hidden
                className={cn(
                  "absolute left-0 top-1/2 h-5 w-0.5 -translate-y-1/2 rounded-full transition-colors duration-150",
                  isActive
                    ? "bg-brand-blue"
                    : "bg-transparent group-hover:bg-white/25"
                )}
              />
              <Icon aria-hidden
                className={cn(
                  "h-4 w-4 shrink-0 transition-colors duration-150",
                  isActive
                    ? "text-brand-blue-ink"
                    : "text-slate-400 group-hover:text-slate-200"
                )}
              />
              <span className="min-w-0 flex-1 truncate text-left">
                {t(item.label)}
              </span>
              {item.live && (
                <span className="shrink-0 text-xs font-semibold uppercase tracking-[.12em] text-brand-blue-ink">
                  Live
                </span>
              )}
              {hasChildren && (
                <ChevronDown
                  aria-hidden
                  className={cn(
                    "h-3.5 w-3.5 shrink-0 transition-transform duration-200",
                    isOpen
                      ? "rotate-180 text-brand-blue-ink"
                      : "text-slate-500 group-hover:text-slate-300"
                  )}
                />
              )}
            </button>

            {hasChildren && (
              <div
                id={subnavId}
                data-open={isOpen}
                aria-hidden={!isOpen}
                inert={!isOpen}
                className="vse-subnav"
              >
                <div>
                  <ul
                    aria-label={`${t("Sous-rubriques de")} ${t(item.label)}`}
                    className="mb-1 ml-[26px] mt-1 space-y-1 border-l border-white/10 pl-4"
                  >
                    {children.map((child, index) => (
                      <li key={`${item.id}-${child.id}`}>
                        <button
                          type="button"
                          title={t(child.hint ?? child.label)}
                          onClick={() => pickChild(item, child)}
                          style={{
                            transitionDelay: isOpen ? `${index * 40}ms` : "0ms",
                          }}
                          className={cn(
                            "vse-subnav-item group/sub flex w-full items-center gap-2 rounded-xl px-2 py-2 text-left text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-blue-ink/60",
                            isActive
                              ? "text-slate-300 hover:bg-white/10 hover:text-white"
                              : "text-slate-400 hover:bg-white/10 hover:text-white"
                          )}
                        >
                          <span
                            aria-hidden
                            className="h-1 w-1 shrink-0 rounded-full bg-slate-500 transition-colors duration-150 group-hover/sub:bg-brand-blue"
                          />
                          <span className="min-w-0 flex-1 truncate">
                            {t(child.label)}
                          </span>
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            )}
          </div>
        );
      })}
    </nav>
  );
}

function SidebarBrand({ onClose }: { onClose?: () => void }) {
  return (
    <div className="flex items-center gap-2 px-6 py-6">
      <img
        src="/img/vse-mark.svg"
        alt=""
        className="h-10 w-10 shrink-0 rounded-xl object-contain"
      />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold leading-4 tracking-[.22em] text-white">VIRUNGA</p>
        <p className="mt-1 text-xs font-semibold leading-3 tracking-[.24em] text-sky-300">SMART ENERGY</p>
      </div>
      {onClose && (
        <button
          type="button"
          aria-label={t("Fermer le menu")}
          title={t("Fermer le menu")}
          onClick={onClose}
          className="flex h-11 w-11 items-center justify-center rounded-xl text-slate-400 transition-colors duration-150 hover:bg-white/10 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-blue-ink/70"
        >
          <X aria-hidden className="h-5 w-5" />
        </button>
      )}
    </div>
  );
}

/** Barre latérale fixe, visible à partir du palier « lg ». */
export function AppSidebar({
  active,
  onSelect,
  footer,
}: {
  active: NavId;
  onSelect: (id: NavId, target?: string) => void;
  footer?: ReactNode;
}) {
  return (
    <aside className="fixed inset-y-0 left-0 z-40 hidden w-64 flex-col bg-slate-900 lg:flex dark:bg-slate-800">
      <SidebarBrand />
      <SidebarNav active={active} onSelect={onSelect} />
      <div className="mx-4 mb-4 rounded-xl border border-white/10 bg-white/5 p-4 transition-colors duration-150 hover:border-white/20 hover:bg-white/10">
        {footer ?? (
          <p className="text-xs leading-4 text-slate-400">{t("Compteur prépayé intelligent · Nord-Kivu.")}</p>
        )}
      </div>
    </aside>
  );
}

/**
 * Tiroir de navigation mobile / tablette. S'ouvre au clic sur le menu
 * hamburger, se ferme au choix d'une rubrique, sur la croix, sur la touche
 * Échap ou au clic sur le fond. Transition courte et sobre.
 */
export function MobileDrawer({
  open,
  onClose,
  active,
  onSelect,
  footer,
}: {
  open: boolean;
  onClose: () => void;
  active: NavId;
  onSelect: (id: NavId, target?: string) => void;
  footer?: ReactNode;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    window.addEventListener("keydown", onKey);
    return () => {
      document.body.style.overflow = previous;
      window.removeEventListener("keydown", onKey);
    };
  }, [open, onClose]);

  return (
    <div
      className={cn("fixed inset-0 z-50 lg:hidden", !open && "pointer-events-none")}
      aria-hidden={!open}
    >
      <div
        onClick={onClose}
        className={cn(
          "absolute inset-0 bg-slate-900/50 transition-opacity duration-200",
          open ? "opacity-100" : "opacity-0"
        )}
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label={t("Menu de navigation")}
        className={cn(
          "absolute inset-y-0 left-0 flex w-72 max-w-[85%] flex-col bg-slate-900 shadow-sm dark:bg-slate-800 transition-transform duration-200 ease-out",
          open ? "translate-x-0" : "-translate-x-full"
        )}
      >
        {open && (
          <>
            <SidebarBrand onClose={onClose} />
            <SidebarNav
              active={active}
              onSelect={(id, target) => {
                // On n'ajoute la cible que lorsqu'une sous-rubrique en demande une.
                if (target) onSelect(id, target);
                else onSelect(id);
                onClose();
              }}
            />
            <div className="mx-4 mb-4 rounded-xl border border-white/10 bg-white/5 p-4">
              {footer ?? (
                <p className="text-xs leading-4 text-slate-400">{t("Compteur prépayé intelligent · Nord-Kivu.")}</p>
              )}
            </div>
          </>
        )}
      </aside>
    </div>
  );
}

/** Barre latérale + tiroir : un seul point d'entrée pour l'écran abonné. */
export function AppShellNav({
  active,
  onSelect,
  drawerOpen,
  onCloseDrawer,
  footer,
}: {
  active: NavId;
  onSelect: (id: NavId, target?: string) => void;
  drawerOpen: boolean;
  onCloseDrawer: () => void;
  footer?: ReactNode;
}) {
  return (
    <>
      <AppSidebar active={active} onSelect={onSelect} footer={footer} />
      <MobileDrawer
        open={drawerOpen}
        onClose={onCloseDrawer}
        active={active}
        onSelect={onSelect}
        footer={footer}
      />
    </>
  );
}

/** Petit chevron réutilisé dans les en-têtes de section. */
export function NavChevron() {
  return <ChevronRight aria-hidden className="h-4 w-4" />;
}
