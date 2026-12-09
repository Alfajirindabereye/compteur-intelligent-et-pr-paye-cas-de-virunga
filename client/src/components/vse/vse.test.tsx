import "@testing-library/jest-dom/vitest";
import React from "react";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DevicesPanel } from "./DevicesPanel";
import { MobileDrawer, SidebarNav } from "./AppSidebar";
import { EmptyState } from "./EmptyState";
import { PeriodTabs } from "./PeriodTabs";
import { KpiCard, SectionCard } from "./SectionCard";
import { DeviceStateBadge, StatusBadge } from "./StatusBadge";
import { NAV_ITEMS, PANEL_TO_NAV } from "./nav";
import type { DevicesSnapshot } from "@/lib/djangoEnergy";

afterEach(cleanup);

describe("design system — cartes et badges", () => {
  it("affiche le sur-titre, le titre et la description d'une SectionCard", () => {
    render(
      <SectionCard eyebrow="Historique" title="7 derniers jours" hint="Relevés">
        <p>contenu</p>
      </SectionCard>
    );
    expect(screen.getByText("Historique")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "7 derniers jours" })
    ).toBeInTheDocument();
    expect(screen.getByText("Relevés")).toBeInTheDocument();
  });

  it("rend une KpiCard avec valeur, unité et contexte", () => {
    render(<KpiCard label="Tension" value="221,33" unit="V" sub="Stable" />);
    expect(screen.getByText("221,33")).toBeInTheDocument();
    expect(screen.getByText("V")).toBeInTheDocument();
    expect(screen.getByText("Stable")).toBeInTheDocument();
  });

  it("normalise les libellés d'état des appareils", () => {
    const { container } = render(
      <>
        <DeviceStateBadge state="CONNECTE" />
        <DeviceStateBadge state="HORS_LIGNE" />
        <DeviceStateBadge state="EN_ATTENTE" />
      </>
    );
    expect(screen.getByText("CONNECTÉ")).toBeInTheDocument();
    expect(screen.getByText("HORS LIGNE")).toBeInTheDocument();
    expect(screen.getByText("EN ATTENTE")).toBeInTheDocument();
    // Badges sobres : libellé encadré d'une bordure fine, jamais de pavé plein.
    const badges = container.querySelectorAll("span.rounded-xl");
    expect(badges).toHaveLength(3);
    badges.forEach(badge => expect(badge.className).toContain("border"));
  });

  it("expose un état vide actionnable", () => {
    render(
      <EmptyState title="Aucune donnée" description="Rien à afficher" compact />
    );
    expect(screen.getByText("Aucune donnée")).toBeInTheDocument();
    expect(screen.getByText("Rien à afficher")).toBeInTheDocument();
  });

  it("affiche un badge de statut avec le ton demandé", () => {
    const { container } = render(<StatusBadge tone="warning">Démo</StatusBadge>);
    expect(container.firstChild).toHaveClass("border-amber-500/40");
  });
});

describe("navigation", () => {
  it("déclare les rubriques demandées, dans l'ordre", () => {
    expect(NAV_ITEMS.map(item => item.label)).toEqual([
      "Tableau de bord",
      "Temps réel",
      "Consommation",
      "Programme d'énergie",
      "Historique",
      "Recharges",
      "Factures",
      "Alertes",
      "Appareils",
      "Paramètres",
    ]);
  });

  it("fournit une icône pour chaque rubrique et une page pour chaque panneau", () => {
    for (const item of NAV_ITEMS) {
      expect(typeof item.icon).not.toBe("undefined");
      expect(item.blocks.length).toBeGreaterThan(0);
    }
    expect(PANEL_TO_NAV["panel-transactions"]).toBe("factures");
    expect(PANEL_TO_NAV["panel-appareils"]).toBe("appareils");
    expect(PANEL_TO_NAV["panel-plan"]).toBe("programme");
  });

  it("sélectionne une rubrique au clic et marque la page active", async () => {
    const onSelect = vi.fn();
    render(<SidebarNav active="dashboard" onSelect={onSelect} />);
    // Nom exact : « Alertes » et non la sous-rubrique « Alertes récentes ».
    await userEvent.click(screen.getByRole("button", { name: "Alertes" }));
    expect(onSelect).toHaveBeenCalledWith("alertes");
    expect(
      screen.getByRole("button", { name: /Tableau de bord/ })
    ).toHaveAttribute("aria-current", "page");
  });
});

describe("menu hamburger (mobile / tablette)", () => {
  it("reste masqué au public et inactif quand le tiroir est fermé", () => {
    const { container } = render(
      <MobileDrawer
        open={false}
        onClose={() => {}}
        active="dashboard"
        onSelect={() => {}}
      />
    );
    const wrapper = container.firstElementChild as HTMLElement;
    expect(wrapper).toHaveAttribute("aria-hidden", "true");
    expect(wrapper).toHaveClass("pointer-events-none");
    expect(wrapper.querySelector("aside")).toHaveClass("-translate-x-full");
  });

  it("ouvre le menu, affiche les rubriques et se ferme après sélection", async () => {
    const onSelect = vi.fn();
    const onClose = vi.fn();
    render(
      <MobileDrawer
        open
        onClose={onClose}
        active="dashboard"
        onSelect={onSelect}
      />
    );
    const drawer = screen.getByRole("dialog");
    expect(drawer).toHaveClass("translate-x-0");
    await userEvent.click(
      within(drawer).getByRole("button", { name: "Appareils" })
    );
    expect(onSelect).toHaveBeenCalledWith("appareils");
    // La sélection referme le menu pour laisser place à la page choisie.
    expect(onClose).toHaveBeenCalled();
  });

  it("se ferme avec la touche Échap", async () => {
    const onClose = vi.fn();
    render(
      <MobileDrawer
        open
        onClose={onClose}
        active="dashboard"
        onSelect={() => {}}
      />
    );
    await userEvent.keyboard("{Escape}");
    expect(onClose).toHaveBeenCalled();
  });
});

describe("sous-menus de la barre latérale", () => {
  const subnav = (id: string) =>
    document.getElementById(`subnav-${id}`) as HTMLElement;

  it("déplie la rubrique affichée et garde les autres repliées", () => {
    render(<SidebarNav active="dashboard" onSelect={() => {}} />);
    expect(subnav("dashboard")).toHaveAttribute("data-open", "true");
    expect(subnav("dashboard")).toHaveAttribute("aria-hidden", "false");
    expect(subnav("consommation")).toHaveAttribute("data-open", "false");
    expect(subnav("consommation")).toHaveAttribute("aria-hidden", "true");
  });

  it("replie la rubrique affichée quand on réappuie dessus", async () => {
    const onSelect = vi.fn();
    render(<SidebarNav active="dashboard" onSelect={onSelect} />);
    await userEvent.click(
      screen.getByRole("button", { name: "Tableau de bord" })
    );
    expect(subnav("dashboard")).toHaveAttribute("data-open", "false");
    // La page affichée n'est pas resélectionnée : seule l'ouverture change.
    expect(onSelect).not.toHaveBeenCalled();
  });

  it("affiche la page et son sous-menu quand on appuie sur une autre rubrique", async () => {
    const onSelect = vi.fn();
    render(<SidebarNav active="dashboard" onSelect={onSelect} />);
    await userEvent.click(screen.getByRole("button", { name: "Consommation" }));
    expect(onSelect).toHaveBeenCalledWith("consommation");
  });

  it("une sous-rubrique ouvre sa page et vise la section exacte", async () => {
    const onSelect = vi.fn();
    render(<SidebarNav active="consommation" onSelect={onSelect} />);
    await userEvent.click(
      screen.getByRole("button", { name: "Graphiques détaillés" })
    );
    expect(onSelect).toHaveBeenCalledWith("consommation", "panel-charts");
  });

  it("ne rend pas les sous-rubriques repliées accessibles au clavier", () => {
    render(<SidebarNav active="dashboard" onSelect={() => {}} />);
    expect(subnav("consommation")).toHaveAttribute("inert");
    expect(subnav("dashboard")).not.toHaveAttribute("inert");
  });

  it("déclare des sous-rubriques cohérentes (identifiants uniques, cibles réelles)", () => {
    for (const item of NAV_ITEMS) {
      const children = item.children ?? [];
      const ids = children.map(child => child.id);
      expect(new Set(ids).size).toBe(ids.length);
      for (const child of children) {
        expect(child.target).toMatch(/^(panel-|blk-)/);
      }
      // Chaque sous-rubrique correspond à un bloc réellement affiché.
      expect(item.blocks.length).toBeGreaterThanOrEqual(children.length);
    }
  });
});

describe("sélecteur de période", () => {
  it("propose 24 h, 7 jours, 30 jours et une période personnalisée", () => {
    render(<PeriodTabs value="24h" onChange={() => {}} />);
    expect(screen.getAllByRole("tab")).toHaveLength(4);
    expect(screen.getByRole("tab", { name: /24 h/ })).toHaveAttribute(
      "aria-selected",
      "true"
    );
  });

  it("remonte la période choisie", async () => {
    const onChange = vi.fn();
    render(<PeriodTabs value="24h" onChange={onChange} />);
    await userEvent.click(screen.getByRole("tab", { name: /30 j/ }));
    expect(onChange).toHaveBeenCalledWith("30j");
  });

  it("affiche les deux champs de date en période personnalisée", () => {
    render(
      <PeriodTabs
        value="custom"
        onChange={() => {}}
        from="2026-10-01"
        to="2026-10-08"
        onRangeChange={() => {}}
      />
    );
    const dates = screen.getAllByDisplayValue(/2026-10/) as HTMLInputElement[];
    expect(dates).toHaveLength(2);
    expect(dates[0]).toHaveAttribute("type", "date");
  });
});

describe("page Appareils connectés", () => {
  const snapshot: DevicesSnapshot = {
    meter_id: "VSF-DEMO-ALF-001",
    count: 3,
    online: 1,
    devices: [
      {
        id: "VSF-DEMO-ALF-001",
        name: "Compteur prépayé",
        kind: "Compteur d'énergie",
        detail: "v2.4.1",
        state: "CONNECTE",
        connection: "GSM 80 % · excellent",
        last_activity: "2026-10-08T14:05:00Z",
        last_activity_label: "il y a 5 s",
        origin: "Meter.device_status",
      },
      {
        id: "VSF-DEMO-ALF-001-GSM",
        name: "Module de communication",
        kind: "GSM / GPRS",
        detail: "GSM 0 %",
        state: "HORS_LIGNE",
        connection: "Signal non relevé",
        last_activity: null,
        last_activity_label: "jamais",
        origin: "fraîcheur de la télémétrie",
      },
      {
        id: "VSF-DEMO-ALF-001-RELAY",
        name: "Relais / contacteur",
        kind: "Coupure d'alimentation",
        detail: "Fermé",
        state: "EN_ATTENTE",
        connection: "Commande en attente",
        last_activity: "2026-10-01T09:00:00Z",
        last_activity_label: "il y a 7 j",
        origin: "Meter.relay_status",
      },
    ],
  };

  it("affiche les quatre colonnes demandées et une ligne par appareil", () => {
    const { container } = render(
      <DevicesPanel snapshot={snapshot} isLoading={false} error={null} />
    );
    for (const header of ["Appareil", "État", "Connexion", "Dernière activité"]) {
      expect(screen.getAllByText(header).length).toBeGreaterThan(0);
    }
    const rows = container.querySelectorAll("tbody tr");
    expect(rows).toHaveLength(3);
    expect(within(rows[0] as HTMLElement).getByText("CONNECTÉ")).toBeInTheDocument();
    expect(within(rows[1] as HTMLElement).getByText("HORS LIGNE")).toBeInTheDocument();
    expect(
      within(rows[2] as HTMLElement).getByText("EN ATTENTE")
    ).toBeInTheDocument();
    expect(screen.getAllByText("jamais").length).toBeGreaterThan(0);
    expect(screen.getAllByText(/il y a 5 s/).length).toBeGreaterThan(0);
  });

  it("indique la source des données et le nombre en ligne", () => {
    render(<DevicesPanel snapshot={snapshot} isLoading={false} error={null} />);
    expect(screen.getByText(/Sources/)).toBeInTheDocument();
    expect(screen.getByText("1")).toBeInTheDocument();
  });

  it("affiche un état vide quand aucun appareil n'est rattaché", () => {
    render(
      <DevicesPanel
        snapshot={{ meter_id: "X", count: 0, online: 0, devices: [] }}
        isLoading={false}
        error={null}
      />
    );
    expect(screen.getByText("Aucun appareil rattaché")).toBeInTheDocument();
  });
});
