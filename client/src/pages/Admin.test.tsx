import "@testing-library/jest-dom/vitest";
import React from "react";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import Admin from "./Admin";
import Connexion from "./Connexion";

const overview = {
  totalMeters: 12,
  onlineMeters: 9,
  lowBalanceMeters: 2,
  openAlerts: 3,
  sectors: [{ name: "Goma — Karisimbi", territory: "Goma", online: 9, offline: 3, total: 12 }],
};

const mocks = vi.hoisted(() => ({
  token: null as string | null,
  hint: false,
  loginAdmin: vi.fn(),
  logoutAdmin: vi.fn(),
  refreshAdminSession: vi.fn(),
  getAdminOverview: vi.fn(),
  issueManualToken: vi.fn(),
}));

vi.mock("@/lib/djangoEnergy", () => ({
  getAdminToken: () => mocks.token,
  hasSessionHint: () => mocks.hint,
  loginAdmin: mocks.loginAdmin,
  logoutAdmin: mocks.logoutAdmin,
  refreshAdminSession: mocks.refreshAdminSession,
  getAdminOverview: mocks.getAdminOverview,
  issueManualToken: mocks.issueManualToken,
}));

afterEach(() => {
  cleanup();
  mocks.token = null;
  mocks.hint = false;
  vi.clearAllMocks();
  window.history.replaceState(null, "", "/");
});

describe("connexion « Espace personnel »", () => {
  it("shows the neutral refusal message when the login fails", async () => {
    mocks.loginAdmin.mockRejectedValue(new Error("Identifiants incorrects."));
    window.history.replaceState(null, "", "/connexion?espace=personnel");
    const user = userEvent.setup();
    render(<Connexion />);

    await user.type(screen.getByLabelText("Identifiant"), "chef");
    await user.type(screen.getByLabelText("Mot de passe"), "faux");
    await user.click(screen.getByRole("button", { name: "Se connecter" }));

    expect(await screen.findByText("Identifiants incorrects.")).toBeInTheDocument();
    expect(screen.getByLabelText("Mot de passe")).toHaveValue("");
  });

  it("goes where the SERVER says, keeping the requested admin page", async () => {
    mocks.loginAdmin.mockResolvedValue({ redirect: "/admin", access_token: "admin-token", admin: { username: "chef" } });
    window.history.replaceState(null, "", "/connexion?espace=personnel&suivant=%2Fadmin");
    const user = userEvent.setup();
    render(<Connexion />);

    expect(screen.getByLabelText("Identifiant")).toHaveAttribute("autocomplete", "username");
    expect(screen.getByLabelText("Mot de passe")).toHaveAttribute("autocomplete", "current-password");
    await user.click(screen.getByRole("button", { name: "Afficher le mot de passe" }));
    expect(screen.getByLabelText("Mot de passe")).toHaveAttribute("type", "text");
    await user.type(screen.getByLabelText("Identifiant"), "chef");
    await user.type(screen.getByLabelText("Mot de passe"), "mot-de-passe-solide");
    await user.click(screen.getByRole("button", { name: "Se connecter" }));

    expect(mocks.loginAdmin).toHaveBeenCalledWith("chef", "mot-de-passe-solide", "/admin");
    await waitFor(() => expect(window.location.pathname).toBe("/admin"));
  });
});

describe("admin supervision (route protégée)", () => {
  it("sends an anonymous visitor to the login page, then back to /admin", async () => {
    window.history.replaceState(null, "", "/admin");
    render(<Admin />);
    await waitFor(() => expect(window.location.pathname).toBe("/connexion"));
    expect(window.location.search).toBe("?espace=personnel&suivant=%2Fadmin");
    expect(mocks.refreshAdminSession).not.toHaveBeenCalled();
    expect(mocks.getAdminOverview).not.toHaveBeenCalled();
  });

  it("reopens the session from the HTTP-only cookie after a page reload", async () => {
    mocks.hint = true;
    mocks.refreshAdminSession.mockResolvedValue("admin-token");
    mocks.getAdminOverview.mockResolvedValue(overview);
    window.history.replaceState(null, "", "/admin");
    render(<Admin />);
    expect(await screen.findByText("Supervision administrateur")).toBeInTheDocument();
    expect(mocks.getAdminOverview).toHaveBeenCalledWith("admin-token");
  });

  it("loads the real overview and issues a reseller token", async () => {
    mocks.token = "admin-token";
    mocks.getAdminOverview.mockResolvedValue(overview);
    mocks.issueManualToken.mockResolvedValue({ token: "VSE.abc.def", message: "" });
    const user = userEvent.setup();
    render(<Admin />);

    expect(await screen.findByText("Supervision administrateur")).toBeInTheDocument();
    expect(mocks.getAdminOverview).toHaveBeenCalledWith("admin-token");
    expect(screen.getByText("Alertes ouvertes")).toBeInTheDocument();
    expect(screen.getByText("Goma · 12 compteurs")).toBeInTheDocument();

    await user.type(screen.getByLabelText("Identifiant du compteur"), "VSF-000001");
    await user.click(screen.getByRole("button", { name: "Émettre" }));
    expect(await screen.findByText("VSE.abc.def")).toBeInTheDocument();
    expect(mocks.issueManualToken).toHaveBeenCalledWith("admin-token", "VSF-000001", 10);
  });
});
