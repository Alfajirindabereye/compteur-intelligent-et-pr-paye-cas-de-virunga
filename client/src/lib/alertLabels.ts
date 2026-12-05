import { t } from "@/i18n";

/**
 * Titre lisible d'une alerte à partir de son code technique (`kind`)
 * envoyé par Django : « CREDIT_SEUIL_10 » → « Crédit sous 10 % ».
 * Un code inconnu reste affiché proprement (sans tirets bas).
 */
const FIXED: Record<string, string> = {
  SOLDE_BAS: "Solde bas",
  SOLDE_EPUISE: "Solde épuisé",
  SURTENSION: "Surtension",
  SOUS_TENSION: "Sous-tension",
  SURCONSOMMATION: "Surconsommation",
  BUDGET_APPROCHE: "Budget bientôt atteint",
  DEPASSEMENT_BUDGET: "Budget dépassé",
  PERTE_COMMUNICATION: "Compteur injoignable",
  TOKEN_REUTILISE: "Réutilisation de token refusée",
  COMMUNICATION_RETABLIE: "Communication rétablie",
  COMMANDE_NON_EXECUTEE: "Commande non exécutée",
  COMMANDE_EXPIREE: "Commande expirée",
  BOITIER_OUVERT: "Boîtier du compteur ouvert",
  TOKEN_INCONNU: "Code de recharge inconnu accepté",
};

export function alertTitle(kind: string | null | undefined): string {
  const code = (kind ?? "").toUpperCase();
  if (FIXED[code]) return t(FIXED[code]);
  const seuil = /^CREDIT_SEUIL_(\d+)$/.exec(code);
  if (seuil) return `${t("Crédit sous")} ${seuil[1]} %`;
  if (code.startsWith("PLAN_QUOTA_DEPASSE")) return t("Objectif de kWh dépassé");
  if (code.startsWith("PLAN_QUOTA_APPROCHE")) return t("Objectif de kWh bientôt atteint");
  const text = code.replace(/_/g, " ").toLowerCase();
  return text.charAt(0).toUpperCase() + text.slice(1);
}
