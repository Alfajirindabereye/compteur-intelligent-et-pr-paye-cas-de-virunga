import "@testing-library/jest-dom/vitest";
import React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => {
  class ApiError extends Error {
    status: number;
    code?: string;
    remainingAttempts?: number;
    retryAfter?: number;
    fieldErrors: Record<string, string> = {};
    constructor(message: string, status: number, body: Record<string, unknown> = {}) {
      super(message);
      this.status = status;
      this.code = body.code as string | undefined;
      this.retryAfter = body.retry_after as number | undefined;
    }
  }
  return {
    ApiError,
    initiatePayment: vi.fn(),
    getPawaPayStatus: vi.fn(),
    applyManualToken: vi.fn(),
    downloadReceiptPdf: vi.fn(),
    getRememberedIdentity: vi.fn(() => null),
    setRememberedIdentity: vi.fn(),
    toastSuccess: vi.fn(),
  };
});
vi.mock("sonner", () => ({ toast: { success: mocks.toastSuccess } }));

vi.mock("@/lib/djangoEnergy", () => mocks);

import { RechargePanel } from "./RechargePanel";
import { SubscriberAuthDialog } from "./SubscriberAuthDialog";

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

async function goToConfirmation(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByText("25 000 FC"));
  await user.click(screen.getByRole("button", { name: "Continuer" }));
  await user.click(screen.getByText("Orange Money"));
  await user.type(screen.getByLabelText("Numéro Orange Money"), "0993456789");
  await user.click(screen.getByRole("button", { name: "Continuer" }));
}

describe("RechargePanel", () => {
  it("guides through amount, method and secret code, then follows the mobile-money payment to success", async () => {
    mocks.initiatePayment.mockResolvedValue({ provider: "pawapay", accepted: true, deposit_id: "dep-12345678", detail: "" });
    mocks.getPawaPayStatus.mockResolvedValue({ deposit_id: "dep-12345678", status: "COMPLETED", applied: true, recharge_id: "42", balance_kwh: 26.4 });
    const onDone = vi.fn();
    const user = userEvent.setup();
    render(<RechargePanel token="tok" onDone={onDone} cdfPerUsd={2500} cdfPerKwh={625} />);

    // Équivalence affichée en direct : 25 000 FC = 40 kWh = 10 US$ (tarif de Goma : 625 FC le kWh).
    await goToConfirmation(user);
    expect(screen.getByText("≈ 40,00 kWh")).toBeInTheDocument();
    expect(screen.getByText("Orange Money · 0993456789")).toBeInTheDocument();

    // Sans code secret, rien n'est envoyé.
    await user.click(screen.getByRole("button", { name: /Payer 25.000 FC/ }));
    expect(mocks.initiatePayment).not.toHaveBeenCalled();
    expect(screen.getByText("Saisissez votre code secret (8 caractères).")).toBeInTheDocument();

    await user.type(screen.getByLabelText("Votre code secret pour valider la recharge"), "Kiv@2580");
    await user.click(screen.getByRole("button", { name: /Payer 25.000 FC/ }));
    expect(mocks.initiatePayment).toHaveBeenCalledWith("tok", "pawapay", 25000, "CDF", { secretCode: "Kiv@2580", phoneNumber: "0993456789", network: "ORANGE_COD" });

    expect(await screen.findByText("Asante ! Votre recharge est confirmée")).toBeInTheDocument();
    // Message bref (toast) qui se ferme seul, en plus de l'écran de confirmation.
    expect(mocks.toastSuccess).toHaveBeenCalledWith("Recharge confirmée", { description: "Asante ! Votre recharge est confirmée" });
    expect(screen.getByText("26,40 kWh")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Télécharger le reçu PDF/ })).toBeInTheDocument();
    expect(onDone).toHaveBeenCalled();
  });

  it("shows the server error on the secret-code field and blocks payment while locked", async () => {
    mocks.initiatePayment.mockRejectedValue(new mocks.ApiError("Trop d'essais : compte verrouillé. Réessayez dans 15 min.", 423, { code: "secret_locked", retry_after: 900 }));
    const user = userEvent.setup();
    render(<RechargePanel token="tok" onDone={vi.fn()} />);
    await goToConfirmation(user);
    await user.type(screen.getByLabelText("Votre code secret pour valider la recharge"), "Bad#9999");
    await user.click(screen.getByRole("button", { name: /Payer/ }));
    expect(await screen.findByText(/compte verrouillé/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Payer/ })).toBeDisabled();
  });

  it("explains honestly that the provider is not configured (503) and debits nothing", async () => {
    mocks.initiatePayment.mockRejectedValue(new mocks.ApiError("PawaPay non configuré", 503));
    const user = userEvent.setup();
    render(<RechargePanel token="tok" onDone={vi.fn()} />);
    await goToConfirmation(user);
    await user.type(screen.getByLabelText("Votre code secret pour valider la recharge"), "Kiv@2580");
    await user.click(screen.getByRole("button", { name: /Payer/ }));
    expect(await screen.findByText(/Aucun montant n'a été débité/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Réessayer" })).toBeInTheDocument();
  });

  it("refuses an out-of-range custom amount", async () => {
    const user = userEvent.setup();
    render(<RechargePanel token="tok" onDone={vi.fn()} />);
    await user.type(screen.getByLabelText("Autre montant (FC)"), "100");
    await user.click(screen.getByRole("button", { name: "Continuer" }));
    expect(screen.getByText(/Montant entre/)).toBeInTheDocument();
    expect(screen.getByLabelText("Autre montant (FC)")).toHaveAttribute("aria-invalid", "true");
  });
});

describe("SubscriberAuthDialog", () => {
  it("logs in with name, first name and secret code, then locks with a countdown", async () => {
    const submit = vi.fn()
      .mockRejectedValueOnce(new mocks.ApiError("Identifiants incorrects.", 401, { code: "secret_invalid" }))
      .mockRejectedValueOnce(new mocks.ApiError("Trop d'essais : compte verrouillé. Réessayez dans 15 min.", 423, { code: "secret_locked", retry_after: 900 }));
    const user = userEvent.setup();
    render(<SubscriberAuthDialog open setOpen={vi.fn()} submit={submit} register={vi.fn()} />);

    // Plus de code compteur à la connexion : nom + prénom + code secret.
    expect(screen.queryByLabelText("Code du compteur")).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Nom"), "Kambale");
    await user.type(screen.getByLabelText("Prénom"), "Amani");
    await user.type(screen.getByLabelText("Code secret"), "Bad#9999");
    await user.click(screen.getByRole("button", { name: "Se connecter" }));
    // « Se souvenir de moi » est décoché par défaut.
    expect(screen.getByLabelText(/Se souvenir de moi/)).not.toBeChecked();
    expect(submit).toHaveBeenCalledWith({ lastName: "Kambale", firstName: "Amani", secretCode: "Bad#9999", remember: false });
    // Message neutre : il ne dit pas si le compte existe.
    expect(await screen.findByText("Identifiants incorrects.")).toBeInTheDocument();
    // Le code erroné est effacé pour une nouvelle saisie.
    expect(screen.getByLabelText("Code secret")).toHaveValue("");

    await user.type(screen.getByLabelText("Code secret"), "Bad#9998");
    await user.click(screen.getByRole("button", { name: "Se connecter" }));
    expect(await screen.findByText(/Nouvel essai possible dans 15:00/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Se connecter" })).toBeDisabled();
  });

  it("greets a remembered subscriber and only asks for the code", async () => {
    mocks.getRememberedIdentity.mockReturnValue({ lastName: "Kambale", firstName: "Amani" } as never);
    const submit = vi.fn().mockResolvedValue(undefined);
    const user = userEvent.setup();
    render(<SubscriberAuthDialog open setOpen={vi.fn()} submit={submit} register={vi.fn()} />);
    expect(screen.getByText("Bon retour !")).toBeInTheDocument();
    expect(screen.getByText("Amani KAMBALE")).toBeInTheDocument();
    expect(screen.queryByLabelText("Nom")).not.toBeInTheDocument();
    const code = screen.getByLabelText("Code secret");
    expect(code).toHaveAttribute("type", "password");
    await user.click(screen.getByRole("button", { name: "Afficher le code" }));
    expect(code).toHaveAttribute("type", "text");
    await user.type(code, "Kiv@2580");
    await user.click(screen.getByLabelText(/Se souvenir de moi/));
    await user.click(screen.getByRole("button", { name: "Se connecter" }));
    expect(submit).toHaveBeenCalledWith({ lastName: "Kambale", firstName: "Amani", secretCode: "Kiv@2580", remember: true });
    mocks.getRememberedIdentity.mockReturnValue(null);
  });
});

// Signalement du 5 décembre 2026 : « j'ai choisi 5 000 FC mais 20 000 FC / 8 kWh ont été
// crédités ». Le montant envoyé au serveur doit être celui choisi EN DERNIER, et le bouton
// de paiement doit annoncer exactement ce montant, quel que soit le chemin suivi.
describe("RechargePanel — montant choisi = montant envoyé", () => {
  async function payWith(user: ReturnType<typeof userEvent.setup>, expected: RegExp) {
    await user.click(screen.getByRole("button", { name: "Continuer" }));
    await user.click(screen.getByText("Orange Money"));
    await user.type(screen.getByLabelText("Numéro Orange Money"), "0993456789");
    await user.click(screen.getByRole("button", { name: "Continuer" }));
    await user.type(screen.getByLabelText("Votre code secret pour valider la recharge"), "Kiv@2580");
    await user.click(screen.getByRole("button", { name: expected }));
  }

  function renderPanel() {
    mocks.initiatePayment.mockResolvedValue({ provider: "pawapay", accepted: true, deposit_id: "dep-1", detail: "" });
    mocks.getPawaPayStatus.mockResolvedValue({ deposit_id: "dep-1", status: "ACCEPTED" });
    render(<RechargePanel token="tok" onDone={vi.fn()} cdfPerUsd={2500} cdfPerKwh={625} />);
    return userEvent.setup();
  }

  const sentAmount = () => mocks.initiatePayment.mock.calls[0][2];

  it("sends 5 000 FC (8 kWh) when the 5 000 FC tile is chosen", async () => {
    const user = renderPanel();
    await user.click(screen.getByText("5 000 FC"));
    await user.click(screen.getByRole("button", { name: "Continuer" }));
    await user.click(screen.getByText("Orange Money"));
    await user.type(screen.getByLabelText("Numéro Orange Money"), "0993456789");
    await user.click(screen.getByRole("button", { name: "Continuer" }));
    // Écran de confirmation : 5 000 FC = 8 kWh, annoncés avant de payer.
    expect(screen.getByText("≈ 8,00 kWh")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Votre code secret pour valider la recharge"), "Kiv@2580");
    await user.click(screen.getByRole("button", { name: /Payer 5.000 FC/ }));
    expect(sentAmount()).toBe(5000);
  });

  it("sends the last tile chosen after a change of mind (25 000 then 5 000)", async () => {
    const user = renderPanel();
    await user.click(screen.getByText("25 000 FC"));
    await user.click(screen.getByText("5 000 FC"));
    await payWith(user, /Payer 5.000 FC/);
    expect(sentAmount()).toBe(5000);
  });

  it("sends the typed amount over a previously selected tile", async () => {
    const user = renderPanel();
    await user.click(screen.getByText("25 000 FC"));
    await user.type(screen.getByLabelText("Autre montant (FC)"), "5000");
    await payWith(user, /Payer 5.000 FC/);
    expect(sentAmount()).toBe(5000);
  });

  it("lets the subscriber pay in dollars: 2 US$ by mobile money = 8 kWh, sent as USD", async () => {
    const user = renderPanel();
    await user.click(screen.getByRole("radio", { name: "Dollars (US$)" }));
    await user.click(screen.getByText("2,00 US$"));
    await user.click(screen.getByRole("button", { name: "Continuer" }));
    await user.click(screen.getByText("Orange Money"));
    await user.type(screen.getByLabelText("Numéro Orange Money"), "0993456789");
    await user.click(screen.getByRole("button", { name: "Continuer" }));
    expect(screen.getByText("≈ 8,00 kWh")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Votre code secret pour valider la recharge"), "Kiv@2580");
    await user.click(screen.getByRole("button", { name: /Payer 2,00\sUS\$/ }));
    expect(mocks.initiatePayment).toHaveBeenCalledWith("tok", "pawapay", 2, "USD", expect.objectContaining({ network: "ORANGE_COD" }));
  });

  it("accepts cents in dollars (7,50 US$) and refuses an amount out of bounds", async () => {
    const user = renderPanel();
    await user.click(screen.getByRole("radio", { name: "Dollars (US$)" }));
    const field = screen.getByLabelText("Autre montant (US$)");
    await user.type(field, "0,2");
    await user.click(screen.getByRole("button", { name: "Continuer" }));
    expect(screen.getByText(/Montant entre 0,50\sUS\$ et 400,00\sUS\$/)).toBeInTheDocument();
    await user.clear(field);
    await user.type(field, "7.509");
    expect(field).toHaveValue("7,50");
    await payWith(user, /Payer 7,50 US\$/);
    expect(mocks.initiatePayment.mock.calls[0].slice(2, 4)).toEqual([7.5, "USD"]);
  });

  it("never sends 25 000 FC unless 25 000 FC is announced on the pay button", async () => {
    const user = renderPanel();
    await user.click(screen.getByText("5 000 FC"));
    await user.click(screen.getByRole("button", { name: "Continuer" }));
    // Retour à l'étape du montant : le choix est conservé, pas remplacé par une autre valeur.
    await user.click(screen.getByRole("button", { name: /Retour/ }));
    expect(screen.getByRole("radio", { name: /^5.000 FC/ })).toBeChecked();
    expect(screen.getByRole("radio", { name: /25.000 FC/ })).not.toBeChecked();
  });
});
