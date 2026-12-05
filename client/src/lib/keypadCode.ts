/**
 * Code de recharge à 20 chiffres, tapé sur le clavier numérique du compteur.
 * Affiché par groupes de 4 (« 1234 5678 9012 3456 7890 ») pour être dicté et recopié sans
 * erreur. Les anciens tokens « VSE.… » (vendus avant la version 1.1.0) restent acceptés tels quels.
 */
export const KEYPAD_DIGITS = 20;

const isLegacy = (value: string) => /^\s*VSE\./i.test(value);

/** Affichage lisible ; un ancien token est rendu inchangé. */
export function groupKeypadCode(code: string): string {
  if (isLegacy(code)) return code.trim();
  const digits = code.replace(/\D/g, "");
  return digits.replace(/(\d{4})(?=\d)/g, "$1 ");
}

/** Saisie : ne garde que 20 chiffres, regroupés au fil de la frappe. */
export function formatKeypadInput(raw: string): string {
  if (isLegacy(raw)) return raw.trim();
  return groupKeypadCode(raw.replace(/\D/g, "").slice(0, KEYPAD_DIGITS));
}

/** Prêt à envoyer : 20 chiffres complets, ou un ancien token. */
export function isCompleteKeypadCode(value: string): boolean {
  return isLegacy(value) || value.replace(/\D/g, "").length === KEYPAD_DIGITS;
}
