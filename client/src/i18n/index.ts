import { WORDS_COMMON } from "./words.common";
import { WORDS_HOME } from "./words.home";
import { WORDS_AUTH } from "./words.auth";
import { WORDS_RESELLER } from "./words.reseller";

/**
 * Socle d'internationalisation (FR / SW / EN).
 *
 * Principe : la langue par défaut est le FRANÇAIS et le français est la
 * langue SOURCE. `t("Texte français")` renvoie :
 *   - le texte inchangé si la langue active est le français ;
 *   - la traduction du dictionnaire si elle existe ;
 *   - le texte français sinon (aucun texte ne peut disparaître).
 */
export type Locale = "fr" | "sw" | "en";

export const LOCALES: { code: Locale; label: string; short: string }[] = [
  { code: "fr", label: "Français", short: "FR" },
  { code: "sw", label: "Kiswahili", short: "SW" },
  { code: "en", label: "English", short: "EN" },
];

export const DEFAULT_LOCALE: Locale = "fr";
export const LOCALE_STORAGE_KEY = "virunga-locale";

export function isLocale(value: unknown): value is Locale {
  return value === "fr" || value === "sw" || value === "en";
}

/** Dictionnaire : clé = texte français, valeur = [anglais, swahili]. */
export const DICT: Record<string, [string, string]> = {
  ...WORDS_COMMON,
  ...WORDS_HOME,
  ...WORDS_AUTH,
  ...WORDS_RESELLER,
};

const INDEX: Record<Locale, number | null> = { fr: null, sw: 1, en: 0 };

export function translate(
  source: string,
  locale: Locale,
  vars?: Record<string, string | number>
): string {
  const index = INDEX[locale];
  let output =
    index === null ? source : (DICT[source]?.[index] ?? source);
  if (vars) {
    for (const [key, value] of Object.entries(vars)) {
      output = output.split(`{${key}}`).join(String(value));
    }
  }
  return output;
}

/** Nombre de chaînes traduites — sert à publier la couverture réelle. */
export const TRANSLATED_COUNT = Object.keys(DICT).length;

/**
 * Langue courante, au niveau du module.
 *
 * `t()` est appelable partout, sans crochet : la langue active est tenue ici
 * et mise à jour par `I18nProvider`. Les arbres de composants se rafraîchissent
 * parce que les pages (Home, Admin) consomment le contexte de langue ; les
 * composants du design system utilisent `useT()` et se rafraîchissent seuls.
 */
let currentLocale: Locale = DEFAULT_LOCALE;

export function getLocale(): Locale {
  return currentLocale;
}

/** Locale des formats de date et de nombre (Intl) selon la langue active. */
export function intlLocale(): string {
  return currentLocale === "en" ? "en-GB" : currentLocale === "sw" ? "sw-CD" : "fr-FR";
}

export function setModuleLocale(locale: Locale): void {
  currentLocale = locale;
}

/** Traduit un texte source français vers la langue active. */
export function t(
  source: string,
  vars?: Record<string, string | number>
): string {
  return translate(source, currentLocale, vars);
}

