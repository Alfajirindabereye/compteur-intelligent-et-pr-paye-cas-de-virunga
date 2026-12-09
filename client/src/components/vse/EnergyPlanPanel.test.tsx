import "@testing-library/jest-dom/vitest";
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

/**
 * Programme d'énergie : l'abonné définit le kWh qu'il veut utiliser
 * (journée ou plage horaire), le suivi venant du serveur.
 */

const mocks = vi.hoisted(() => ({
  plans: [] as unknown[],
  createEnergyPlan: vi.fn().mockResolvedValue({ id: 9 }),
  patchEnergyPlan: vi.fn().mockResolvedValue({ id: 1 }),
  deleteEnergyPlan: vi.fn().mockResolvedValue(undefined),
}));

vi.mock("@/lib/djangoEnergy", () => ({
  useDjangoEnergyPlans: () => ({
    data: {
      plans: mocks.plans,
      max_plans: 10,
      modes: [
        { code: "DAILY", label: "Aujourd'hui" },
        { code: "WINDOW", label: "Plage horaire" },
      ],
    },
    isLoading: false,
    error: null,
  }),
  createEnergyPlan: mocks.createEnergyPlan,
  patchEnergyPlan: mocks.patchEnergyPlan,
  deleteEnergyPlan: mocks.deleteEnergyPlan,
}));

import { EnergyPlanPanel } from "./EnergyPlanPanel";

const dailyPlan = {
  id: 1,
  mode: "DAILY" as const,
  target_kwh: 10,
  warning_percentage: 80,
  start_hour: null,
  end_hour: null,
  is_active: true,
  period_label: "aujourd'hui",
  period_start: "",
  period_end: "",
  consumed_kwh: 6.4,
  remaining_kwh: 3.6,
  percent: 64,
  exceeded: false,
  near_limit: false,
  elapsed_percent: 72,
  projection_kwh: 8.9,
  status: "EN_COURS" as const,
  message: "6.40 kWh consommés sur 10 kWh aujourd'hui, il reste 3.60 kWh.",
};

const windowPlan = {
  ...dailyPlan,
  id: 2,
  mode: "WINDOW" as const,
  target_kwh: 2,
  start_hour: 18,
  end_hour: 22,
  period_label: "de 18:00 à 22:00",
  consumed_kwh: 1.8,
  remaining_kwh: 0.2,
  percent: 90,
  near_limit: true,
  elapsed_percent: 85,
  projection_kwh: 2.1,
  status: "PROCHE" as const,
  message:
    "Objectif presque atteint : 1.80 kWh sur 2 kWh de 18:00 à 22:00, il reste 0.20 kWh.",
};

afterEach(cleanup);

/**
 * jsdom n'implémente pas la soumission implicite d'un formulaire par un clic sur
 * un bouton « type=submit » : on déclenche donc l'événement submit du formulaire
 * (le navigateur réel, lui, soumet bien au clic).
 */
const submitForm = () =>
  fireEvent.submit(
    screen.getByRole("form", { name: "Définir un objectif de consommation" })
  );

beforeEach(() => {
  mocks.plans = [];
  mocks.createEnergyPlan.mockClear();
  mocks.patchEnergyPlan.mockClear();
  mocks.deleteEnergyPlan.mockClear();
});

describe("EnergyPlanPanel", () => {
  it("invite à définir un objectif et rappelle qu'aucune coupure n'est automatique", () => {
    render(<EnergyPlanPanel token="jeton" />);
    expect(screen.getByText("Objectif de kWh")).toBeInTheDocument();
    expect(screen.getByText("Aucun objectif défini")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /Définir l'objectif/ })
    ).toBeInTheDocument();
    expect(
      screen.getByText(/ne coupe jamais l'alimentation/)
    ).toBeInTheDocument();
  });

  it("affiche le suivi réel de chaque objectif (journée et plage horaire)", () => {
    mocks.plans = [dailyPlan, windowPlan];
    render(<EnergyPlanPanel token="jeton" />);
    expect(screen.getByText("10,00 kWh pour aujourd'hui")).toBeInTheDocument();
    expect(screen.getByText("2,00 kWh de 18:00 à 22:00")).toBeInTheDocument();
    expect(screen.getByText("En cours")).toBeInTheDocument();
    expect(screen.getByText("Objectif proche")).toBeInTheDocument();
    expect(screen.getByText("6,40 kWh consommés")).toBeInTheDocument();
    expect(
      screen.getByText("Objectif presque atteint : 1.80 kWh sur 2 kWh de 18:00 à 22:00, il reste 0.20 kWh.")
    ).toBeInTheDocument();
    expect(screen.getByText(/8,90 kWh/)).toBeInTheDocument();
    expect(screen.getByText(/85 % de la plage écoulée/)).toBeInTheDocument();
  });

  it("crée un objectif pour la journée avec le kWh saisi", async () => {
    render(<EnergyPlanPanel token="jeton" />);
    const input = screen.getByLabelText("Énergie voulue (kWh)");
    await userEvent.clear(input);
    await userEvent.type(input, "12");
    submitForm();
    expect(mocks.createEnergyPlan).toHaveBeenCalledWith("jeton", {
      mode: "DAILY",
      target_kwh: 12,
    });
    expect(
      await screen.findByText(/Objectif de 12,00 kWh défini pour aujourd'hui/)
    ).toBeInTheDocument();
  });

  it("crée un objectif sur une plage horaire avec les heures choisies", async () => {
    render(<EnergyPlanPanel token="jeton" />);
    await userEvent.click(
      screen.getByRole("button", { name: "De telle heure à telle heure" })
    );
    const input = screen.getByLabelText("Énergie voulue (kWh)");
    await userEvent.clear(input);
    await userEvent.type(input, "3");
    submitForm();
    expect(mocks.createEnergyPlan).toHaveBeenCalledWith("jeton", {
      mode: "WINDOW",
      target_kwh: 3,
      start_hour: 18,
      end_hour: 22,
    });
    expect(
      await screen.findByText(/Objectif de 3,00 kWh défini de 18:00 à 22:00/)
    ).toBeInTheDocument();
  });

  it("refuse un dépassement d'horaire incohérent", async () => {
    render(<EnergyPlanPanel token="jeton" />);
    await userEvent.click(
      screen.getByRole("button", { name: "De telle heure à telle heure" })
    );
    // La plage par défaut est 18 h → 22 h : on met la borne de début après la fin.
    const from = screen.getAllByRole("combobox")[0];
    await userEvent.selectOptions(from, "23");
    submitForm();
    expect(mocks.createEnergyPlan).not.toHaveBeenCalled();
    expect(
      await screen.findByText(/L'heure de début doit précéder l'heure de fin/)
    ).toBeInTheDocument();
  });

  it("met en pause et supprime un objectif existant", async () => {
    mocks.plans = [dailyPlan];
    render(<EnergyPlanPanel token="jeton" />);
    await userEvent.click(
      screen.getByRole("button", { name: /Mettre en pause/ })
    );
    expect(mocks.patchEnergyPlan).toHaveBeenCalledWith("jeton", 1, {
      is_active: false,
    });
    // Suppression irréversible : un premier clic demande confirmation, rien n'est supprimé.
    await userEvent.click(
      screen.getByRole("button", { name: /Supprimer/ })
    );
    expect(mocks.deleteEnergyPlan).not.toHaveBeenCalled();
    await userEvent.click(
      screen.getByRole("button", { name: /Oui, supprimer/ })
    );
    expect(mocks.deleteEnergyPlan).toHaveBeenCalledWith("jeton", 1);
  });
});
