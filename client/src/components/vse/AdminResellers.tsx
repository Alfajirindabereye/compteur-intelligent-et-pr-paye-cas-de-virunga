import { useCallback, useEffect, useState } from "react";
import { BadgeCheck, Ban, Camera, FileText, Loader2, MapPin, RefreshCw, Store, XCircle } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { t } from "@/i18n";
import {
  DOC_TYPE_LABELS,
  formatCdf,
  getAdminResellers,
  openResellerFile,
  reviewReseller,
  type AdminReseller,
  type ResellerStatus,
} from "@/lib/resellerApi";

const STATUS_STYLE: Record<ResellerStatus, string> = {
  PENDING: "bg-amber-500/15 text-amber-700 dark:text-amber-400",
  APPROVED: "bg-emerald-500/15 text-emerald-700 dark:text-emerald-400",
  SUSPENDED: "bg-red-500/15 text-red-700 dark:text-red-400",
  REJECTED: "bg-red-500/15 text-red-700 dark:text-red-400",
};
const FILTERS: Array<[ResellerStatus | "ALL", string]> = [
  ["PENDING", "À vérifier"],
  ["APPROVED", "Agréés"],
  ["SUSPENDED", "Suspendus"],
  ["REJECTED", "Refusés"],
  ["ALL", "Tous"],
];

/**
 * Vérification des revendeurs par l'administrateur : lecture du document de
 * commerce et de la photo (pièces privées, ouvertes avec le jeton admin),
 * position GPS, puis agrément, suspension ou refus (motif obligatoire).
 */
export function AdminResellers({ token }: { token: string }) {
  const [items, setItems] = useState<AdminReseller[]>([]);
  const [filter, setFilter] = useState<ResellerStatus | "ALL">("PENDING");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busyId, setBusyId] = useState<number | null>(null);
  const [reasons, setReasons] = useState<Record<number, string>>({});

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await getAdminResellers(token);
      setItems(data.resellers);
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("Liste indisponible."));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void load();
  }, [load]);

  const act = async (item: AdminReseller, action: "approve" | "suspend" | "reject") => {
    setBusyId(item.id);
    setError("");
    try {
      const updated = await reviewReseller(token, item.id, action, reasons[item.id] ?? "");
      setItems(current => current.map(entry => (entry.id === item.id ? { ...entry, ...updated } : entry)));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("Action impossible."));
    } finally {
      setBusyId(null);
    }
  };

  const open = async (item: AdminReseller, kind: "document" | "photo") => {
    try {
      await openResellerFile(token, item.id, kind);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("Fichier introuvable."));
    }
  };

  const counts = items.reduce<Record<string, number>>((acc, item) => {
    acc[item.status] = (acc[item.status] ?? 0) + 1;
    return acc;
  }, {});
  const visible = filter === "ALL" ? items : items.filter(item => item.status === filter);

  return (
    <section className="rounded-xl border border-border bg-card shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border p-6">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-semibold"><Store aria-hidden className="h-5 w-5" />{t("Revendeurs")}</h2>
          <p className="mt-1 text-sm text-muted-foreground">{t("Vérifiez le document de commerce et l'emplacement avant d'autoriser la vente.")}</p>
        </div>
        <Button variant="outline" size="sm" onClick={() => void load()} disabled={loading}>
          <RefreshCw aria-hidden className={`mr-2 h-4 w-4 ${loading ? "animate-spin" : ""}`} />{t("Actualiser")}
        </Button>
      </div>
      <div className="flex flex-wrap gap-2 px-6 pt-4" role="tablist" aria-label={t("Filtrer les revendeurs")}>
        {FILTERS.map(([value, label]) => (
          <button
            key={value}
            role="tab"
            aria-selected={filter === value}
            onClick={() => setFilter(value)}
            className={`min-h-9 rounded-full px-4 text-sm font-semibold ${filter === value ? "bg-brand-blue text-white" : "bg-muted text-muted-foreground hover:text-foreground"}`}
          >
            {t(label)} {value !== "ALL" && <span className="opacity-75">({counts[value] ?? 0})</span>}
          </button>
        ))}
      </div>
      {error && <p role="alert" className="mx-6 mt-4 rounded-xl border border-red-500/40 bg-red-500/5 p-4 text-sm">{error}</p>}
      <div className="space-y-4 p-6">
        {loading && items.length === 0 ? (
          <p className="flex items-center gap-2 text-sm text-muted-foreground"><Loader2 aria-hidden className="h-4 w-4 animate-spin" />{t("Chargement…")}</p>
        ) : visible.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t("Aucun revendeur dans cette catégorie.")}</p>
        ) : (
          visible.map(item => (
            <article key={item.id} className="rounded-xl border border-border p-4">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="font-semibold">
                    {item.business_name}{" "}
                    <span className="font-mono text-xs text-muted-foreground">{item.reseller_code}</span>
                    {item.is_demo && <span className="ml-2 rounded bg-amber-500/15 px-2 text-xs font-semibold text-amber-700">DEMO</span>}
                  </p>
                  <p className="text-sm text-muted-foreground">
                    {item.first_name} {item.last_name.toUpperCase()} {item.middle_name} · {item.phone}
                    {item.phone_2 && ` · ${item.phone_2}`}
                    {item.email && ` · ${item.email}`}
                  </p>
                </div>
                <span className={`rounded-full px-2 py-1 text-xs font-semibold ${STATUS_STYLE[item.status]}`}>{t(item.status_label)}</span>
              </div>
              <dl className="mt-4 grid gap-x-6 gap-y-2 text-sm sm:grid-cols-2">
                <div><dt className="text-xs text-muted-foreground">{t("Document")}</dt><dd>{t(DOC_TYPE_LABELS[item.business_doc_type])} · <span className="font-mono">{item.business_doc_number}</span></dd></div>
                <div><dt className="text-xs text-muted-foreground">{t("Pièce d'identité")}</dt><dd>{item.id_number || "—"}</dd></div>
                <div><dt className="text-xs text-muted-foreground">{t("Emplacement")}</dt><dd>{item.shop_address || item.shop_city}{item.shop_landmark && ` (${item.shop_landmark})`}</dd></div>
                <div><dt className="text-xs text-muted-foreground">{t("Zone de vente")}</dt><dd>{item.sales_zone}</dd></div>
                <div><dt className="text-xs text-muted-foreground">{t("Ventes")}</dt><dd>{item.sales_count} · {formatCdf(item.sales_amount_cdf)}</dd></div>
                {item.status_reason && <div><dt className="text-xs text-muted-foreground">{t("Motif")}</dt><dd>{item.status_reason}</dd></div>}
              </dl>
              <div className="mt-4 flex flex-wrap gap-2">
                <Button size="sm" variant="outline" disabled={!item.has_document} onClick={() => void open(item, "document")}>
                  <FileText aria-hidden className="mr-2 h-4 w-4" />{item.has_document ? t("Voir le document") : t("Aucun document")}
                </Button>
                <Button size="sm" variant="outline" disabled={!item.has_location_photo} onClick={() => void open(item, "photo")}>
                  <Camera aria-hidden className="mr-2 h-4 w-4" />{item.has_location_photo ? t("Voir la photo") : t("Sans photo")}
                </Button>
                {item.latitude != null && item.longitude != null && (
                  <Button size="sm" variant="outline" asChild>
                    <a href={`https://www.openstreetmap.org/?mlat=${item.latitude}&mlon=${item.longitude}#map=18/${item.latitude}/${item.longitude}`} target="_blank" rel="noreferrer">
                      <MapPin aria-hidden className="mr-2 h-4 w-4" />{t("Carte")}
                    </a>
                  </Button>
                )}
              </div>
              <div className="mt-4 flex flex-col gap-2 border-t border-border pt-4 sm:flex-row sm:items-center">
                <Input
                  value={reasons[item.id] ?? ""}
                  onChange={event => setReasons(current => ({ ...current, [item.id]: event.target.value }))}
                  placeholder={t("Motif (obligatoire pour suspendre ou refuser)")}
                  aria-label={t("Motif")}
                  className="h-10 flex-1"
                />
                <div className="flex gap-2">
                  {item.status !== "APPROVED" && (
                    <Button size="sm" disabled={busyId === item.id} onClick={() => void act(item, "approve")} className="bg-emerald-600 text-white hover:bg-emerald-700">
                      <BadgeCheck aria-hidden className="mr-2 h-4 w-4" />{t("Agréer")}
                    </Button>
                  )}
                  {item.status === "APPROVED" && (
                    <Button size="sm" variant="outline" disabled={busyId === item.id} onClick={() => void act(item, "suspend")}>
                      <Ban aria-hidden className="mr-2 h-4 w-4" />{t("Suspendre")}
                    </Button>
                  )}
                  {item.status === "PENDING" && (
                    <Button size="sm" variant="outline" disabled={busyId === item.id} onClick={() => void act(item, "reject")}>
                      <XCircle aria-hidden className="mr-2 h-4 w-4" />{t("Refuser")}
                    </Button>
                  )}
                </div>
              </div>
            </article>
          ))
        )}
      </div>
    </section>
  );
}
