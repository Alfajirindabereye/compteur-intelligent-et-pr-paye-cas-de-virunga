import { describe, expect, it } from "vitest";
import { buildSaleReceipt, gmailReceiptUrl, mailtoReceiptUrl, whatsappReceiptUrl } from "./saleReceipt";

const sale = {
  id: 42, meter_code: "16985283225789916672", holder: "N. ALFAJIRI", amount_cdf: 5000, energy_kwh: 8,
  customer_phone: "", token_used: false, created_at: "2026-12-10T08:15:00Z", token: "12345678901234567890",
};
const reseller = { business_name: "Kahindo Énergie Services", reseller_code: "REV-DEMO01" };

describe("reçu d'une vente de revendeur", () => {
  it("contains the amount, the energy, the meter and the keypad code for a network outage", () => {
    const { subject, text } = buildSaleReceipt(sale, reseller);
    expect(subject).toContain("Reçu de recharge");
    expect(text).toContain("Kahindo Énergie Services (REV-DEMO01)");
    expect(text).toContain("1698 5283 2257 8991 6672");
    expect(text).toMatch(/5\s000\s*FC/);
    expect(text).toContain("Référence de la vente : 42");
    expect(text).toContain("1234 5678 9012 3456 7890");
    expect(text).toContain("En cas de perturbation du réseau, tapez ce code au clavier du compteur.");
  });

  it("opens WhatsApp, Gmail or the mail app with the receipt already written", () => {
    const receipt = buildSaleReceipt(sale, reseller);
    expect(whatsappReceiptUrl(receipt, "+243 993 000 111")).toMatch(/^https:\/\/wa\.me\/243993000111\?text=/);
    expect(whatsappReceiptUrl(receipt)).toMatch(/^https:\/\/wa\.me\/\?text=/); // le revendeur choisit le contact
    const gmail = new URL(gmailReceiptUrl(receipt, " client@gmail.com "));
    expect(gmail.host).toBe("mail.google.com");
    expect(gmail.searchParams.get("to")).toBe("client@gmail.com");
    expect(gmail.searchParams.get("body")).toContain("1234 5678 9012 3456 7890");
    expect(mailtoReceiptUrl(receipt, "client@gmail.com")).toMatch(/^mailto:client%40gmail\.com\?subject=/);
  });
});
