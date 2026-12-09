import { describe, expect, it } from "vitest";

import {
  formatDate,
  formatDateTime,
  formatFc,
  formatKwh,
  formatMoney,
  formatNumber,
  formatTime,
  formatUsd,
} from "./format";

// Espaces insécables (fine ou normale) normalisés pour comparer simplement.
const plain = (text: string) => text.replace(/[  ]/g, " ");

describe("formats communs (français)", () => {
  it("écrit l'énergie avec deux décimales fixes", () => {
    expect(plain(formatKwh(20.15))).toBe("20,15 kWh");
    expect(plain(formatKwh(20.1))).toBe("20,10 kWh");
    expect(plain(formatKwh(null))).toBe("0,00 kWh");
  });

  it("écrit les francs sans décimales, avec séparateur de milliers", () => {
    expect(plain(formatFc(50363.4))).toBe("50 363 FC");
  });

  it("écrit les dollars avec deux décimales et « US$ »", () => {
    expect(plain(formatUsd(20.15))).toBe("20,15 US$");
    expect(plain(formatMoney(10, "USD"))).toBe("10,00 US$");
    expect(plain(formatMoney(25000, "CDF"))).toBe("25 000 FC");
  });

  it("garde un nombre fixe de décimales", () => {
    expect(formatNumber(3, 1)).toBe("3,0");
  });

  it("écrit les dates en jj/mm/aaaa hh:mm", () => {
    const date = new Date(2026, 11, 9, 14, 35, 59);
    expect(formatDateTime(date)).toBe("09/12/2026 14:35");
    expect(formatDate(date)).toBe("09/12/2026");
    expect(formatTime(date)).toBe("14:35");
  });

  it("ne plante pas sur une date absente ou invalide", () => {
    expect(formatDateTime(null)).toBe("");
    expect(formatDate("pas une date")).toBe("");
  });
});
