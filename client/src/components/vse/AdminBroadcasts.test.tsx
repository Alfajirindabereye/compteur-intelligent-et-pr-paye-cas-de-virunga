import "@testing-library/jest-dom/vitest";
import React from "react";
import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

const draft = {
  id: 3, kind: "COUPURE", kind_label: "Coupure programmée", sector_id: 1, sector: "Goma — Himbi",
  title: "Coupure programmée — Goma — Himbi", body: "Chers abonnés de Goma — Himbi,\nune coupure programmée est prévue.",
  raw_input: "Remplacement du transformateur", starts_at: null, ends_at: null, status: "DRAFT",
  drafted_by_engine: "modele", created_by: "admin", created_at: "2026-12-01T10:00:00Z", published_by: "", published_at: null,
};

const mocks = vi.hoisted(() => ({
  getBroadcasts: vi.fn(),
  draftBroadcast: vi.fn(),
  editBroadcast: vi.fn(),
  broadcastAction: vi.fn(),
  deleteBroadcast: vi.fn(),
}));
vi.mock("@/lib/broadcastApi", async importOriginal => ({
  ...(await importOriginal<typeof import("@/lib/broadcastApi")>()),
  ...mocks,
}));

import { AdminBroadcasts } from "./AdminBroadcasts";

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("AdminBroadcasts", () => {
  it("drafts a notice with the AI agent, lets the admin correct it, then publishes", async () => {
    mocks.getBroadcasts.mockResolvedValue({ broadcasts: [], sectors: [{ id: 1, name: "Goma — Himbi", territory: "Goma" }] });
    mocks.draftBroadcast.mockResolvedValue(draft);
    mocks.editBroadcast.mockResolvedValue({ ...draft, body: draft.body + " Merci." });
    mocks.broadcastAction.mockResolvedValue({ ...draft, body: draft.body + " Merci.", status: "PUBLISHED", published_by: "admin", published_at: "2026-12-01T10:05:00Z" });
    const user = userEvent.setup();
    render(<AdminBroadcasts token="admin-token" />);

    const button = await screen.findByRole("button", { name: /Rédiger l'avis/ });
    expect(button).toBeDisabled();
    await user.selectOptions(screen.getByLabelText("Secteur concerné"), "1");
    await user.type(screen.getByLabelText("Information brute"), "Remplacement du transformateur");
    await user.click(button);
    expect(mocks.draftBroadcast).toHaveBeenCalledWith("admin-token", expect.objectContaining({ kind: "COUPURE", sectorId: 1, rawInput: "Remplacement du transformateur" }));

    // Le brouillon est éditable et signale le moteur de rédaction utilisé.
    expect(await screen.findByText("Brouillon — à valider")).toBeInTheDocument();
    expect(screen.getByText(/modèle de rédaction local/)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Texte de l'avis"), " Merci.");
    await user.click(screen.getByRole("button", { name: "Valider et publier" }));
    expect(mocks.editBroadcast).toHaveBeenCalledWith("admin-token", 3, expect.objectContaining({ body: draft.body + " Merci." }));
    expect(mocks.broadcastAction).toHaveBeenCalledWith("admin-token", 3, "publish");
    expect(await screen.findByText("Publié")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Archiver" })).toBeInTheDocument();
  });
});
