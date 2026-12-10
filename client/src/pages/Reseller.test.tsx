import "@testing-library/jest-dom/vitest";
import React from "react";
import { act, cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

const reseller = {
  id: 1, reseller_code: "REV-DEMO01", first_name: "Furaha", last_name: "KAHINDO", middle_name: "",
  phone: "+243993000111", phone_2: "", email: "", business_name: "Kahindo Énergie Services",
  business_doc_type: "RCCM", business_doc_number: "CD/GOM/RCCM/24-A-01234", has_document: true,
  has_location_photo: false, shop_city: "Goma", shop_locality: "Himbi", shop_avenue: "des Volcans",
  shop_number: "21", shop_landmark: "", shop_address: "Av. des Volcans n° 21, Himbi, Goma",
  sales_zone: "Himbi et Katindo", latitude: null, longitude: null, status: "APPROVED",
  status_label: "Agréé — vente autorisée", status_reason: "", can_sell: true, is_demo: true,
  created_at: "2026-12-01T10:00:00Z", reviewed_at: null,
};
const stats = {
  today_count: 0, today_amount_cdf: 0, total_count: 0, total_amount_cdf: 0, total_energy_kwh: 0,
  customers: 0, last_7_days: [],
};

const mocks = vi.hoisted(() => ({
  refreshResellerSession: vi.fn(),
  getResellerDashboard: vi.fn(),
  getResellerSales: vi.fn(),
  getResellerToken: vi.fn(() => null),
  logoutReseller: vi.fn(),
  loginReseller: vi.fn(),
  lookupMeter: vi.fn(),
  sellCredit: vi.fn(),
}));

vi.mock("@/lib/resellerApi", async importOriginal => ({
  ...(await importOriginal<typeof import("@/lib/resellerApi")>()),
  ...mocks,
  registerReseller: vi.fn(),
}));

import Reseller from "./Reseller";

// L'espace ne s'ouvre jamais tout seul : chaque test passe par la connexion.
async function signIn(user: ReturnType<typeof userEvent.setup>) {
  mocks.loginReseller.mockResolvedValue({ access_token: "tok", reseller });
  await screen.findByText("Connexion revendeur");
  await user.type(screen.getByLabelText("Nom"), "Kahindo");
  await user.type(screen.getByLabelText("Prénom"), "Furaha");
  await user.type(screen.getByLabelText("Code secret"), "Rev#2026");
  await user.click(screen.getByRole("button", { name: "Se connecter" }));
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  localStorage.clear();
});

describe("Espace revendeur", () => {
  it("never reopens a session left on this browser, even one kept with « Se souvenir de moi »", async () => {
    localStorage.setItem("vse-session-reseller", "1");
    localStorage.setItem("vse-remembered-reseller", JSON.stringify({ lastName: "KAHINDO", firstName: "Furaha" }));
    mocks.refreshResellerSession.mockResolvedValue({ access_token: "tok", reseller, remember: true });
    render(<Reseller />);

    expect(await screen.findByText("Connexion revendeur")).toBeInTheDocument();
    // La session laissée est fermée sur le serveur ; rien du revendeur n'est lu ni affiché.
    expect(mocks.logoutReseller).toHaveBeenCalledTimes(1);
    expect(mocks.refreshResellerSession).not.toHaveBeenCalled();
    expect(mocks.getResellerDashboard).not.toHaveBeenCalled();
    expect(document.body.textContent).not.toMatch(/Kahindo|Furaha/i);
    expect(localStorage.getItem("vse-remembered-reseller")).toBeNull();
    expect(screen.queryByLabelText(/Se souvenir de moi/)).not.toBeInTheDocument();
  });

  it("shows the login form when no session exists, then opens the dashboard", async () => {
    mocks.refreshResellerSession.mockRejectedValue(new Error("Aucune session"));
    mocks.loginReseller.mockResolvedValue({ access_token: "tok", reseller });
    mocks.getResellerDashboard.mockResolvedValue({ reseller, stats, tariff: { cdf_per_kwh: 2500, cdf_per_usd: 2500 } });
    mocks.getResellerSales.mockResolvedValue({ sales: [] });
    const user = userEvent.setup();
    render(<Reseller />);

    expect(await screen.findByText("Connexion revendeur")).toBeInTheDocument();
    // Jamais connecté sur ce navigateur : aucune requête de reconnexion (pas de 401 inutile).
    expect(mocks.refreshResellerSession).not.toHaveBeenCalled();
    await user.type(screen.getByLabelText("Nom"), "Kahindo");
    await user.type(screen.getByLabelText("Prénom"), "Furaha");
    await user.type(screen.getByLabelText("Code secret"), "Rev#2026");
    await user.click(screen.getByRole("button", { name: "Se connecter" }));
    expect(mocks.loginReseller).toHaveBeenCalledWith({ lastName: "Kahindo", firstName: "Furaha", secretCode: "Rev#2026", remember: false });
    expect(await screen.findByRole("heading", { name: "Kahindo Énergie Services" })).toBeInTheDocument();
    expect(screen.getByText(/Revendeur agréé/)).toBeInTheDocument();
  });

  it("checks the meter, sells a token and shows it with the updated history", async () => {
    mocks.getResellerDashboard.mockResolvedValue({ reseller, stats, tariff: { cdf_per_kwh: 2500, cdf_per_usd: 2500 } });
    mocks.getResellerSales.mockResolvedValue({ sales: [] });
    mocks.lookupMeter.mockResolvedValue({ meter_code: "16985283225789916672", holder: "N. ALFAJIRI", registered: true, city: "Goma", locality: "Himbi", sector: "", can_notify: true });
    mocks.sellCredit.mockResolvedValue({
      id: 9, meter_code: "16985283225789916672", holder: "N. ALFAJIRI", amount_cdf: 5000, energy_kwh: 2,
      customer_phone: "", token_used: false, created_at: "2026-12-01T12:00:00Z", token: "VSE.abc.def",
      delivery: { household: "queued", customer: "skipped" }, stats: { ...stats, today_count: 1, today_amount_cdf: 5000 },
    });
    const user = userEvent.setup();
    render(<Reseller />);
    await signIn(user);

    await screen.findByText("Vendre du crédit");
    await user.type(screen.getByLabelText(/Code du compteur du client/), "16985283225789916672");
    await user.click(screen.getByRole("button", { name: /Vérifier/ }));
    expect(await screen.findByText("N. ALFAJIRI")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^5\s000$/ }));
    expect(screen.getByText("2,00 kWh")).toBeInTheDocument();
    // Sans le code secret, la vente n'est pas envoyée.
    await user.click(screen.getByRole("button", { name: "Émettre le token" }));
    expect(await screen.findByText("Tapez votre code secret pour confirmer la vente.")).toBeInTheDocument();
    expect(mocks.sellCredit).not.toHaveBeenCalled();
    await user.type(screen.getByLabelText(/Votre code secret/), "Rev#2026");
    await user.click(screen.getByRole("button", { name: "Émettre le token" }));
    expect(mocks.sellCredit).toHaveBeenCalledWith({ meterCode: "16985283225789916672", amountCdf: 5000, customerPhone: "", sendWhatsapp: true, secretCode: "Rev#2026" });
    expect(await screen.findByText("VSE.abc.def")).toBeInTheDocument();
    // Le reçu (montant, énergie, code de secours) part par WhatsApp ou par e-mail.
    expect(screen.getByRole("link", { name: /Reçu par WhatsApp/ }).getAttribute("href")).toMatch(/^https:\/\/wa\.me\/\?text=.*Re%C3%A7u%20de%20recharge/);
    await user.type(screen.getByLabelText(/E-mail du client/), "client@gmail.com");
    expect(screen.getByRole("link", { name: /Reçu par Gmail/ }).getAttribute("href")).toContain("to=client%40gmail.com");
    expect(screen.getAllByText(/N. ALFAJIRI/).length).toBeGreaterThan(1); // historique mis à jour
  });

  it("closes the session after 15 minutes without activity", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      mocks.getResellerDashboard.mockResolvedValue({ reseller, stats, tariff: { cdf_per_kwh: 2500, cdf_per_usd: 2500 } });
      mocks.getResellerSales.mockResolvedValue({ sales: [] });
      mocks.logoutReseller.mockResolvedValue(undefined);
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      render(<Reseller />);
      await signIn(user);
      await screen.findByText("Vendre du crédit");
      await act(async () => {
        vi.advanceTimersByTime(15 * 60 * 1000 + 10);
      });
      expect(await screen.findByText(/Session fermée après 15 minutes sans activité/)).toBeInTheDocument();
      expect(screen.getByText("Connexion revendeur")).toBeInTheDocument();
      expect(mocks.logoutReseller).toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it("locks selling while the application is pending", async () => {
    mocks.getResellerDashboard.mockResolvedValue({
      reseller: { ...reseller, status: "PENDING", can_sell: false, status_label: "En attente de vérification" },
      stats, tariff: { cdf_per_kwh: 2500, cdf_per_usd: 2500 },
    });
    mocks.getResellerSales.mockResolvedValue({ sales: [] });
    const user = userEvent.setup();
    render(<Reseller />);
    await signIn(user);
    expect(await screen.findByText("Dossier en cours de vérification")).toBeInTheDocument();
    expect(screen.getByText("Vente verrouillée")).toBeInTheDocument();
    expect(screen.getByLabelText(/Code du compteur du client/)).toBeDisabled();
  });
});
