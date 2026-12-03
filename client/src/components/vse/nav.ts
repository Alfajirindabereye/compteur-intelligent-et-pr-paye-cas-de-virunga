import {
  Activity,
  AlertTriangle,
  BarChart3,
  Cpu,
  FileText,
  Gauge,
  History,
  LayoutDashboard,
  RefreshCw,
  Settings,
  Target,
  type LucideIcon,
} from "lucide-react";

/**
 * Navigation de l'application abonné — source unique de vérité.
 * Le même tableau alimente la sidebar (bureau), le tiroir (mobile/tablette)
 * et le fil d'ariane du header, afin que tous les écrans partagent le même
 * langage visuel (icônes Lucide, libellés identiques, une seule page active).
 */
export type NavId =
  | "dashboard"
  | "temps-reel"
  | "consommation"
  | "programme"
  | "historique"
  | "recharges"
  | "factures"
  | "alertes"
  | "appareils"
  | "parametres";

/**
 * Sous-rubrique d'une page : elle apparaît dans la barre latérale quand on
 * ouvre la rubrique parente, et fait défiler la page jusqu'à la section
 * correspondante (`target` = identifiant du bloc dans la page).
 * Aucun identifiant inventé : chaque `target` existe réellement dans Home.tsx.
 */
export type NavChild = {
  id: string;
  label: string;
  target: string;
  hint?: string;
};

export type NavItem = {
  id: NavId;
  label: string;
  hint: string;
  icon: LucideIcon;
  live?: boolean;
  /** Blocs du contenu principal affichés pour cette page. */
  blocks: string[];
  /** Sous-rubriques déroulantes (déduites des blocs réellement affichés). */
  children?: NavChild[];
};

export const NAV_ITEMS: NavItem[] = [
  {
    id: "dashboard",
    label: "Tableau de bord",
    hint: "Vue d'ensemble : consommation, solde et dernières alertes.",
    icon: LayoutDashboard,
    blocks: ["broadcasts", "kpis", "live", "alerts", "assistant"],
    children: [
      { id: "kpis", label: "Indicateurs clés", target: "blk-kpis" },
      { id: "assistant", label: "Assistant IA", target: "panel-assistant" },
    ],
  },
  {
    id: "temps-reel",
    label: "Temps réel",
    hint: "Mesures instantanées : puissance, tension, courant et relais.",
    icon: Activity,
    live: true,
    blocks: ["live", "meter"],
    children: [
      { id: "live", label: "Mesures instantanées", target: "panel-live" },
      { id: "meter", label: "État du compteur et relais", target: "panel-compteur" },
    ],
  },
  {
    id: "consommation",
    label: "Consommation",
    hint: "Répartition et courbe de consommation sur la période choisie.",
    icon: Gauge,
    blocks: ["consommation", "charts", "prevision"],
    children: [
      {
        id: "consommation",
        label: "Courbe de consommation",
        target: "panel-consommation",
      },
      { id: "charts", label: "Graphiques détaillés", target: "panel-charts" },
      { id: "prevision", label: "Prévision", target: "blk-prevision" },
    ],
  },
  {
    id: "programme",
    label: "Programme d'énergie",
    hint: "Objectif de kWh à ne pas dépasser : pour la journée ou sur une plage horaire.",
    icon: Target,
    blocks: ["programme", "budget"],
    children: [
      { id: "programme", label: "Objectif de kWh", target: "panel-plan" },
      { id: "budget", label: "Plafond de budget", target: "panel-budget" },
    ],
  },
  {
    id: "historique",
    label: "Historique",
    hint: "Relevés jour par jour et téléchargement du rapport.",
    icon: History,
    blocks: ["historique"],
    children: [
      { id: "historique", label: "Relevés jour par jour", target: "panel-rapport" },
    ],
  },
  {
    id: "recharges",
    label: "Recharges",
    hint: "Achat de crédit par mobile money ou carte, et token revendeur.",
    icon: RefreshCw,
    blocks: ["recharges"],
  },
  {
    id: "factures",
    label: "Factures",
    hint: "Recharges enregistrées, reçus PDF et justificatifs.",
    icon: FileText,
    blocks: ["transactions"],
  },
  {
    id: "alertes",
    label: "Alertes",
    hint: "Alertes de crédit et notifications du compteur.",
    icon: AlertTriangle,
    blocks: ["broadcasts", "alerts"],
    children: [
      { id: "alerts", label: "Alertes en cours", target: "panel-alertes" },
    ],
  },
  {
    id: "appareils",
    label: "Appareils",
    hint: "Appareils connectés : état, connexion et dernière activité.",
    icon: Cpu,
    blocks: ["devices"],
    children: [
      { id: "devices", label: "Appareils connectés", target: "blk-devices" },
    ],
  },
  {
    id: "parametres",
    label: "Paramètres",
    hint: "Canaux de notification, conseils et support.",
    icon: Settings,
    blocks: ["notifications", "footer"],
    children: [
      { id: "notifications", label: "Notifications", target: "panel-notifications" },
      { id: "footer", label: "Support et à propos", target: "blk-footer" },
    ],
  },
];

export const NAV_BY_ID: Record<NavId, NavItem> = NAV_ITEMS.reduce(
  (acc, item) => {
    acc[item.id] = item;
    return acc;
  },
  {} as Record<NavId, NavItem>
);

/** Panneau du contenu principal → page de navigation qui le contient. */
export const PANEL_TO_NAV: Record<string, NavId> = {
  "dashboard-main": "dashboard",
  "panel-live": "temps-reel",
  "panel-compteur": "temps-reel",
  "panel-appareils": "appareils",
  "panel-alertes": "alertes",
  "panel-consommation": "consommation",
  "panel-rapport": "historique",
  "panel-recharges": "recharges",
  "panel-transactions": "factures",
  "panel-budget": "programme",
  "panel-plan": "programme",
  "panel-notifications": "parametres",
};

export function blocksOf(navId: NavId): string[] {
  return NAV_BY_ID[navId].blocks;
}

export function childrenOf(navId: NavId): NavChild[] {
  return NAV_BY_ID[navId].children ?? [];
}
