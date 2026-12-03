export function normalizeMeterCode(value: string): string {
  return value.replace(/\D/g, "").slice(0, 20);
}

export function isValidMeterCode(value: string): boolean {
  return /^\d{20}$/.test(value);
}

// Numéro WhatsApp : on ne garde que les chiffres et un « + » de tête.
export function normalizeWhatsappNumber(value: string): string {
  return value.replace(/[^\d+]/g, "").slice(0, 16);
}

// Miroir du contrôle serveur (energy/notifications.py to_e164) : l'autorité reste
// le backend, ce test ne sert qu'à guider la saisie dans le formulaire.
export function isValidWhatsappNumber(value: string): boolean {
  const digits = value.replace(/\D/g, "");
  if (!digits) return false;
  // 0993 456 789 (local) ou 993 456 789 (sans le zéro) → 243…
  if (digits.startsWith("243")) return digits.length === 12;
  if (digits.startsWith("0")) return digits.length === 10;
  if (digits.length === 9) return true;
  // Numéro déjà international (+250…, +241…).
  return value.trim().startsWith("+") && digits.length >= 10 && digits.length <= 15;
}

export function isValidEmail(value: string): boolean {
  return /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(value.trim());
}

// Affichage lisible du code compteur : groupes de 4 chiffres (« 1698 5283 … »).
// La valeur envoyée au serveur reste les 20 chiffres sans espace.
export function formatMeterCode(value: string): string {
  return normalizeMeterCode(value).replace(/(\d{4})(?=\d)/g, "$1 ");
}

// PIN : 4 ou 6 chiffres (miroir de la règle serveur, qui reste l'autorité).
export function normalizePin(value: string): string {
  return value.replace(/\D/g, "").slice(0, 6);
}

export function isValidPin(value: string): boolean {
  return /^(\d{4}|\d{6})$/.test(value);
}

// PIN trivial refusé à la création (chiffres identiques ou suite 1234 / 9876).
export function isWeakPin(value: string): boolean {
  if (!/^\d+$/.test(value)) return false;
  const digits = value.split("").map(Number);
  if (new Set(digits).size === 1) return true;
  const steps = new Set(digits.slice(1).map((digit, i) => digit - digits[i]));
  return steps.size === 1 && (steps.has(1) || steps.has(-1));
}

// Code secret (connexion + validation des achats) : 8 caractères mêlant lettres,
// chiffres et au moins un signe, comme un mot de passe de messagerie.
// Miroir de accounts.secret_code_problems (le serveur reste l'autorité).
export const SECRET_CODE_LENGTH = 8;

export type SecretRule = { key: string; label: string; ok: boolean };

// Lettres latines, accents compris ; un « signe » est tout ce qui n'est ni
// lettre, ni chiffre, ni espace.
const LETTER = /[A-Za-zÀ-ÖØ-öø-ɏ]/;
const SYMBOL = /[^A-Za-zÀ-ÖØ-öø-ɏ0-9\s]/;

function plainName(value: string): string {
  return value
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();
}

export function secretCodeRules(code: string, names: string[] = []): SecretRule[] {
  const lowered = plainName(code).replace(/\s+/g, "");
  const parts = names
    .flatMap(name => plainName(name).split(/[\s\-_'’.]+/))
    .filter(part => part.length >= 4);
  return [
    { key: "length", label: "8 caractères exactement", ok: code.length === SECRET_CODE_LENGTH && !/\s/.test(code) },
    { key: "letter", label: "Une lettre", ok: LETTER.test(code) },
    { key: "digit", label: "Un chiffre", ok: /\d/.test(code) },
    { key: "symbol", label: "Un signe (@ # $ % & * ! ?)", ok: SYMBOL.test(code) },
    { key: "name", label: "Sans votre nom ni prénom", ok: !parts.some(part => lowered.includes(part.slice(0, 4))) },
  ];
}

export function isValidSecretCode(code: string, names: string[] = []): boolean {
  return secretCodeRules(code, names).every(rule => rule.ok);
}

// Proposition de code solide, générée localement (jamais envoyée tant que
// l'utilisateur ne l'a pas validée).
export function suggestSecretCode(): string {
  const letters = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ";
  const digits = "23456789";
  const symbols = "@#$%&*!?";
  const pick = (set: string) => {
    const values = new Uint32Array(1);
    crypto.getRandomValues(values);
    return set[values[0] % set.length];
  };
  const chars = [pick(letters.slice(23)), pick(letters.slice(0, 23)), pick(digits), pick(symbols)];
  while (chars.length < SECRET_CODE_LENGTH) chars.push(pick(letters + digits));
  for (let i = chars.length - 1; i > 0; i--) {
    const values = new Uint32Array(1);
    crypto.getRandomValues(values);
    const j = values[0] % (i + 1);
    [chars[i], chars[j]] = [chars[j], chars[i]];
  }
  return chars.join("");
}
