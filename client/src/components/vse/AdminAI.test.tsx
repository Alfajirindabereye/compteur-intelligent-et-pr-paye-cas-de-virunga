import "@testing-library/jest-dom/vitest";
import React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AdminAI } from "./AdminAI";

const mocks = vi.hoisted(() => ({
  getReviewItems: vi.fn(),
  getDailySummary: vi.fn(),
  getAiUsage: vi.fn(),
  getForecast: vi.fn(),
  askStats: vi.fn(),
  draftMessage: vi.fn(),
}));
vi.mock("@/lib/adminAi", () => mocks);

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

function setup() {
  mocks.getReviewItems.mockResolvedValue({
    items: [
      { severity: "CRITIQUE", kind: "CAPOT_OUVERT", meter_id: "VSF-001", sector: "Himbi", reason: "Capot du compteur ouvert.", since: null },
      { severity: "MOYENNE", kind: "PIC_CONSOMMATION", meter_id: "VSF-002", sector: "Katindo", reason: "Pic de consommation.", since: null },
    ],
  });
  mocks.getDailySummary.mockResolvedValue({ text: "Aujourd'hui : 2 recharge(s)." });
  mocks.getAiUsage.mockResolvedValue({
    month: "2026-12", questions: 3, by_engine: { deepseek: 1, local: 2, secours: 0 }, refused: 0,
    prompt_tokens: 10, completion_tokens: 5, cost_usd: 0.01, cost_cdf: 25, projected_month_usd: 0.3,
    projected_month_cdf: 750, daily_limit_per_user: 100, llm_configured: false, model: "deepseek-flash",
  });
  mocks.getForecast.mockResolvedValue({ method: "historique insuffisant", scope: "réseau", history: [], forecast: [], total_kwh: null });
  mocks.draftMessage.mockResolvedValue({
    kind: "CREDIT_BAS", engine: "rules", sent: false, text: "Bonjour Amani, votre crédit est bas.",
    note: "Brouillon : relisez-le, corrigez-le puis envoyez-le vous-même. L'IA n'envoie rien.",
  });
  return userEvent.setup();
}

describe("AdminAI", () => {
  it("lists what to check, most severe first, with the reason", async () => {
    setup();
    render(<AdminAI token="tok" />);
    const critical = await screen.findByText("Capot du compteur ouvert.");
    const medium = screen.getByText("Pic de consommation.");
    expect(critical.compareDocumentPosition(medium) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(screen.getByText("Aujourd'hui : 2 recharge(s).")).toBeInTheDocument();
    expect(screen.getByText("non configuré (moteur local)")).toBeInTheDocument();
  });

  it("shows an editable draft that is never sent", async () => {
    const user = setup();
    render(<AdminAI token="tok" />);
    await screen.findByText("Capot du compteur ouvert.");
    await user.type(screen.getByLabelText("Compteur"), "VSF-001");
    await user.click(screen.getByRole("button", { name: "Rédiger" }));
    expect(mocks.draftMessage).toHaveBeenCalledWith("tok", "CREDIT_BAS", "VSF-001", "");
    const draft = await screen.findByLabelText("Brouillon à relire");
    expect(draft).toHaveValue("Bonjour Amani, votre crédit est bas.");
    expect(screen.getByText(/L'IA n'envoie rien/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Envoyer/ })).not.toBeInTheDocument();
  });
});
