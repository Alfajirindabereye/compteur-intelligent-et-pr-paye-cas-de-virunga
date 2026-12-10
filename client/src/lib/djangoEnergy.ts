import { useEffect, useRef, useState } from "react";
import { newIdempotencyKey } from "@/lib/relayCommands";

// Jetons d'accès : en MÉMOIRE de la page seulement (jamais localStorage ni sessionStorage,
// lisibles par un script injecté). Une page rechargée en redemande un au serveur grâce au
// cookie HTTP-only de session (vse_refresh, vse_admin_refresh).
let subscriberAccessToken: string | null = null;
let adminAccessToken: string | null = null;

// Nettoyage des versions précédentes, qui rangeaient le jeton dans sessionStorage.
try {
  for (const key of ["virunga-subscriber-token", "virunga-admin-token", "virunga-reseller-token", "vse-cookie"])
    sessionStorage.removeItem(key);
  localStorage.removeItem("vse-user-info");
} catch {
  // Stockage indisponible : rien à nettoyer.
}

export type DjangoSnapshot = {
  mode: "DEMO" | "PERSISTED";
  meter: {
    id: string;
    location: string;
    sector: string;
    device_status: string;
    /** État RÉEL du relais, mesuré par le compteur (dernière mesure). */
    relay_status: boolean;
    /** État VOULU par le serveur (le compteur s'y aligne à sa prochaine communication). */
    relay_desired?: boolean;
    /** Raison d'une coupure voulue : crédit épuisé ou demande de l'abonné. */
    relay_reason?: "SOLDE_EPUISE" | "ISOLEMENT_ABONNE" | null;
    signal_strength: number;
    firmware_version: string;
  };
  telemetry: {
    voltage: number;
    current: number;
    power: number;
    energy_consumed: number;
  };
  balance: { kwh: number; cdf: number; usd: number };
  cdf_per_usd?: number;
  tariff?: { cdf_per_kwh: number; usd_per_kwh: number };
  estimate_hours: number;
  consumption: Array<{
    label: string;
    date?: string;
    kwh: number;
    recharge?: "APP_PAIEMENT" | "SAISIE_MANUELLE";
    /** Heure sans relevé : aucune courbe. */
    no_data?: boolean;
    /** Relevés manquants : énergie mesurée entre deux relevés, répartie (index estimé). */
    estimated?: boolean;
  }>;
  consumption_daily: Array<{ label: string; kwh: number }> | null;
  consumption_weekly: Array<{
    label: string;
    date?: string;
    kwh: number;
  }> | null;
  broadcasts?: Array<{
    id: number;
    kind: "COUPURE" | "MAINTENANCE" | "INFORMATION";
    title: string;
    body: string;
    starts_at: string | null;
    ends_at: string | null;
    published_at: string | null;
    sector: string | null;
  }>;
  credit?: {
    percent: number | null;
    reference_kwh: number;
    threshold: number | null;
    thresholds: number[];
  };
  notifications?: Record<NotificationChannel, ChannelState>;
  alerts: Array<{
    id?: number;
    kind: string;
    severity: string;
    message: string;
    created_at?: string;
  }> | null;
  last_telemetry_at: string | null;
  budget: { used_kwh: number; limit_kwh: number };
  energy_plans?: EnergyPlanState[];
  recharges: Array<{
    id: string;
    source: "APP_PAIEMENT" | "SAISIE_MANUELLE";
    energy_kwh: number;
    status?: string;
    applied_at?: string | null;
    synced_at?: string;
    /** Montant choisi par l'abonné et sa devise (paiement en ligne seulement). */
    amount?: number | null;
    currency?: "CDF" | "USD" | null;
    /** Montant confirmé par le prestataire. */
    paid_amount?: number | null;
    paid_currency?: "CDF" | "USD" | null;
  }>;
  /** Commande de relais en cours (en attente, envoyée ou reçue). */
  relay_command?: RelayCommandInfo | null;
  /** Dernière commande, quel que soit son statut (échouée ou expirée comprises). */
  last_relay_command?: RelayCommandInfo | null;
};

/** Cycle de vie d'une commande de relais (Django : energy/relay_commands.py). */
export type RelayCommandStatus =
  | "PENDING"
  | "SENT"
  | "RECEIVED"
  | "APPLIED"
  | "FAILED"
  | "EXPIRED"
  | "SUPERSEDED";

export type RelayCommandEventInfo = {
  status: RelayCommandStatus | "CREATED";
  at: string;
  detail: string;
};

export type RelayCommandInfo = {
  /** Identifiant unique (UUID) transmis au compteur. */
  id: string;
  number: number;
  desired_state: "ON" | "OFF";
  status: RelayCommandStatus;
  requested_by?: string;
  created_at?: string;
  expires_at?: string | null;
  sent_at?: string | null;
  delivery_count?: number;
  received_at?: string | null;
  executed_at?: string | null;
  events?: RelayCommandEventInfo[];
};

export type NotificationChannel = "email" | "sms" | "whatsapp" | "telegram";
export type ChannelState = "ready" | "no_contact" | "not_configured";

/**
 * Programme d'énergie : objectif de kWh défini par l'abonné
 * (« aujourd'hui 10 kWh » ou « de 18 h à 22 h, 2 kWh »).
 * Le suivi (consommé, reste, état) est calculé par le serveur à partir des
 * télémétries réelles — le front n'invente aucune valeur.
 */
export type EnergyPlanMode = "DAILY" | "WINDOW";

export type EnergyPlanState = {
  id: number;
  mode: EnergyPlanMode;
  target_kwh: number;
  warning_percentage: number;
  start_hour: number | null;
  end_hour: number | null;
  is_active: boolean;
  period_label: string;
  period_start: string;
  period_end: string;
  consumed_kwh: number;
  remaining_kwh: number;
  percent: number;
  exceeded: boolean;
  near_limit: boolean;
  elapsed_percent: number | null;
  projection_kwh: number | null;
  status:
    | "DEPASSE"
    | "PROCHE"
    | "EN_COURS"
    | "A_VENIR"
    | "TERMINE"
    | "INACTIF";
  message: string;
};

export type EnergyPlanSnapshot = {
  plans: EnergyPlanState[];
  max_plans: number;
  modes: Array<{ code: EnergyPlanMode; label: string }>;
};

export type EnergyPlanInput = {
  mode: EnergyPlanMode;
  target_kwh: number;
  start_hour?: number | null;
  end_hour?: number | null;
  warning_percentage?: number;
};

// Connexion (après la création du compte) : nom + prénom + code secret.
export type SubscriberLogin = {
  lastName: string;
  firstName: string;
  secretCode: string;
  remember: boolean;
};

// Création du compte (première fois) : le code compteur à 20 chiffres prouve la
// possession du compteur ; il n'est plus demandé ensuite.
export type SubscriberRegistration = {
  meterCode: string;
  lastName: string;
  middleName?: string;
  firstName: string;
  city: string;
  locality?: string;
  avenue: string;
  parcelNumber: string;
  landmark?: string;
  phone: string;
  responsible1Name?: string;
  phone2: string;
  responsible2Name?: string;
  email?: string;
  secretCode: string;
  remember: boolean;
};

export type SubscriberSession = {
  accessToken: string;
  subscriber: {
    firstName: string;
    lastName: string;
    meterId: string;
    meterCode: string;
  };
  /** « Se souvenir de moi » coché à la connexion (renvoyé par le serveur). */
  remember?: boolean;
};

// --- Identité mémorisée sur l'appareil (« Rester connecté ») ---
// Seuls le nom et le prénom sont gardés (jamais le code secret) : à la visite
// suivante, l'abonné n'a plus qu'à saisir son code.
export type RememberedIdentity = { lastName: string; firstName: string };

export function getRememberedIdentity(
  key: "subscriber" | "reseller"
): RememberedIdentity | null {
  try {
    const raw = localStorage.getItem(`vse-remembered-${key}`);
    if (!raw) return null;
    const value = JSON.parse(raw) as Partial<RememberedIdentity>;
    return value.lastName && value.firstName
      ? { lastName: value.lastName, firstName: value.firstName }
      : null;
  } catch {
    return null;
  }
}

export function setRememberedIdentity(
  key: "subscriber" | "reseller",
  identity: RememberedIdentity | null
) {
  try {
    if (identity)
      localStorage.setItem(`vse-remembered-${key}`, JSON.stringify(identity));
    else localStorage.removeItem(`vse-remembered-${key}`);
  } catch {
    // Stockage indisponible (navigation privée) : la connexion reste possible.
  }
}

// Indice « une session a été ouverte sur ce navigateur » (aucun secret : le jeton reste
// dans le cookie HTTP-only). Sans lui, la reconnexion automatique n'est pas tentée : un
// visiteur qui ne s'est jamais connecté ne déclenche plus de requête 401 à chaque visite.
export function hasSessionHint(key: "subscriber" | "reseller" | "admin"): boolean {
  try {
    return localStorage.getItem(`vse-session-${key}`) === "1";
  } catch {
    return true; // stockage indisponible : on tente la reconnexion comme avant
  }
}

export function setSessionHint(key: "subscriber" | "reseller" | "admin", active: boolean) {
  try {
    if (active) localStorage.setItem(`vse-session-${key}`, "1");
    else localStorage.removeItem(`vse-session-${key}`);
  } catch {
    // Navigation privée : sans effet.
  }
}

export type LocalNews = {
  id: number;
  title: string;
  summary: string;
  category: string;
  territory: string;
  image_url: string;
  source_url: string;
  published_at: string | null;
};

const DEMO_SNAPSHOT: DjangoSnapshot = {
  mode: "DEMO",
  meter: {
    id: "VSF-000001",
    location: "Quartier Himbi",
    sector: "Goma — Karisimbi",
    device_status: "ONLINE",
    relay_status: true,
    signal_strength: 86,
    firmware_version: "v2.4.1",
  },
  telemetry: {
    voltage: 220.4,
    current: 2.31,
    power: 508.2,
    energy_consumed: 0.084,
  },
  balance: { kwh: 18.42, cdf: 46050, usd: 18.42 },
  estimate_hours: 82.4,
  consumption: [
    { label: "06:00", kwh: 0.42 },
    { label: "09:00", kwh: 0.86 },
    { label: "12:00", kwh: 0.68 },
    { label: "15:00", kwh: 0.92, recharge: "APP_PAIEMENT" },
    { label: "18:00", kwh: 1.32 },
    { label: "21:00", kwh: 1.74, recharge: "SAISIE_MANUELLE" },
    { label: "00:00", kwh: 1.05 },
  ],
  consumption_daily: [
    { label: "Nuit", kwh: 1.05 },
    { label: "Matin", kwh: 1.94 },
    { label: "Après-midi", kwh: 2.6 },
    { label: "Soirée", kwh: 0.15 },
  ],
  consumption_weekly: [
    { label: "Lundi", kwh: 4.2, date: "2026-08-18" },
    { label: "Mardi", kwh: 3.8, date: "2026-08-19" },
    { label: "Mercredi", kwh: 4.5, date: "2026-08-20" },
    { label: "Jeudi", kwh: 3.2, date: "2026-08-21" },
    { label: "Vendredi", kwh: 4.9, date: "2026-08-22" },
    { label: "Samedi", kwh: 5.4, date: "2026-08-23" },
    { label: "Dimanche", kwh: 4.4, date: "2026-08-24" },
  ],
  alerts: [
    {
      kind: "SOLDE_BAS",
      severity: "WARNING",
      message: "Solde bas : 18.42 kWh restants.",
      created_at: "2026-08-24T10:20:00Z",
    },
  ],
  last_telemetry_at: "2026-08-24T10:24:26Z",
  budget: { used_kwh: 12.8, limit_kwh: 40 },
  energy_plans: [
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
    {
      id: 2,
      mode: "WINDOW",
      target_kwh: 2,
      warning_percentage: 80,
      start_hour: 18,
      end_hour: 22,
      is_active: true,
      period_label: "de 18:00 à 22:00",
      period_start: "",
      period_end: "",
      consumed_kwh: 1.8,
      remaining_kwh: 0.2,
      percent: 90,
      exceeded: false,
      near_limit: true,
      elapsed_percent: 85,
      projection_kwh: 2.1,
      status: "PROCHE",
      message:
        "Objectif presque atteint : 1.80 kWh sur 2 kWh de 18:00 à 22:00, il reste 0.20 kWh.",
    },
  ],
  recharges: [
    { id: "demo-app", source: "APP_PAIEMENT", energy_kwh: 10 },
    { id: "demo-manual", source: "SAISIE_MANUELLE", energy_kwh: 5 },
  ],
};

function authHeaders(accessToken?: string): Record<string, string> {
  return accessToken ? { Authorization: `Bearer ${accessToken}` } : {};
}

// Erreur d'API exploitable par l'interface : statut HTTP, code métier
// (secret_invalid, secret_locked, secret_not_set…), essais restants, délai de blocage et
// erreurs par champ renvoyées par DRF ({"pin": ["…"]}).
export class ApiError extends Error {
  status: number;
  code?: string;
  remainingAttempts?: number;
  retryAfter?: number;
  fieldErrors: Record<string, string>;

  constructor(
    message: string,
    status: number,
    body: Record<string, unknown> = {}
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = typeof body.code === "string" ? body.code : undefined;
    this.remainingAttempts =
      typeof body.remaining_attempts === "number"
        ? body.remaining_attempts
        : undefined;
    this.retryAfter =
      typeof body.retry_after === "number" ? body.retry_after : undefined;
    this.fieldErrors = {};
    for (const [key, value] of Object.entries(body)) {
      if (Array.isArray(value) && typeof value[0] === "string")
        this.fieldErrors[key] = value[0];
    }
  }
}

export async function parseJson<T>(response: Response): Promise<T> {
  const content = (await response.json().catch(() => ({}))) as T &
    Record<string, unknown> & { detail?: string };
  if (!response.ok) {
    const fieldErrors = new ApiError("", response.status, content).fieldErrors;
    const firstField =
      fieldErrors.non_field_errors ?? Object.values(fieldErrors)[0];
    // Django répond toujours en JSON avec « detail ». Une erreur 502-504 ou 520-530 sans JSON
    // vient du proxy ou du tunnel (Cloudflare 530 : tunnel injoignable), pas de Django.
    const gatewayError =
      [502, 503, 504].includes(response.status) ||
      (response.status >= 520 && response.status <= 530);
    const message =
      (typeof content.detail === "string" && content.detail) ||
      firstField ||
      (response.status === 429
        ? "Trop de tentatives : patientez une minute avant de réessayer."
        : gatewayError
          ? `Serveur injoignable (passerelle ou tunnel, HTTP ${response.status}) : réessayez dans un instant.`
          : "Le serveur Django a refusé la requête.");
    throw new ApiError(message, response.status, content);
  }
  return content;
}

type AuthResponse = {
  access_token?: string;
  remember?: boolean;
  subscriber?: {
    first_name?: string;
    last_name?: string;
    meter_id?: string;
    meter_code?: string;
  };
};

// Lecture défensive de la réponse d'authentification : un corps inattendu (proxy,
// ancienne version du serveur…) produit un message clair plutôt qu'un
// « Cannot read properties of undefined (reading 'first_name') ».
function toSession(
  data: AuthResponse | null | undefined,
  fallback?: { firstName?: string; lastName?: string }
): SubscriberSession {
  if (!data?.access_token)
    throw new Error("Réponse de connexion incomplète : jeton d'accès absent.");
  const session: SubscriberSession = {
    accessToken: data.access_token,
    subscriber: {
      firstName: data.subscriber?.first_name ?? fallback?.firstName ?? "",
      lastName: data.subscriber?.last_name ?? fallback?.lastName ?? "",
      meterId: data.subscriber?.meter_id ?? "",
      meterCode: data.subscriber?.meter_code ?? "",
    },
    remember: data.remember === true,
  };
  subscriberAccessToken = session.accessToken;
  setSessionHint("subscriber", true);
  return session;
}

export async function loginSubscriber(
  input: SubscriberLogin
): Promise<SubscriberSession> {
  const response = await fetch("/api/auth/subscriber/login/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify({
      last_name: input.lastName,
      first_name: input.firstName,
      secret_code: input.secretCode,
      remember: input.remember,
    }),
  });
  const session = toSession(await parseJson<AuthResponse>(response));
  setRememberedIdentity(
    "subscriber",
    input.remember
      ? { lastName: input.lastName, firstName: input.firstName }
      : null
  );
  return session;
}

// Inscription à l'espace abonné : le code compteur à 20 chiffres est FOURNI par
// Virunga (aucun compteur n'est créé ici). L'e-mail et le numéro WhatsApp saisis
// deviennent les destinataires des alertes automatiques de seuil de crédit.
export async function registerSubscriber(
  input: SubscriberRegistration
): Promise<SubscriberSession> {
  const body = {
    meter_code: input.meterCode,
    last_name: input.lastName,
    middle_name: input.middleName ?? "",
    first_name: input.firstName,
    city: input.city,
    locality: input.locality ?? "",
    avenue: input.avenue,
    parcel_number: input.parcelNumber,
    landmark: input.landmark ?? "",
    phone: input.phone,
    responsible_1_name: input.responsible1Name ?? "",
    phone_2: input.phone2,
    responsible_2_name: input.responsible2Name ?? "",
    email: input.email ?? "",
    secret_code: input.secretCode,
    remember: input.remember,
  };
  const response = await fetch("/api/auth/subscriber/register/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify(body),
  });
  const session = toSession(await parseJson<AuthResponse>(response), {
    firstName: input.firstName,
    lastName: input.lastName,
  });
  setRememberedIdentity(
    "subscriber",
    input.remember
      ? { lastName: input.lastName, firstName: input.firstName }
      : null
  );
  return session;
}

// Reconnexion automatique : le cookie persistant vse_refresh (HTTP-only) permet de
// récupérer un access token sans ressaisir ses identifiants.
export async function refreshSubscriberSession(): Promise<SubscriberSession> {
  const response = await fetch("/api/auth/token/refresh/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify({}),
  });
  try {
    return toSession(await parseJson<AuthResponse>(response));
  } catch (error) {
    setSessionHint("subscriber", false); // cookie expiré ou révoqué
    throw error;
  }
}

let pendingRefresh: Promise<SubscriberSession> | null = null;

// Toute requête abonné passe ici : le jeton le plus récent est envoyé en
// « Authorization: Bearer … » et, s'il a expiré (401), la session est renouvelée
// une fois par le cookie de rafraîchissement avant de rejouer la requête.
async function authorizedFetch(
  accessToken: string | null | undefined,
  url: string,
  init: RequestInit = {}
): Promise<Response> {
  const send = (token: string | null | undefined) =>
    fetch(url, {
      ...init,
      headers: {
        ...(init.headers as Record<string, string> | undefined),
        ...authHeaders(token ?? undefined),
      },
    });
  const response = await send(getSubscriberToken() ?? accessToken);
  if (response.status !== 401) return response;
  try {
    pendingRefresh ??= refreshSubscriberSession().finally(() => {
      pendingRefresh = null;
    });
    const session = await pendingRefresh;
    return await send(session.accessToken);
  } catch {
    return response;
  }
}

export async function logoutSubscriber(): Promise<void> {
  try {
    await fetch("/api/auth/subscriber/logout/", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      credentials: "include",
    });
  } catch {
    // Le cookie est effacé côté serveur ; on nettoie également localement.
  }
  clearSubscriberSession();
}

export function clearSubscriberSession() {
  subscriberAccessToken = null;
  setSessionHint("subscriber", false);
}

export function getSubscriberToken() {
  return subscriberAccessToken;
}

export async function requestRelayCommand(
  accessToken: string,
  desiredState: "ON" | "OFF",
  idempotencyKey: string = newIdempotencyKey()
) {
  const response = await authorizedFetch(accessToken, "/api/relay/commands/", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify({ desired_state: desiredState }),
  });
  return parseJson<RelayCommandInfo & { created: boolean; message: string }>(response);
}

/** Historique des commandes de relais (les plus récentes d'abord, avec leurs opérations). */
export async function fetchRelayCommands(accessToken: string, pageSize = 10) {
  const response = await authorizedFetch(
    accessToken,
    `/api/relay/commands/?page_size=${pageSize}`
  );
  return parseJson<{ commands: RelayCommandInfo[] }>(response);
}

export function useDjangoDashboard(
  accessToken?: string | null,
  allowDemo = false
) {
  const [data, setData] = useState<DjangoSnapshot | null>(
    allowDemo ? DEMO_SNAPSHOT : null
  );
  const [error, setError] = useState<Error | null>(null);
  const [isLoading, setLoading] = useState(!allowDemo);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const loadRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    let active = true;
    if (!accessToken) {
      if (!allowDemo) {
        setError(new Error("Session abonné absente ou expirée."));
        setLoading(false);
      }
      return () => {
        active = false;
      };
    }
    const load = async () => {
      try {
        const response = await authorizedFetch(
          accessToken,
          "/api/dashboard/",
          {}
        );
        const next = await parseJson<DjangoSnapshot>(response);
        if (!active) return;
        setData(next);
        setError(null);
        setUpdatedAt(new Date());
      } catch (cause) {
        if (!active) return;
        setError(
          cause instanceof Error
            ? cause
            : new Error("Dashboard Django indisponible.")
        );
      } finally {
        if (active) setLoading(false);
      }
    };
    loadRef.current = load;
    let lastLoad = 0;
    const loadNow = () => {
      lastLoad = Date.now();
      void load();
    };
    loadNow();
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    // Le jeton d'accès abonne la socket au SEUL groupe de ce compteur : le
    // tableau de bord n'est plus rechargé pour la télémétrie des autres abonnés.
    const socket = new WebSocket(
      `${protocol}//${window.location.host}/ws/telemetry/?token=${encodeURIComponent(getSubscriberToken() ?? accessToken)}`
    );
    // Avant : sondage toutes les 5 s EN PLUS du WebSocket (double chargement).
    // Désormais le WebSocket déclenche la lecture ; le sondage n'est qu'un filet
    // de sécurité (5 s si la socket est fermée, 30 s si elle est ouverte).
    const timer = window.setInterval(() => {
      const live = socket.readyState === WebSocket.OPEN;
      if (!live || Date.now() - lastLoad >= 30000) loadNow();
    }, 5000);
    socket.onmessage = event => {
      try {
        const message = JSON.parse(event.data) as { type?: string };
        if (message.type === "telemetry.refresh") loadNow();
      } catch {
        // Les messages non JSON ne modifient pas l’état du dashboard.
      }
    };
    return () => {
      active = false;
      window.clearInterval(timer);
      socket.close();
    };
  }, [accessToken, allowDemo]);

  const refresh = () => loadRef.current?.();
  return { data, error, isLoading, refresh, updatedAt };
}

export type DjangoDeviceState =
  | "CONNECTE"
  | "HORS_LIGNE"
  | "EN_ATTENTE"
  | "INACTIF"
  | "ERREUR";

export type DjangoDevice = {
  id: string;
  name: string;
  kind: string;
  detail: string;
  state: DjangoDeviceState;
  connection: string;
  last_activity: string | null;
  last_activity_label: string;
  origin: string;
};

export type DevicesSnapshot = {
  meter_id: string;
  count: number;
  online: number;
  devices: DjangoDevice[];
};

export type DjangoConsumptionPoint = {
  label: string;
  date?: string;
  kwh: number;
  recharge?: string;
  no_data?: boolean;
  estimated?: boolean;
};

export type DjangoConsumptionSeries = {
  period: string;
  label: string;
  granularity: "hour" | "day";
  from: string;
  to: string;
  days: number;
  total_kwh: number;
  max_kwh: number;
  points: DjangoConsumptionPoint[];
};

/** Aperçu hors connexion : appareils déduits des champs du compteur de démonstration. */
const DEMO_DEVICES: DevicesSnapshot = {
  meter_id: DEMO_SNAPSHOT.meter.id,
  count: 3,
  online: 3,
  devices: [
    {
      id: DEMO_SNAPSHOT.meter.id,
      name: "Compteur prépayé",
      kind: "Compteur d'énergie",
      detail: DEMO_SNAPSHOT.meter.firmware_version,
      state: "CONNECTE",
      connection: `GSM ${DEMO_SNAPSHOT.meter.signal_strength} % · excellent`,
      last_activity: DEMO_SNAPSHOT.last_telemetry_at ?? null,
      last_activity_label: "il y a 6 s",
      origin: "device_status · signal_gsm · dernière télémétrie",
    },
    {
      id: `${DEMO_SNAPSHOT.meter.id}-GSM`,
      name: "Module de communication",
      kind: "GSM / GPRS",
      detail: `GSM ${DEMO_SNAPSHOT.meter.signal_strength} % · excellent`,
      state: "CONNECTE",
      connection: "Dernière télémétrie il y a 6 s",
      last_activity: DEMO_SNAPSHOT.last_telemetry_at ?? null,
      last_activity_label: "il y a 6 s",
      origin: "fraîcheur de la télémétrie (seuil 2 min) · signal_gsm",
    },
    {
      id: `${DEMO_SNAPSHOT.meter.id}-RELAY`,
      name: "Relais / contacteur",
      kind: "Coupure d'alimentation",
      detail: "Fermé (alimentation active)",
      state: "CONNECTE",
      connection: "Aucune commande enregistrée",
      last_activity: DEMO_SNAPSHOT.last_telemetry_at ?? null,
      last_activity_label: "il y a 6 s",
      origin: "Meter.relay_status · RelayCommand",
    },
  ],
};

export function useDjangoDevices(
  accessToken?: string | null,
  allowDemo = false
) {
  const [data, setData] = useState<DevicesSnapshot | null>(
    allowDemo ? DEMO_DEVICES : null
  );
  const [error, setError] = useState<Error | null>(null);
  const [isLoading, setLoading] = useState(!allowDemo);

  useEffect(() => {
    let active = true;
    if (!accessToken) {
      if (!allowDemo) {
        setError(new Error("Session abonné absente ou expirée."));
        setLoading(false);
      }
      return () => {
        active = false;
      };
    }
    const load = async () => {
      try {
        const response = await authorizedFetch(accessToken, "/api/devices/", {});
        const next = await parseJson<DevicesSnapshot>(response);
        if (!active) return;
        setData(next);
        setError(null);
      } catch (cause) {
        if (!active) return;
        setError(
          cause instanceof Error
            ? cause
            : new Error("Liste des appareils indisponible.")
        );
      } finally {
        if (active) setLoading(false);
      }
    };
    load();
    const timer = window.setInterval(load, 15000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [accessToken, allowDemo]);

  return { data, error, isLoading };
}

/** Séries de consommation de la période choisie (données persistées, sans extrapolation). */
export function useDjangoConsumption(
  accessToken: string | null | undefined,
  period: "24h" | "7j" | "30j" | "custom",
  from: string,
  to: string,
  allowDemo = false,
  /** Change à chaque rafraîchissement du tableau de bord (nouvelle mesure) : la série
   * est relue en arrière-plan, sans repasser par « Chargement… ». */
  refreshKey: number | null = null
) {
  const [data, setData] = useState<DjangoConsumptionSeries | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [isLoading, setLoading] = useState(false);
  const loadedUrl = useRef<string | null>(null);

  useEffect(() => {
    let active = true;
    const demoFallback = (): DjangoConsumptionSeries | null => {
      if (period === "24h") {
        return {
          period,
          label: "Dernières 24 h",
          granularity: "hour",
          from: "",
          to: "",
          days: 1,
          total_kwh: DEMO_SNAPSHOT.consumption.reduce(
            (sum, point) => sum + Number(point.kwh || 0),
            0
          ),
          max_kwh: Math.max(
            ...DEMO_SNAPSHOT.consumption.map(point => Number(point.kwh || 0))
          ),
          points: DEMO_SNAPSHOT.consumption.map(point => ({
            label: point.label,
            kwh: point.kwh,
            recharge: point.recharge ?? undefined,
          })),
        };
      }
      if (period === "7j") {
        const weekly = DEMO_SNAPSHOT.consumption_weekly ?? [];
        return {
          period,
          label: "7 derniers jours",
          granularity: "day",
          from: "",
          to: "",
          days: 7,
          total_kwh: weekly.reduce((sum, point) => sum + Number(point.kwh || 0), 0),
          max_kwh: Math.max(...weekly.map(point => Number(point.kwh || 0))),
          points: weekly.map(point => ({
            label: point.label,
            date: point.date,
            kwh: point.kwh,
          })),
        };
      }
      return null;
    };

    if (!accessToken) {
      if (!allowDemo) {
        setData(null);
        return () => {
          active = false;
        };
      }
      setData(demoFallback());
      setLoading(false);
      return () => {
        active = false;
      };
    }
    if (period === "custom" && (!from || !to)) {
      setData(null);
      return () => {
        active = false;
      };
    }
    const url =
      period === "custom"
        ? `/api/consumption/?period=custom&from=${from}&to=${to}`
        : `/api/consumption/?period=${period}`;
    // Indicateur de chargement seulement pour une autre période, pas pour une mise à jour.
    if (loadedUrl.current !== url) setLoading(true);
    const load = async () => {
      try {
        const response = await authorizedFetch(accessToken, url, {});
        const next = await parseJson<DjangoConsumptionSeries>(response);
        if (!active) return;
        loadedUrl.current = url;
        setData(next);
        setError(null);
      } catch (cause) {
        if (!active) return;
        setError(
          cause instanceof Error
            ? cause
            : new Error("Série de consommation indisponible.")
        );
      } finally {
        if (active) setLoading(false);
      }
    };
    load();
    return () => {
      active = false;
    };
  }, [accessToken, period, from, to, allowDemo, refreshKey]);

  return { data, error, isLoading };
}

export function useLocalNews() {
  const [data, setData] = useState<LocalNews[]>([]);
  const [isLoading, setLoading] = useState(true);
  const [error, setError] = useState<Error | null>(null);

  useEffect(() => {
    let active = true;
    fetch("/api/news/")
      .then(response =>
        parseJson<LocalNews[] | { results: LocalNews[] }>(response)
      )
      .then(response => {
        if (!active) return;
        setData(
          Array.isArray(response)
            ? response
            : Array.isArray(response.results)
              ? response.results
              : []
        );
        setError(null);
      })
      .catch(
        cause =>
          active &&
          setError(
            cause instanceof Error
              ? cause
              : new Error("Actualités indisponibles.")
          )
      )
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, []);

  return { data, error, isLoading };
}

/** Bouton proposé par l'assistant : il n'agit jamais lui-même, l'abonné clique. */
export type AssistantAction = {
  type: "RECHARGER" | "COUPER_COURANT" | "RETABLIR_COURANT" | "VOIR_ALERTES" | "VOIR_CONSOMMATION";
  label: string;
};
export type AssistantReply = {
  answer: string;
  engine: "deepseek" | "rules";
  sources?: string[];
  actions?: AssistantAction[];
  refused?: boolean;
  /** Présent en mode secours (assistant en ligne indisponible). */
  note?: string;
};

export async function askDjangoAssistant(
  question: string,
  accessToken?: string | null
) {
  const response = await authorizedFetch(accessToken, "/api/assistant/", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ question }),
  });
  return parseJson<AssistantReply>(response);
}

export async function initiatePayment(
  accessToken: string,
  provider: "pawapay" | "flutterwave",
  amount: number,
  currency: "CDF" | "USD",
  opts: { secretCode: string; phoneNumber?: string; network?: string }
) {
  // Montant DANS LA DEVISE CHOISIE par l'abonné (FC ou US$), envoyé tel quel.
  // Le code secret valide l'achat ; il est vérifié côté serveur (jamais côté client).
  const body: Record<string, unknown> = {
    provider,
    amount,
    currency,
    secret_code: opts.secretCode,
  };
  if (opts?.phoneNumber) body.phone_number = opts.phoneNumber;
  if (opts?.network) body.network = opts.network;
  const response = await authorizedFetch(
    accessToken,
    "/api/payments/initiate/",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(body),
    }
  );
  return parseJson<{
    provider: string;
    deposit_id?: string;
    tx_ref?: string;
    http_status?: number;
    status?: string;
    accepted?: boolean;
    link?: string;
    amount?: number;
    currency?: "CDF" | "USD";
    energy_kwh?: number;
    detail: string;
  }>(response);
}

export async function getPawaPayStatus(accessToken: string, depositId: string) {
  const response = await authorizedFetch(
    accessToken,
    `/api/payments/pawapay/status/${encodeURIComponent(depositId)}/`,
    {}
  );
  return parseJson<{
    deposit_id: string;
    http_status?: number;
    status: string;
    customer_message?: string;
    provider_transaction_id?: string;
    applied?: boolean;
    recharge_id?: string;
    balance_kwh?: number;
    failed?: boolean;
    detail?: string;
  }>(response);
}

export async function applyManualToken(accessToken: string, token: string) {
  const response = await authorizedFetch(
    accessToken,
    "/api/recharges/manual/apply/",
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ token }),
    }
  );
  return parseJson<{
    applied: boolean;
    recharge_id: string;
    source: string;
    energy_kwh: number;
    balance_kwh: number;
    applied_at?: string;
    relay_status: string;
  }>(response);
}

export async function getBudget(accessToken: string) {
  const response = await authorizedFetch(accessToken, "/api/budget/", {});
  return parseJson<{
    limit_kwh: number;
    warning_percentage: number;
    balance_kwh: number;
  }>(response);
}

export async function updateBudget(accessToken: string, limitKwh: number) {
  const response = await authorizedFetch(accessToken, "/api/budget/", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ limit_kwh: limitKwh }),
  });
  return parseJson<{
    limit_kwh: number;
    warning_percentage: number;
    balance_kwh: number;
  }>(response);
}

/** Retire le plafond de consommation (retour à « aucun plafond »). */
export async function deleteBudget(accessToken: string) {
  const response = await authorizedFetch(accessToken, "/api/budget/", { method: "DELETE" });
  await expectDeleted(response);
}

/** Objectifs de consommation (« je veux utiliser X kWh aujourd'hui / sur une plage »). */
export async function getEnergyPlans(accessToken: string) {
  const response = await authorizedFetch(accessToken, "/api/energy-plans/", {});
  return parseJson<EnergyPlanSnapshot>(response);
}

export async function createEnergyPlan(
  accessToken: string,
  input: EnergyPlanInput
) {
  const response = await authorizedFetch(accessToken, "/api/energy-plans/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(input),
  });
  return parseJson<EnergyPlanState>(response);
}

export async function patchEnergyPlan(
  accessToken: string,
  planId: number,
  patch: Partial<EnergyPlanInput> & { is_active?: boolean }
) {
  const response = await authorizedFetch(
    accessToken,
    `/api/energy-plans/${planId}/`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(patch),
    }
  );
  return parseJson<EnergyPlanState>(response);
}

/** Suppression : 204 attendu ; toute autre réponse lève l'erreur du serveur (jamais de faux succès). */
async function expectDeleted(response: Response): Promise<void> {
  if (response.status === 204 || response.ok) return;
  await parseJson(response);
}

export async function deleteEnergyPlan(accessToken: string, planId: number) {
  const response = await authorizedFetch(accessToken, `/api/energy-plans/${planId}/`, {
    method: "DELETE",
  });
  await expectDeleted(response);
}

/**
 * Suivi des programmes d'énergie, rechargé périodiquement : la progression est
 * recalculée par le serveur sur les relevés réels du compteur.
 */
export function useDjangoEnergyPlans(
  accessToken?: string | null,
  refreshKey = 0
) {
  const [data, setData] = useState<EnergyPlanSnapshot | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [isLoading, setLoading] = useState(Boolean(accessToken));

  useEffect(() => {
    let active = true;
    if (!accessToken) {
      setData(null);
      setLoading(false);
      return () => {
        active = false;
      };
    }
    const load = async () => {
      try {
        const next = await getEnergyPlans(accessToken);
        if (!active) return;
        setData(next);
        setError(null);
      } catch (cause) {
        if (!active) return;
        setError(
          cause instanceof Error
            ? cause
            : new Error("Programmes d'énergie indisponibles.")
        );
      } finally {
        if (active) setLoading(false);
      }
    };
    load();
    const timer = window.setInterval(load, 10000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [accessToken, refreshKey]);

  return { data, error, isLoading };
}

export async function downloadReceiptPdf(
  accessToken: string,
  rechargeId: string
) {
  const response = await authorizedFetch(
    accessToken,
    `/api/receipts/${encodeURIComponent(rechargeId)}/`,
    {}
  );
  if (!response.ok)
    throw new Error(
      (await response.json().catch(() => ({}))).detail ||
        "Téléchargement du reçu impossible."
    );
  return await response.blob();
}

export type SubscriberProfile = {
  first_name: string;
  last_name: string;
  meter_id: string;
  email: string;
  phone: string;
  phone_2?: string;
  address: string;
  channels: Record<NotificationChannel, ChannelState>;
  // Telegram (gratuit) : discussion reliée au bot ? lien t.me pour la relier ("" = non configuré).
  telegram?: { linked: boolean; link: string };
};

export async function getProfile(accessToken: string) {
  const response = await authorizedFetch(accessToken, "/api/profile/");
  return parseJson<SubscriberProfile>(response);
}

export async function updateProfile(
  accessToken: string,
  contact: { email?: string; phone?: string; phone_2?: string; address?: string }
) {
  const response = await authorizedFetch(accessToken, "/api/profile/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(contact),
  });
  const content = (await response
    .json()
    .catch(() => ({}))) as SubscriberProfile & {
    detail?: string;
    email?: string | string[];
    phone?: string | string[];
    phone_2?: string | string[];
  };
  if (!response.ok) {
    // Erreurs de validation DRF : { champ: ["message"] }
    const fieldError = [content.phone, content.phone_2, content.email].find(Array.isArray) as
      | string[]
      | undefined;
    throw new Error(
      fieldError?.[0] ||
        content.detail ||
        "Coordonnées refusées par le serveur."
    );
  }
  return content as SubscriberProfile;
}

export async function sendTestNotification(accessToken: string) {
  const response = await authorizedFetch(
    accessToken,
    "/api/notifications/test/",
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return parseJson<{ results: Record<NotificationChannel, string> }>(response);
}

export async function acknowledgeAlert(accessToken: string, alertId: number) {
  const response = await authorizedFetch(
    accessToken,
    `/api/alerts/${alertId}/ack/`,
    { method: "POST", headers: { "Content-Type": "application/json" } }
  );
  return parseJson<{ acknowledged: boolean; open_alerts: number }>(response);
}

// --- Espace administrateur (compte Django is_staff) ---


export type AdminOverview = {
  totalMeters: number;
  onlineMeters: number;
  lowBalanceMeters: number;
  openAlerts: number;
  fraudAttempts30d?: number;
  sectors: Array<{
    name: string;
    territory: string;
    online: number;
    offline: number;
    total: number;
  }>;
};

export function getAdminToken() {
  return adminAccessToken;
}

export function clearAdminSession() {
  adminAccessToken = null;
  setSessionHint("admin", false);
}

export type StaffLoginResult = {
  // Page où aller, décidée par le SERVEUR (personnel : /admin ; autre compte : /).
  redirect: string;
  access_token?: string;
  admin?: { username: string };
};

// Connexion « Espace personnel ». Le serveur répond où aller : la page ne connaît jamais
// l'adresse du back-office Django.
export async function loginAdmin(
  username: string,
  password: string,
  suivant = ""
): Promise<StaffLoginResult> {
  const response = await fetch("/api/auth/admin/login/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: JSON.stringify({ username, password, suivant }),
  });
  const data = await parseJson<StaffLoginResult>(response);
  if (data.access_token) {
    adminAccessToken = data.access_token;
    setSessionHint("admin", true);
  }
  return data;
}

// Page rechargée : nouveau jeton d'accès depuis le cookie HTTP-only de session.
export async function refreshAdminSession(): Promise<string> {
  const response = await fetch("/api/auth/admin/refresh/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
  });
  try {
    const data = await parseJson<{ access_token: string }>(response);
    adminAccessToken = data.access_token;
    return data.access_token;
  } catch (error) {
    clearAdminSession();
    throw error;
  }
}

export async function logoutAdmin(): Promise<void> {
  try {
    await fetch("/api/auth/admin/logout/", { method: "POST", credentials: "include" });
  } catch {
    // Hors ligne : la session expire d'elle-même (cookie de session).
  }
  clearAdminSession();
}

// « Code oublié » : la réponse est la même que le compteur existe ou non.
export async function requestCodeReset(meterCode: string): Promise<string> {
  const response = await fetch("/api/auth/subscriber/code-oublie/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ meter_code: meterCode }),
  });
  return (await parseJson<{ detail: string }>(response)).detail;
}

export async function resetSecretCode(token: string, secretCode: string): Promise<string> {
  const response = await fetch("/api/auth/subscriber/nouveau-code/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ token, secret_code: secretCode }),
  });
  return (await parseJson<{ detail: string }>(response)).detail;
}

export async function getAdminOverview(accessToken: string) {
  const response = await fetch("/api/admin/overview/", {
    headers: authHeaders(accessToken),
  });
  return parseJson<AdminOverview>(response);
}

export async function issueManualToken(
  accessToken: string,
  meterId: string,
  energyKwh: number
) {
  const response = await fetch("/api/recharges/manual/issue/", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...authHeaders(accessToken),
    },
    body: JSON.stringify({ meter_id: meterId, energy_kwh: energyKwh }),
  });
  return parseJson<{ token: string; message: string }>(response);
}
