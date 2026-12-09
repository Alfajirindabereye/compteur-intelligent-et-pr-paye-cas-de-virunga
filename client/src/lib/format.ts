import { intlLocale } from "@/i18n";

/**
 * Formats d'affichage communs à toute l'interface : un nombre, une date ou un
 * montant s'écrit partout de la même façon.
 *   « 20,15 kWh » · « 50 363 FC » · « 20,15 US$ » · « 09/12/2026 14:35 »
 * Les séparateurs suivent la langue choisie (virgule en français, point en
 * anglais) ; l'espace avant l'unité est insécable (pas de retour à la ligne).
 */
const NBSP = " ";

/** Nombre avec un nombre FIXE de décimales (20,10 et non 20,1). */
export function formatNumber(value: number | null | undefined, digits = 2): string {
  const safe = Number.isFinite(Number(value)) ? Number(value) : 0;
  return new Intl.NumberFormat(intlLocale(), {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(safe);
}

/** Énergie : « 20,15 kWh ». */
export function formatKwh(value: number | null | undefined, digits = 2): string {
  return `${formatNumber(value, digits)}${NBSP}kWh`;
}

/** Francs congolais, sans décimales : « 50 363 FC ». */
export function formatFc(value: number | null | undefined): string {
  return `${formatNumber(Math.round(Number(value) || 0), 0)}${NBSP}FC`;
}

/** Dollars américains : « 20,15 US$ ». */
export function formatUsd(value: number | null | undefined): string {
  return `${formatNumber(value, 2)}${NBSP}US$`;
}

/** Montant dans sa devise (« CDF » ou « USD » côté API). */
export function formatMoney(value: number | null | undefined, currency: string): string {
  return currency === "USD" ? formatUsd(value) : formatFc(value);
}

function toDate(value: string | number | Date | null | undefined): Date | null {
  if (value === null || value === undefined || value === "") return null;
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

const pad = (n: number) => String(n).padStart(2, "0");

/** Date seule : « 09/12/2026 » (chaîne vide si la date est absente ou invalide). */
export function formatDate(value: string | number | Date | null | undefined): string {
  const date = toDate(value);
  if (!date) return "";
  return `${pad(date.getDate())}/${pad(date.getMonth() + 1)}/${date.getFullYear()}`;
}

/** Heure seule : « 14:35 ». */
export function formatTime(value: string | number | Date | null | undefined): string {
  const date = toDate(value);
  if (!date) return "";
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** Date et heure : « 09/12/2026 14:35 ». */
export function formatDateTime(value: string | number | Date | null | undefined): string {
  const date = toDate(value);
  if (!date) return "";
  return `${formatDate(date)} ${formatTime(date)}`;
}
