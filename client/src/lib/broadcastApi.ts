import { parseJson } from "@/lib/djangoEnergy";
import { intlLocale } from "@/i18n";

export type BroadcastKind = "COUPURE" | "MAINTENANCE" | "INFORMATION";
export type BroadcastStatus = "DRAFT" | "PUBLISHED" | "ARCHIVED";

export type AdminBroadcast = {
  id: number;
  kind: BroadcastKind;
  kind_label: string;
  sector_id: number | null;
  sector: string | null;
  title: string;
  body: string;
  raw_input: string;
  starts_at: string | null;
  ends_at: string | null;
  status: BroadcastStatus;
  drafted_by_engine: string;
  created_by: string;
  created_at: string;
  published_by: string;
  published_at: string | null;
};

export type SectorOption = { id: number; name: string; territory: string };

const auth = (token: string) => ({
  Authorization: `Bearer ${token}`,
  "Content-Type": "application/json",
});

export async function getBroadcasts(token: string) {
  const response = await fetch("/api/admin/broadcasts/", { headers: auth(token) });
  return parseJson<{ broadcasts: AdminBroadcast[]; sectors: SectorOption[] }>(response);
}

export async function draftBroadcast(
  token: string,
  input: { kind: BroadcastKind; rawInput: string; sectorId: number | null; startsAt: string; endsAt: string }
) {
  const toIso = (value: string) => (value ? new Date(value).toISOString() : null);
  const response = await fetch("/api/admin/broadcasts/", {
    method: "POST",
    headers: auth(token),
    body: JSON.stringify({
      kind: input.kind,
      raw_input: input.rawInput,
      sector_id: input.sectorId,
      starts_at: toIso(input.startsAt),
      ends_at: toIso(input.endsAt),
    }),
  });
  return parseJson<AdminBroadcast>(response);
}

export async function editBroadcast(token: string, id: number, changes: { title?: string; body?: string }) {
  const response = await fetch(`/api/admin/broadcasts/${id}/`, {
    method: "PATCH",
    headers: auth(token),
    body: JSON.stringify(changes),
  });
  return parseJson<AdminBroadcast>(response);
}

export async function deleteBroadcast(token: string, id: number) {
  const response = await fetch(`/api/admin/broadcasts/${id}/`, { method: "DELETE", headers: auth(token) });
  if (!response.ok && response.status !== 204) await parseJson(response);
}

export async function broadcastAction(token: string, id: number, action: "publish" | "archive") {
  const response = await fetch(`/api/admin/broadcasts/${id}/action/`, {
    method: "POST",
    headers: auth(token),
    body: JSON.stringify({ action }),
  });
  return parseJson<AdminBroadcast>(response);
}

export function formatPeriod(start: string | null, end: string | null) {
  const fmt = (value: string) =>
    new Date(value).toLocaleString(intlLocale(), { weekday: "short", day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
  if (start && end) return `${fmt(start)} → ${fmt(end)}`;
  if (start) return `À partir du ${fmt(start)}`;
  if (end) return `Jusqu'au ${fmt(end)}`;
  return "";
}
