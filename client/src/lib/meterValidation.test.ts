import { describe, expect, it } from "vitest";
import {
  isValidEmail,
  isValidMeterCode,
  isValidWhatsappNumber,
  normalizeMeterCode,
  normalizeWhatsappNumber,
} from "./meterValidation";

describe("meter code validation", () => {
  it("keeps only digits and limits the code to 20 characters", () => {
    expect(normalizeMeterCode("12ab34-5678901234567890")).toBe("12345678901234567890");
  });

  it("accepts exactly 20 digits and rejects every other length", () => {
    expect(isValidMeterCode("12345678901234567890")).toBe(true);
    expect(isValidMeterCode("1234567890123456789")).toBe(false);
    expect(isValidMeterCode("123456789012345678901")).toBe(false);
  });
});

describe("subscriber registration fields", () => {
  it("keeps digits and an optional leading plus in a WhatsApp number", () => {
    expect(normalizeWhatsappNumber("0993 456 789")).toBe("0993456789");
    expect(normalizeWhatsappNumber("+243 993-456-789")).toBe("+243993456789");
  });

  it("accepts local and international DRC numbers, rejects unusable input", () => {
    expect(isValidWhatsappNumber("0993456789")).toBe(true);
    expect(isValidWhatsappNumber("993456789")).toBe(true);
    expect(isValidWhatsappNumber("+243993456789")).toBe(true);
    expect(isValidWhatsappNumber("12")).toBe(false);
    expect(isValidWhatsappNumber("")).toBe(false);
    expect(isValidWhatsappNumber("24399345678")).toBe(false);
  });

  it("requires a plausible email address", () => {
    expect(isValidEmail("ndabereye@example.com")).toBe(true);
    expect(isValidEmail("ndabereye@example")).toBe(false);
    expect(isValidEmail("ndabereye.example.com")).toBe(false);
    expect(isValidEmail("")).toBe(false);
  });
});

describe("PIN validation", () => {
  it("accepts 4 or 6 digits only", async () => {
    const { isValidPin, normalizePin } = await import("./meterValidation");
    expect(normalizePin("12a4-56789")).toBe("124567");
    expect(isValidPin("2580")).toBe(true);
    expect(isValidPin("258013")).toBe(true);
    for (const pin of ["", "12", "12345", "1234567", "abcd"]) expect(isValidPin(pin)).toBe(false);
  });

  it("flags trivial PINs (same digit or straight sequence)", async () => {
    const { isWeakPin } = await import("./meterValidation");
    for (const pin of ["1111", "1234", "9876", "000000", "123456"]) expect(isWeakPin(pin)).toBe(true);
    for (const pin of ["2580", "4826", "482613"]) expect(isWeakPin(pin)).toBe(false);
  });

  it("formats the meter code in groups of four for reading", async () => {
    const { formatMeterCode } = await import("./meterValidation");
    expect(formatMeterCode("16985283225789916672")).toBe("1698 5283 2257 8991 6672");
  });
});

describe("secret code", () => {
  it("requires 8 characters mixing letters, digits and a symbol, without the name", async () => {
    const { isValidSecretCode, secretCodeRules, suggestSecretCode } = await import("./meterValidation");
    expect(isValidSecretCode("Lac#2026")).toBe(true);
    expect(isValidSecretCode("é#123456")).toBe(true);
    for (const code of ["Ab#12", "abcdefgh", "abcd1234", "abcd#efg", "1234#567", "Ab#1 234", "Ab#123456"])
      expect(isValidSecretCode(code), code).toBe(false);
    expect(isValidSecretCode("Alfa#123", ["Alfajiri", "Ndabereye"])).toBe(false);
    expect(secretCodeRules("abc").filter(rule => !rule.ok).map(rule => rule.key)).toEqual(["length", "digit", "symbol"]);
    for (let i = 0; i < 20; i++) expect(isValidSecretCode(suggestSecretCode())).toBe(true);
  });
});
