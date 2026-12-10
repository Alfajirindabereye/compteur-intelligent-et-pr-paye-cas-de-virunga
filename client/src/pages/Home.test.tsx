import "@testing-library/jest-dom/vitest";
import React from "react";
import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import Home from "./Home";

const dashboard = {
  mode: "DEMO",
  meter: { id: "VSF-000001", signal_strength: 86, device_status: "ONLINE", relay_status: true },
  telemetry: { voltage: 228.3, current: 2.15, power: 490, energy_consumed: 183.2 },
  balance: { kwh: 18.42, cdf: 18420, usd: 6.3 },
  budget: { limit_kwh: 40 },
  estimate_hours: 15.5,
  consumption: [
    { label: "08h", kwh: 1.2 },
    { label: "12h", kwh: 2.1, recharge: "APP_PAIEMENT" },
    { label: "16h", kwh: 1.6 },
  ],
  consumption_daily: [
    { label: "Nuit", kwh: 0.4 },
    { label: "Matin", kwh: 1.2 },
    { label: "Après-midi", kwh: 2.1 },
    { label: "Soirée", kwh: 1.2 },
  ],
  consumption_weekly: [
    { label: "Lundi", kwh: 1.1 },
    { label: "Mardi", kwh: 1.4 },
    { label: "Mercredi", kwh: 0.9 },
    { label: "Jeudi", kwh: 1.6 },
    { label: "Vendredi", kwh: 2.2 },
    { label: "Samedi", kwh: 1.8 },
    { label: "Dimanche", kwh: 1.3 },
  ],
  recharges: [
    { id: "r1", source: "APP_PAIEMENT", energy_kwh: 10, status: "APPLIQUE" },
    { id: "r2", source: "SAISIE_MANUELLE", energy_kwh: 5, status: "APPLIQUE" },
  ],
  relay_command: null,
};

const mocks = vi.hoisted(() => ({
  loginSubscriber: vi.fn().mockResolvedValue({ accessToken: "subscriber-token", subscriber: { firstName: "Amani", lastName: "Kambale", meterId: "VSF-000001", meterCode: "12345678901234567890" } }),
  requestRelayCommand: vi.fn().mockResolvedValue({ id: "6f1c2b9e-0d3a-4f6e-9b1a-2c3d4e5f6a7b", number: 1, status: "PENDING", desired_state: "OFF", created: true }),
  fetchRelayCommands: vi.fn().mockResolvedValue({ commands: [] }),
  refreshSubscriberSession: vi.fn().mockRejectedValue(new Error("Aucune session persistante")),
  registerSubscriber: vi.fn().mockResolvedValue({ accessToken: "subscriber-token", subscriber: { firstName: "Ndabereye", lastName: "Alfajiri", meterId: "VSF-DEMO-ALF-001", meterCode: "16985283225789916672" } }),
  acknowledgeAlert: vi.fn().mockResolvedValue({ acknowledged: true, open_alerts: 0 }),
  logoutSubscriber: vi.fn().mockResolvedValue(undefined),
  extra: {} as Record<string, unknown>,
}));

vi.mock("@/lib/djangoEnergy", () => ({
  ApiError: class ApiError extends Error {},
  clearSubscriberSession: vi.fn(),
  hasSessionHint: vi.fn(() => true),
  getRememberedIdentity: vi.fn(() => null),
  setRememberedIdentity: vi.fn(),
  getProfile: vi.fn().mockResolvedValue({ email: "", phone: "", channels: { email: "not_configured", sms: "not_configured", whatsapp: "not_configured", telegram: "not_configured" } }),
  updateProfile: vi.fn(),
  sendTestNotification: vi.fn(),
  acknowledgeAlert: mocks.acknowledgeAlert,
  logoutSubscriber: mocks.logoutSubscriber,
  refreshSubscriberSession: mocks.refreshSubscriberSession,
  loginSubscriber: mocks.loginSubscriber,
  registerSubscriber: mocks.registerSubscriber,
  requestRelayCommand: mocks.requestRelayCommand,
  fetchRelayCommands: mocks.fetchRelayCommands,
  useDjangoDashboard: () => ({ data: { ...dashboard, ...mocks.extra, relay_command: mocks.extra.relay_command !== undefined ? mocks.extra.relay_command : mocks.requestRelayCommand.mock.calls.length ? { id: "6f1c2b9e-0d3a-4f6e-9b1a-2c3d4e5f6a7b", number: 1, status: "PENDING", desired_state: "OFF" } : null }, isLoading: false, error: null }),
  useDjangoDevices: () => ({ data: null, isLoading: false, error: null }),
  useDjangoConsumption: () => ({ data: null, isLoading: false, error: null }),
  useDjangoEnergyPlans: () => ({
    data: {
      plans: [
        {
          id: 1,
          mode: "DAILY",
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
          status: "EN_COURS",
          message: "6.40 kWh consommés sur 10 kWh aujourd'hui, il reste 3.60 kWh.",
        },
      ],
      max_plans: 10,
      modes: [
        { code: "DAILY", label: "Aujourd'hui" },
        { code: "WINDOW", label: "Plage horaire" },
      ],
    },
    isLoading: false,
    error: null,
  }),
  createEnergyPlan: vi.fn(),
  patchEnergyPlan: vi.fn(),
  deleteEnergyPlan: vi.fn(),
  useLocalNews: () => ({ data: [], isLoading: false, error: null }),
}));

// Connexion abonné (après la création du compte) : nom + prénom + code secret.
async function signIn(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByLabelText("Nom"), "Kambale");
  await user.type(screen.getByLabelText("Prénom"), "Amani");
  await user.type(screen.getByLabelText("Code secret"), "Kiv@2580");
  await user.click(screen.getByRole("button", { name: "Se connecter" }));
}

afterEach(() => {
  cleanup();
  mocks.loginSubscriber.mockClear();
  mocks.registerSubscriber.mockClear();
  mocks.requestRelayCommand.mockClear();
  mocks.fetchRelayCommands.mockClear();
  mocks.refreshSubscriberSession.mockReset();
  mocks.extra = {};
  mocks.acknowledgeAlert.mockClear();
  mocks.refreshSubscriberSession.mockRejectedValue(new Error("Aucune session persistante"));
});

// L'accueil est public : l'abonné entre dans son espace par le bouton « Espace Abonné », qui
// reprend la session gardée (cookie) ou ouvre la connexion.
async function enterSubscriberSpace() {
  await userEvent.setup().click(screen.getAllByRole("button", { name: /Espace Abonné/i })[0]);
}

describe("public and subscriber UI", () => {
  it("opens the public login, validates the code and requests a Django subscriber session", async () => {
    const user = userEvent.setup();
    render(<Home />);

    expect(screen.getByRole("link", { name: "Accueil" })).toBeInTheDocument();
    await user.click(screen.getAllByRole("button", { name: /Espace Abonné/i })[0]);
    await user.click(screen.getByRole("button", { name: "Se connecter" }));
    expect(screen.getByText("Le nom est requis.")).toBeInTheDocument();
    expect(screen.getByText("Saisissez votre code secret.")).toBeInTheDocument();
    // Le champ en erreur est signalé aux technologies d'assistance.
    expect(screen.getByLabelText("Nom")).toHaveAttribute("aria-invalid", "true");

    await signIn(user);

    expect(
      await screen.findByRole("heading", { name: "Tableau de bord" })
    ).toBeInTheDocument();
    expect(mocks.loginSubscriber).toHaveBeenCalledWith({ lastName: "Kambale", firstName: "Amani", secretCode: "Kiv@2580", remember: false });
  });

  it("creates a subscriber account in four steps and enters the dashboard", async () => {
    const user = userEvent.setup();
    render(<Home />);
    await user.click(screen.getAllByRole("button", { name: /Espace Abonné/i })[0]);

    // Onglet « Se connecter » par défaut : le code compteur n'y est plus demandé.
    expect(screen.queryByLabelText("Code du compteur")).not.toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: /Créer mon compte/i }));

    // Étape 1 : compteur + identité (le postnom est facultatif).
    await user.click(screen.getByRole("button", { name: "Continuer" }));
    expect(screen.getByText("Le code compteur doit contenir exactement 20 chiffres.")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Code du compteur"), "16985283225789916672");
    expect(screen.getByLabelText("Code du compteur")).toHaveValue("1698 5283 2257 8991 6672");
    await user.type(screen.getByLabelText("Nom"), "Alfajiri");
    await user.type(screen.getByLabelText("Prénom"), "Ndabereye");
    await user.click(screen.getByRole("button", { name: "Continuer" }));

    // Étape 2 : adresse complète.
    await user.type(screen.getByLabelText("Ville ou territoire"), "Goma");
    await user.type(screen.getByLabelText("Avenue"), "du Lac");
    await user.type(screen.getByLabelText("N° parcelle"), "12");
    await user.click(screen.getByRole("button", { name: "Continuer" }));

    // Étape 3 : deux responsables WhatsApp distincts.
    const phones = screen.getAllByLabelText("Numéro WhatsApp");
    await user.type(phones[0], "0993456789");
    await user.type(phones[1], "0993456789");
    await user.click(screen.getByRole("button", { name: "Continuer" }));
    expect(screen.getByText("Les deux responsables doivent avoir des numéros différents.")).toBeInTheDocument();
    await user.clear(phones[1]);
    await user.type(phones[1], "0970111222");
    await user.click(screen.getByRole("button", { name: "Continuer" }));

    // Étape 4 : code secret de 8 caractères (lettres + chiffres + signe).
    await user.type(screen.getByLabelText("Choisissez votre code secret"), "abcd1234");
    await user.type(screen.getByLabelText("Confirmez le code secret"), "abcd1234");
    await user.click(screen.getByRole("button", { name: "Créer mon compte" }));
    expect(screen.getByText(/ne respecte pas encore toutes les règles/)).toBeInTheDocument();
    expect(mocks.registerSubscriber).not.toHaveBeenCalled();
    await user.clear(screen.getByLabelText("Choisissez votre code secret"));
    await user.clear(screen.getByLabelText("Confirmez le code secret"));
    await user.type(screen.getByLabelText("Choisissez votre code secret"), "Lac#2026");
    await user.type(screen.getByLabelText("Confirmez le code secret"), "Lac#2026");
    await user.click(screen.getByRole("button", { name: "Créer mon compte" }));

    expect(await screen.findByRole("heading", { name: "Tableau de bord" })).toBeInTheDocument();
    expect(mocks.registerSubscriber).toHaveBeenCalledWith({
      meterCode: "16985283225789916672",
      lastName: "Alfajiri",
      middleName: "",
      firstName: "Ndabereye",
      city: "Goma",
      locality: "",
      avenue: "du Lac",
      parcelNumber: "12",
      landmark: "",
      phone: "0993456789",
      responsible1Name: "",
      phone2: "0970111222",
      responsible2Name: "",
      email: "",
      secretCode: "Lac#2026",
      remember: false,
    });
    expect(mocks.loginSubscriber).not.toHaveBeenCalled();
  });

  it("requires confirmation then sends a pending relay command to Django", async () => {
    const user = userEvent.setup();
    render(<Home />);
    await user.click(screen.getAllByRole("button", { name: /Espace Abonné/i })[0]);
    await signIn(user);

    // Panneau « État du compteur » : même libellé que dans le résumé (un seul mot par action).
    await screen.findByRole("region", { name: "Mon compteur" });
    const meterPanel = document.getElementById("panel-compteur")!;
    await user.click(within(meterPanel).getByRole("button", { name: "Couper le courant" }));
    expect(screen.getByText("Couper le courant ?")).toBeInTheDocument();
    // Action dangereuse : confirmation claire, avec une sortie « Annuler ».
    expect(screen.getByRole("button", { name: "Annuler" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Oui, couper le courant" }));
    // Clé d'idempotence jointe : un réessai ne crée pas de seconde commande côté serveur.
    expect(mocks.requestRelayCommand).toHaveBeenCalledWith("subscriber-token", "OFF", expect.stringMatching(/^relais-/));
    expect(await screen.findByText(/Commande en attente/)).toBeInTheDocument();
  });

  it("cuts power straight from the meter summary and shows a refusal inside the dialog", async () => {
    mocks.requestRelayCommand.mockRejectedValueOnce(new Error("Trop de commandes en peu de temps (au plus 6 par heure)"));
    const user = userEvent.setup();
    render(<Home />);
    await user.click(screen.getAllByRole("button", { name: /Espace Abonné/i })[0]);
    await signIn(user);

    const summary = await screen.findByRole("region", { name: "Mon compteur" });
    await user.click(within(summary).getByRole("button", { name: "Couper le courant" }));
    // La confirmation s'ouvre directement (pas de détour par une autre page).
    expect(screen.getByText("Couper le courant ?")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Oui, couper le courant" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Trop de commandes");
  });

  it("refuses to restore power while the credit is empty", async () => {
    mocks.extra = {
      meter: { ...dashboard.meter, relay_status: false, relay_desired: false, relay_reason: "SOLDE_EPUISE" },
      balance: { kwh: 0, cdf: 0, usd: 0 },
    };
    const user = userEvent.setup();
    render(<Home />);
    await user.click(screen.getAllByRole("button", { name: /Espace Abonné/i })[0]);
    await signIn(user);

    const summary = await screen.findByRole("region", { name: "Mon compteur" });
    expect(summary).toHaveTextContent("le crédit est épuisé");
    expect(within(summary).getByRole("button", { name: "Rétablir le courant" })).toBeDisabled();
    expect(mocks.requestRelayCommand).not.toHaveBeenCalled();
  });

  it("shows the measured state until the meter executes a cut", async () => {
    // Coupure acceptée par le serveur, le compteur n'a pas encore communiqué.
    mocks.extra = { meter: { ...dashboard.meter, relay_status: true, relay_desired: false, relay_reason: "ISOLEMENT_ABONNE" } };
    const user = userEvent.setup();
    render(<Home />);
    await user.click(screen.getAllByRole("button", { name: /Espace Abonné/i })[0]);
    await signIn(user);

    const summary = await screen.findByRole("region", { name: "Mon compteur" });
    expect(summary).toHaveTextContent("Fourni");
    expect(summary).toHaveTextContent("Coupure en cours");
    // La prochaine demande possible est le rétablissement (sens tiré de l'état voulu).
    expect(within(summary).getByRole("button", { name: "Rétablir le courant" })).toBeEnabled();
  });

  it("restores power while a cut still waits for an offline meter", async () => {
    // Coupure demandée, compteur hors ligne : la commande reste « en attente ». Le bouton ne doit
    // pas rester bloqué : « Rétablir » envoie la demande inverse, qui remplace la coupure.
    mocks.extra = {
      meter: { ...dashboard.meter, device_status: "OFFLINE", relay_status: true, relay_desired: false, relay_reason: "ISOLEMENT_ABONNE" },
      relay_command: { id: "6f1c2b9e-0d3a-4f6e-9b1a-2c3d4e5f6a7b", number: 1, status: "PENDING", desired_state: "OFF" },
    };
    const user = userEvent.setup();
    render(<Home />);
    await user.click(screen.getAllByRole("button", { name: /Espace Abonné/i })[0]);
    await signIn(user);

    const summary = await screen.findByRole("region", { name: "Mon compteur" });
    const restore = within(summary).getByRole("button", { name: "Rétablir le courant" });
    expect(restore).toBeEnabled();
    await user.click(restore);
    expect(screen.getByText(/hors ligne : la demande lui sera transmise/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Oui, rétablir le courant" }));
    expect(mocks.requestRelayCommand).toHaveBeenCalledWith("subscriber-token", "ON", expect.stringMatching(/^relais-/));
  });

  it("renders the daily consumption and recharge-origin donuts with totals", async () => {
    const user = userEvent.setup();
    render(<Home />);
    await user.click(screen.getAllByRole("button", { name: /Espace Abonné/i })[0]);
    await signIn(user);

    expect(await screen.findByText("Consommation journalière")).toBeInTheDocument();
    expect(screen.getByText("Origine de vos recharges")).toBeInTheDocument();
    // Totaux au centre : 4,9 kWh consommés sur 24 h, 15 kWh rechargés (10 en ligne + 5 revendeur).
    expect(screen.getAllByText(/4,9.*kWh/).length).toBeGreaterThan(0);
    expect(screen.getByText("Revendeur agréé")).toBeInTheDocument();
    // Mention démo visible sur les cartes (badge sobre du design system)
    expect(screen.getAllByText("Données démo").length).toBeGreaterThanOrEqual(2);
    // Deux camemberts SVG rendus, chacun avec son propre libellé accessible
    // (le doublon « Répartition de la consommation » a été supprimé).
    expect(
      screen.getByRole("img", { name: /^Consommation journalière :/ })
    ).toBeInTheDocument();
    expect(
      screen.getByRole("img", { name: /^Origine de vos recharges : Paiement en ligne 10.*Revendeur agréé 5/ })
    ).toBeInTheDocument();
  });

  it("keeps the public home page for everyone, even with a saved session", async () => {
    mocks.refreshSubscriberSession.mockResolvedValue({ accessToken: "refreshed-token", subscriber: { firstName: "Amani", lastName: "Kambale", meterId: "VSF-000001" }, remember: true });
    render(<Home />);
    // Aucune entrée automatique, aucune donnée d'abonné sur l'accueil.
    expect(await screen.findByText("Choisissez votre espace")).toBeInTheDocument();
    expect(mocks.refreshSubscriberSession).not.toHaveBeenCalled();
    expect(screen.queryByRole("region", { name: "Mon compteur" })).not.toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/kWh/);
  });

  it("reopens the subscriber dashboard from the persistent session cookie", async () => {
    mocks.refreshSubscriberSession.mockResolvedValue({ accessToken: "refreshed-token", subscriber: { firstName: "Amani", lastName: "Kambale", meterId: "VSF-000001" }, remember: true });
    render(<Home />);
    await enterSubscriberSpace();

    expect(
      await screen.findByRole("heading", { name: "Tableau de bord" })
    ).toBeInTheDocument();
    // Le header affiche la page courante et le profil de l'abonné connecté.
    expect(screen.getByText("Amani Kambale")).toBeInTheDocument();
    expect(mocks.loginSubscriber).not.toHaveBeenCalled();
  });

  it("asks for the code again when the session was opened without « Se souvenir de moi »", async () => {
    mocks.refreshSubscriberSession.mockResolvedValue({ accessToken: "refreshed-token", subscriber: { firstName: "Amani", lastName: "Kambale", meterId: "VSF-000001" }, remember: false });
    render(<Home />);
    await enterSubscriberSpace();
    expect(mocks.logoutSubscriber).toHaveBeenCalled();
    expect(screen.queryByRole("heading", { name: "Tableau de bord" })).not.toBeInTheDocument();
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("shows today's estimated cost from consumption, not the remaining balance", async () => {
    mocks.refreshSubscriberSession.mockResolvedValue({ accessToken: "refreshed-token", subscriber: { firstName: "Amani", lastName: "Kambale", meterId: "VSF-000001" }, remember: true });
    render(<Home />);
    await enterSubscriberSpace();

    const label = await screen.findByText("Coût du jour");
    // 4,9 kWh consommés × (18 420 FC / 18,42 kWh = 1 000 FC/kWh) = 4 900 FC — et non le solde
    expect(label.closest("div")?.parentElement).toHaveTextContent(/4\s900\s*FC/);
  });

  it("shows the degressive credit level and acknowledges an alert through Django", async () => {
    mocks.refreshSubscriberSession.mockResolvedValue({ accessToken: "refreshed-token", subscriber: { firstName: "Amani", lastName: "Kambale", meterId: "VSF-000001" }, remember: true });
    mocks.extra = {
      credit: { percent: 4.2, reference_kwh: 20, threshold: 5, thresholds: [15, 10, 5, 3, 1] },
      alerts: [{ id: 7, kind: "CREDIT_SEUIL_5", severity: "CRITICAL", message: "Crédit à 4 % (seuil 5 %)." }],
    };
    const user = userEvent.setup();
    render(<Home />);
    await enterSubscriberSpace();

    const level = await screen.findByRole("status", { name: "Niveau de crédit" });
    expect(level).toHaveTextContent("4,2 %");
    expect(level).toHaveTextContent("Seuil 5 % franchi");
    expect(screen.getByText("Crédit à 4 % (seuil 5 %).")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Marquer lue" }));
    expect(mocks.acknowledgeAlert).toHaveBeenCalledWith("refreshed-token", 7);
  });

  it("leaves no dashboard button without an action", async () => {
    mocks.refreshSubscriberSession.mockResolvedValue({ accessToken: "refreshed-token", subscriber: { firstName: "Amani", lastName: "Kambale", meterId: "VSF-000001" }, remember: true });
    render(<Home />);
    await enterSubscriberSpace();
    await screen.findByRole("heading", { name: "Tableau de bord" });

    // React attache le gestionnaire dans les props internes du nœud DOM.
    // Les déclencheurs Radix (menu déroulant des notifications et du profil)
    // écoutent les événements pointeur/clavier plutôt que « onClick ».
    const HANDLERS = [
      "onClick",
      "onPointerDown",
      "onMouseDown",
      "onKeyDown",
      "onSelect",
    ];
    const dead = screen.getAllByRole("button").filter(button => {
      const propsKey = Object.keys(button).find(key => key.startsWith("__reactProps$"));
      const props = propsKey ? (button as unknown as Record<string, Record<string, unknown>>)[propsKey] : {};
      const handled = HANDLERS.some(name => Boolean(props?.[name]));
      return !handled && props?.type !== "submit";
    });
    expect(dead.map(button => button.textContent)).toEqual([]);
  });

  it("lists every relay command with its status and its operations", async () => {
    mocks.fetchRelayCommands.mockResolvedValue({
      commands: [{
        id: "6f1c2b9e-0d3a-4f6e-9b1a-2c3d4e5f6a7b", number: 1, desired_state: "OFF", status: "APPLIED", created_at: "2026-12-05T10:00:00Z",
        events: [
          { status: "CREATED", at: "2026-12-05T10:00:00Z", detail: "Demande de coupure enregistrée." },
          { status: "SENT", at: "2026-12-05T10:00:05Z", detail: "Transmise au compteur." },
          { status: "APPLIED", at: "2026-12-05T10:00:10Z", detail: "Exécution accusée par le compteur." },
        ],
      }],
    });
    const user = userEvent.setup();
    render(<Home />);
    await user.click(screen.getAllByRole("button", { name: /Espace Abonné/i })[0]);
    await signIn(user);
    await user.click(await screen.findByRole("button", { name: "Historique des commandes" }));
    expect(mocks.fetchRelayCommands).toHaveBeenCalledWith("subscriber-token");
    // Statut de la commande (badge) et opération d'exécution dans son historique.
    expect(await screen.findAllByText("Exécutée")).toHaveLength(2);
    expect(screen.getByText("Transmise au compteur.")).toBeInTheDocument();
    expect(screen.getByText(/6f1c2b9e-0d3a-4f6e-9b1a-2c3d4e5f6a7b/)).toBeInTheDocument();
  });

  it("tells the subscriber when the last command expired", async () => {
    mocks.extra = { last_relay_command: { id: "6f1c2b9e-0d3a-4f6e-9b1a-2c3d4e5f6a7b", number: 1, desired_state: "OFF", status: "EXPIRED" } };
    const user = userEvent.setup();
    render(<Home />);
    await user.click(screen.getAllByRole("button", { name: /Espace Abonné/i })[0]);
    await signIn(user);
    expect(await screen.findByText(/dernière demande a expiré/)).toBeInTheDocument();
    // Pas de commande en cours : l'abonné peut la renouveler.
    const meterPanel = document.getElementById("panel-compteur")!;
    expect(within(meterPanel).getByRole("button", { name: "Couper le courant" })).toBeEnabled();
  });

  it("presents the public landing page without empty sections", () => {
    render(<Home />);

    expect(screen.getByRole("heading", { level: 1, name: "L’énergie qui éclaire le quotidien." })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Trois étapes, et votre compteur tient dans votre poche." })).toBeInTheDocument();
    expect(screen.getAllByRole("listitem").some(item => item.textContent?.includes("Visa · Mastercard"))).toBe(true);
    // Aucune actualité publiée : ni rubrique vide, ni lien vers elle.
    expect(screen.queryByText(/Aucune actualité locale/)).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Actualités" })).not.toBeInTheDocument();
    // Chaque appel « Devenir revendeur » mène à l'inscription de l'espace revendeur.
    const reseller = screen.getAllByRole("link", { name: /Devenir revendeur/ });
    expect(reseller.length).toBeGreaterThan(0);
    reseller.forEach(link => expect(link).toHaveAttribute("href", "/revendeur#inscription"));
    // Espace revendeur : bouton de connexion en haut (en-tête) ET en pied de page.
    const header = screen.getByRole("banner");
    expect(within(header).getByRole("link", { name: "Espace revendeur" })).toHaveAttribute("href", "/revendeur");
    const footer = screen.getByRole("contentinfo");
    expect(within(footer).getByText("Espace professionnel")).toBeInTheDocument();
    expect(within(footer).getByRole("link", { name: "Espace revendeur" })).toHaveAttribute("href", "/revendeur");
    // Aucun lien vers l'administration sur le site public.
    const hrefs = screen.getAllByRole("link").map(link => link.getAttribute("href") ?? "");
    expect(hrefs.some(href => /admin|gestion/i.test(href))).toBe(false);
  });

  it("opens the dashboard on the meter summary and explains a power cut", async () => {
    mocks.refreshSubscriberSession.mockResolvedValue({ accessToken: "refreshed-token", subscriber: { firstName: "Amani", lastName: "Kambale", meterId: "VSF-000001" }, remember: true });
    mocks.extra = { meter: { ...dashboard.meter, relay_status: false, relay_desired: false, relay_reason: "ISOLEMENT_ABONNE" } };
    render(<Home />);
    await enterSubscriberSpace();

    const summary = await screen.findByRole("region", { name: "Mon compteur" });
    expect(summary).toHaveTextContent("Solde disponible");
    expect(summary).toHaveTextContent(/18,42\s*kWh/);
    expect(summary).toHaveTextContent("Coupé");
    // Solde restant : la coupure vient de l'abonné, pas d'un crédit épuisé.
    expect(summary).toHaveTextContent("Courant coupé à votre demande");
    expect(within(summary).getByRole("button", { name: "Rétablir le courant" })).toBeInTheDocument();
  });
});
