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
  };
});

vi.mock("@/lib/djangoEnergy", () => mocks);

import { RechargePanel } from "./RechargePanel";
import { SubscriberAuthDialog } from "./SubscriberAuthDialog";

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

async function goToConfirmation(user: ReturnType<typeof userEvent.setup>) {
  await user.click(screen.getByText("20 000 FC"));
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
    render(<RechargePanel token="tok" onDone={onDone} cdfPerUsd={2500} cdfPerKwh={2500} />);

    // Équivalence affichée en direct : 20 000 FC = 8 kWh = 8 US$ au tarif de test.
    await goToConfirmation(user);
    expect(screen.getByText("≈ 8 kWh")).toBeInTheDocument();
    expect(screen.getByText("Orange Money · 0993456789")).toBeInTheDocument();

    // Sans code secret, rien n'est envoyé.
    await user.click(screen.getByRole("button", { name: /Payer 20.000 FC/ }));
    expect(mocks.initiatePayment).not.toHaveBeenCalled();
    expect(screen.getByText("Saisissez votre code secret (8 caractères).")).toBeInTheDocument();

    await user.type(screen.getByLabelText("Votre code secret pour valider l'achat"), "Kiv@2580");
    await user.click(screen.getByRole("button", { name: /Payer 20.000 FC/ }));
    expect(mocks.initiatePayment).toHaveBeenCalledWith("tok", "pawapay", 20000, { secretCode: "Kiv@2580", phoneNumber: "0993456789", network: "ORANGE_COD" });

    expect(await screen.findByText("Recharge réussie")).toBeInTheDocument();
    expect(screen.getByText("26,4 kWh")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Télécharger le reçu PDF/ })).toBeInTheDocument();
    expect(onDone).toHaveBeenCalled();
  });

  it("shows the server error on the secret-code field and blocks payment while locked", async () => {
    mocks.initiatePayment.mockRejectedValue(new mocks.ApiError("Trop d'essais : compte verrouillé. Réessayez dans 15 min.", 423, { code: "secret_locked", retry_after: 900 }));
    const user = userEvent.setup();
    render(<RechargePanel token="tok" onDone={vi.fn()} />);
    await goToConfirmation(user);
    await user.type(screen.getByLabelText("Votre code secret pour valider l'achat"), "Bad#9999");
    await user.click(screen.getByRole("button", { name: /Payer/ }));
    expect(await screen.findByText(/compte verrouillé/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Payer/ })).toBeDisabled();
  });

  it("explains honestly that the provider is not configured (503) and debits nothing", async () => {
    mocks.initiatePayment.mockRejectedValue(new mocks.ApiError("PawaPay non configuré", 503));
    const user = userEvent.setup();
    render(<RechargePanel token="tok" onDone={vi.fn()} />);
    await goToConfirmation(user);
    await user.type(screen.getByLabelText("Votre code secret pour valider l'achat"), "Kiv@2580");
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
      .mockRejectedValueOnce(new mocks.ApiError("Nom, prénom ou code secret incorrect. Il vous reste 4 essais avant un blocage de 15 minutes.", 401, { code: "secret_invalid" }))
      .mockRejectedValueOnce(new mocks.ApiError("Trop d'essais : compte verrouillé. Réessayez dans 15 min.", 423, { code: "secret_locked", retry_after: 900 }));
    const user = userEvent.setup();
    render(<SubscriberAuthDialog open setOpen={vi.fn()} submit={submit} register={vi.fn()} />);

    // Plus de code compteur à la connexion : nom + prénom + code secret.
    expect(screen.queryByLabelText("Code du compteur")).not.toBeInTheDocument();
    await user.type(screen.getByLabelText("Nom"), "Kambale");
    await user.type(screen.getByLabelText("Prénom"), "Amani");
    await user.type(screen.getByLabelText("Code secret"), "Bad#9999");
    await user.click(screen.getByRole("button", { name: "Se connecter" }));
    expect(submit).toHaveBeenCalledWith({ lastName: "Kambale", firstName: "Amani", secretCode: "Bad#9999", remember: true });
    expect(await screen.findByText(/Il vous reste 4 essais/)).toBeInTheDocument();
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
    await user.click(screen.getByLabelText(/Rester connecté/));
    await user.click(screen.getByRole("button", { name: "Se connecter" }));
    expect(submit).toHaveBeenCalledWith({ lastName: "Kambale", firstName: "Amani", secretCode: "Kiv@2580", remember: false });
    mocks.getRememberedIdentity.mockReturnValue(null);
  });
});
