// Petit reçu d'une vente de revendeur, à envoyer au client par WhatsApp ou par e-mail.
//
// Le reçu contient le code de recharge à 20 chiffres : en cas de perturbation du réseau
// (le compteur ne reçoit pas le crédit automatiquement), le client le tape au clavier du
// compteur. Aucun envoi ne passe par le serveur : les liens ouvrent WhatsApp, Gmail ou
// l'application e-mail du téléphone du revendeur, qui choisit le destinataire.
import { t } from "@/i18n";
import { formatDateTime, formatKwh } from "@/lib/format";
import { groupKeypadCode } from "@/lib/keypadCode";
import { formatMeterCode } from "@/lib/meterValidation";
import { formatCdf, type Reseller, type ResellerSale } from "@/lib/resellerApi";

export type SaleReceipt = { subject: string; text: string };

export function buildSaleReceipt(sale: ResellerSale & { token: string }, reseller: Pick<Reseller, "business_name" | "reseller_code">): SaleReceipt {
  const subject = `${t("Reçu de recharge")} · ${formatKwh(sale.energy_kwh)} · Virunga Smart Energy`;
  const lines = [
    `Virunga Smart Energy — ${t("Reçu de recharge")}`,
    "",
    `${t("Date")} : ${formatDateTime(sale.created_at)}`,
    `${t("Revendeur")} : ${reseller.business_name} (${reseller.reseller_code})`,
    `${t("Compteur")} : ${formatMeterCode(sale.meter_code)}${sale.holder ? ` (${sale.holder})` : ""}`,
    `${t("Montant payé")} : ${formatCdf(sale.amount_cdf)}`,
    `${t("Énergie")} : ${formatKwh(sale.energy_kwh)}`,
    `${t("Référence de la vente")} : ${sale.id}`,
    "",
    `${t("Code de recharge")} :`,
    groupKeypadCode(sale.token),
    "",
    t("Le crédit arrive normalement tout seul sur le compteur. En cas de perturbation du réseau, tapez ce code au clavier du compteur. Il ne sert qu'une fois : ne le partagez avec personne d'autre."),
  ];
  return { subject, text: lines.join("\n") };
}

/** Lien WhatsApp : vers le numéro du client s'il est connu, sinon WhatsApp demande le contact. */
export function whatsappReceiptUrl(receipt: SaleReceipt, phone?: string) {
  const digits = (phone ?? "").replace(/\D/g, "");
  return `https://wa.me/${digits}?text=${encodeURIComponent(receipt.text)}`;
}

/** Fenêtre de rédaction Gmail déjà remplie (le revendeur relit puis envoie). */
export function gmailReceiptUrl(receipt: SaleReceipt, to = "") {
  const params = new URLSearchParams({ view: "cm", fs: "1", to: to.trim(), su: receipt.subject, body: receipt.text });
  return `https://mail.google.com/mail/?${params.toString()}`;
}

/** Application e-mail du téléphone ou de l'ordinateur (Outlook, Mail…). */
export function mailtoReceiptUrl(receipt: SaleReceipt, to = "") {
  return `mailto:${encodeURIComponent(to.trim())}?subject=${encodeURIComponent(receipt.subject)}&body=${encodeURIComponent(receipt.text)}`;
}
