/**
 * Commandes de relais : statuts, libellés et clé d'idempotence.
 * Le cycle de vie fait foi côté Django (backend/energy/relay_commands.py).
 */
import type { RelayCommandStatus } from "@/lib/djangoEnergy";

/** Statuts « en cours » : pas de nouvelle demande tant qu'ils durent. */
export const ACTIVE_RELAY_STATUSES: RelayCommandStatus[] = ["PENDING", "SENT", "RECEIVED"];

export function isActiveRelayStatus(status: string | null | undefined) {
  return ACTIVE_RELAY_STATUSES.includes(status as RelayCommandStatus);
}

/** Libellés français (clés du dictionnaire i18n). */
export const RELAY_STATUS_LABEL: Record<RelayCommandStatus | "CREATED", string> = {
  CREATED: "Demande enregistrée",
  PENDING: "En attente",
  SENT: "Envoyée",
  RECEIVED: "Reçue",
  APPLIED: "Exécutée",
  FAILED: "Échouée",
  EXPIRED: "Expirée",
  SUPERSEDED: "Remplacée",
};

/** Clé d'idempotence d'une demande : renvoyée après une erreur réseau, elle ne crée jamais
 *  une seconde commande côté serveur. */
export function newIdempotencyKey() {
  const random =
    typeof globalThis.crypto?.randomUUID === "function"
      ? globalThis.crypto.randomUUID()
      : `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
  return `relais-${random}`.slice(0, 64);
}
