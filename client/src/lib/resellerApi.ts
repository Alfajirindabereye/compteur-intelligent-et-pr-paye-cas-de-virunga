/**
 * Client typé de l'espace revendeur (API Django `/api/auth/reseller/*`,
 * `/api/reseller/*`) et de la vérification des revendeurs par l'administrateur.
 *
 * Même modèle de session que l'abonné : jeton d'accès en mémoire de la page seulement,
 * refresh token uniquement dans le cookie HTTP-only `vse_reseller_refresh`
 * (30 jours si « Se souvenir de moi », sinon fermé avec le navigateur).
 */
import { parseJson, setRememberedIdentity, setSessionHint } from "@/lib/djangoEnergy";
import { formatFc } from "@/lib/format";

// Jeton d'accès en mémoire (jamais localStorage ni sessionStorage).
let resellerAccessToken: string | null = null;

export type ResellerStatus = "PENDING" | "APPROVED" | "SUSPENDED" | "REJECTED";
export type BusinessDocType = "RCCM" | "ID_NAT" | "PATENTE" | "AUTORISATION" | "AUTRE";

export type Reseller = {
  id: number;
  reseller_code: string;
  first_name: string;
  last_name: string;
  middle_name: string;
  phone: string;
  phone_2: string;
  email: string;
  business_name: string;
  business_doc_type: BusinessDocType;
  business_doc_number: string;
  has_document: boolean;
  has_location_photo: boolean;
  shop_city: string;
  shop_locality: string;
  shop_avenue: string;
  shop_number: string;
  shop_landmark: string;
  shop_address: string;
  sales_zone: string;
  latitude: number | null;
  longitude: number | null;
  status: ResellerStatus;
  status_label: string;
  status_reason: string;
  can_sell: boolean;
  is_demo: boolean;
  created_at: string;
  reviewed_at: string | null;
};

export type ResellerStats = {
  today_count: number;
  today_amount_cdf: number;
  total_count: number;
  total_amount_cdf: number;
  total_energy_kwh: number;
  customers: number;
  last_7_days: Array<{ date: string; count: number; amount_cdf: number }>;
};

export type ResellerDashboard = {
  reseller: Reseller;
  stats: ResellerStats;
  tariff: { cdf_per_kwh: number; cdf_per_usd: number };
};

export type ResellerSale = {
  id: number;
  meter_code: string;
  holder: string;
  amount_cdf: number;
  energy_kwh: number;
  customer_phone: string;
  token_used: boolean;
  created_at: string;
  token?: string;
};

export type MeterLookup = {
  meter_code: string;
  holder: string;
  registered: boolean;
  city: string;
  locality: string;
  sector: string;
  can_notify: boolean;
};

export type ResellerRegistration = {
  lastName: string;
  middleName?: string;
  firstName: string;
  phone: string;
  phone2?: string;
  email?: string;
  idNumber?: string;
  businessName: string;
  businessDocType: BusinessDocType;
  businessDocNumber: string;
  businessDocFile: File;
  shopCity: string;
  shopLocality?: string;
  shopAvenue?: string;
  shopNumber?: string;
  shopLandmark?: string;
  salesZone: string;
  latitude?: number | null;
  longitude?: number | null;
  locationPhoto?: File | null;
  secretCode: string;
  remember: boolean;
};

type SessionBody = { access_token: string; reseller: Reseller; remember?: boolean };

// « Se souvenir de moi » coché pour la session en cours (réponse du serveur, jamais stockée).
let resellerRemember = false;

export function isResellerRemembered() {
  return resellerRemember;
}

export function getResellerToken() {
  return resellerAccessToken;
}

function storeSession(body: SessionBody) {
  if (!body?.access_token)
    throw new Error("Réponse de connexion incomplète : jeton d'accès absent.");
  resellerAccessToken = body.access_token;
  resellerRemember = body.remember === true;
  setSessionHint("reseller", true);
  return body;
}

export async function loginReseller(input: {
  lastName: string;
  firstName: string;
  secretCode: string;
  remember: boolean;
}) {
  const response = await fetch("/api/auth/reseller/login/", {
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
  const body = storeSession(await parseJson<SessionBody>(response));
  setRememberedIdentity(
    "reseller",
    input.remember ? { lastName: input.lastName, firstName: input.firstName } : null
  );
  return body;
}

export async function registerReseller(input: ResellerRegistration) {
  const form = new FormData();
  const fields: Record<string, string | undefined> = {
    last_name: input.lastName,
    middle_name: input.middleName,
    first_name: input.firstName,
    phone: input.phone,
    phone_2: input.phone2,
    email: input.email,
    id_number: input.idNumber,
    business_name: input.businessName,
    business_doc_type: input.businessDocType,
    business_doc_number: input.businessDocNumber,
    shop_city: input.shopCity,
    shop_locality: input.shopLocality,
    shop_avenue: input.shopAvenue,
    shop_number: input.shopNumber,
    shop_landmark: input.shopLandmark,
    sales_zone: input.salesZone,
    secret_code: input.secretCode,
    remember: input.remember ? "true" : "false",
  };
  for (const [key, value] of Object.entries(fields)) form.append(key, value ?? "");
  if (input.latitude != null && input.longitude != null) {
    form.append("latitude", input.latitude.toFixed(6));
    form.append("longitude", input.longitude.toFixed(6));
  }
  form.append("business_doc_file", input.businessDocFile);
  if (input.locationPhoto) form.append("location_photo", input.locationPhoto);
  const response = await fetch("/api/auth/reseller/register/", {
    method: "POST",
    credentials: "include",
    body: form,
  });
  const body = storeSession(await parseJson<SessionBody>(response));
  setRememberedIdentity(
    "reseller",
    input.remember ? { lastName: input.lastName, firstName: input.firstName } : null
  );
  return body;
}

export async function refreshResellerSession() {
  const response = await fetch("/api/auth/reseller/refresh/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: "include",
    body: "{}",
  });
  try {
    return storeSession(await parseJson<SessionBody>(response));
  } catch (error) {
    setSessionHint("reseller", false);
    throw error;
  }
}

export async function logoutReseller() {
  try {
    await fetch("/api/auth/reseller/logout/", { method: "POST", credentials: "include" });
  } finally {
    resellerAccessToken = null;
    resellerRemember = false;
    setSessionHint("reseller", false);
  }
}

let pendingRefresh: Promise<SessionBody> | null = null;

// Jeton expiré (401) : une seule tentative de renouvellement par le cookie, puis rejeu.
async function resellerFetch(url: string, init: RequestInit = {}) {
  const send = () =>
    fetch(url, {
      ...init,
      headers: {
        ...(init.headers as Record<string, string> | undefined),
        Authorization: `Bearer ${getResellerToken() ?? ""}`,
      },
    });
  const response = await send();
  if (response.status !== 401) return response;
  try {
    pendingRefresh ??= refreshResellerSession().finally(() => {
      pendingRefresh = null;
    });
    await pendingRefresh;
    return await send();
  } catch {
    return response;
  }
}

export async function getResellerDashboard() {
  return parseJson<ResellerDashboard>(await resellerFetch("/api/reseller/me/"));
}

export async function lookupMeter(meterCode: string) {
  return parseJson<MeterLookup>(
    await resellerFetch(`/api/reseller/meters/${encodeURIComponent(meterCode)}/`)
  );
}

/** Pagination commune des listes de l'API (``pagination`` dans la réponse). */
export type PageInfo = { page: number; page_size: number; count: number; pages: number; has_next: boolean; has_previous: boolean };

export async function getResellerSales(page = 1) {
  return parseJson<{ sales: ResellerSale[]; pagination?: PageInfo }>(
    await resellerFetch(`/api/reseller/sales/?page=${page}`)
  );
}

export async function sellCredit(input: {
  meterCode: string;
  amountCdf: number;
  customerPhone?: string;
  sendWhatsapp: boolean;
  /** Code secret du revendeur : chaque vente le redemande (session ouverte ne suffit pas). */
  secretCode: string;
}) {
  const response = await resellerFetch("/api/reseller/sales/", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      meter_code: input.meterCode,
      amount_cdf: input.amountCdf,
      customer_phone: input.customerPhone ?? "",
      send_whatsapp: input.sendWhatsapp,
      secret_code: input.secretCode,
    }),
  });
  return parseJson<
    ResellerSale & {
      token: string;
      delivery: { household: string; customer: string };
      stats: ResellerStats;
    }
  >(response);
}

// --- Administration : vérification des revendeurs ---
export type AdminReseller = Reseller & {
  id_number: string;
  sales_count: number;
  sales_amount_cdf: number;
  reviewed_by: string;
};

export async function getAdminResellers(adminToken: string) {
  const response = await fetch("/api/admin/resellers/", {
    headers: { Authorization: `Bearer ${adminToken}` },
  });
  return parseJson<{ resellers: AdminReseller[] }>(response);
}

export async function reviewReseller(
  adminToken: string,
  resellerId: number,
  action: "approve" | "suspend" | "reject",
  reason = ""
) {
  const response = await fetch(`/api/admin/resellers/${resellerId}/review/`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${adminToken}` },
    body: JSON.stringify({ action, reason }),
  });
  return parseJson<Reseller>(response);
}

// Pièce jointe privée : téléchargée avec le jeton admin puis ouverte dans un onglet.
export async function openResellerFile(
  adminToken: string,
  resellerId: number,
  kind: "document" | "photo"
) {
  const response = await fetch(`/api/admin/resellers/${resellerId}/files/${kind}/`, {
    headers: { Authorization: `Bearer ${adminToken}` },
  });
  if (!response.ok) throw new Error("Fichier introuvable.");
  const url = URL.createObjectURL(await response.blob());
  window.open(url, "_blank", "noopener");
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

export const DOC_TYPE_LABELS: Record<BusinessDocType, string> = {
  RCCM: "Registre du commerce (RCCM)",
  ID_NAT: "Identification nationale (Id. Nat.)",
  PATENTE: "Patente / petit commerce",
  AUTORISATION: "Autorisation d'ouverture (mairie / territoire)",
  AUTRE: "Autre document officiel",
};

/** Montant en francs congolais, au format commun de l'interface : « 25 000 FC ». */
export function formatCdf(value: number) {
  return formatFc(value);
}
