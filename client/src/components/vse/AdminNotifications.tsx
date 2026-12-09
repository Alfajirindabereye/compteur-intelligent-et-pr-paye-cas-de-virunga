import { useCallback, useEffect, useState } from "react";
import { Loader2, MailCheck, RefreshCw } from "lucide-react";

import { Button } from "@/components/ui/button";
import { t, intlLocale } from "@/i18n";
import { parseJson } from "@/lib/djangoEnergy";

type Channel = "email" | "sms" | "whatsapp";
type LogRow = {
  id: number;
  created_at: string;
  purpose: string;
  channel: Channel;
  provider: string;
  recipient: string;
  status: "SENT" | "FAILED";
  provider_message_id: string;
  error: string;
  attempts: number;
  delivery_status: string;
  delivery_error: string;
  meter: string | null;
  reseller: string;
};
type Journal = {
  channels: Record<Channel, boolean>;
  last24h: { sent: number; failed: number };
  logs: LogRow[];
};

const CHANNEL_LABEL: Record<Channel, string> = { email: "E-mail", sms: "SMS", whatsapp: "WhatsApp" };
const DELIVERY_LABEL: Record<string, string> = {
  sent: "Accepté par le réseau",
  delivered: "Livré au téléphone",
  read: "Lu",
  failed: "Non livré",
  undelivered: "Non livré",
};

const PURPOSE_LABEL: Record<string, string> = {
  ALERTE: "Alerte crédit",
  TOKEN: "Token de recharge",
  ESSAI: "Message d'essai",
  REVENDEUR: "Revendeur",
};

/** Journal des envois réels (e-mail, SMS, WhatsApp) : preuve de livraison et diagnostic des pannes. */
export function AdminNotifications({ token }: { token: string }) {
  const [journal, setJournal] = useState<Journal | null>(null);
  const [failedOnly, setFailedOnly] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const response = await fetch(`/api/admin/notifications/${failedOnly ? "?status=FAILED" : ""}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      setJournal(await parseJson<Journal>(response));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("Journal indisponible."));
    } finally {
      setLoading(false);
    }
  }, [token, failedOnly]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <section className="rounded-xl border border-border bg-card shadow-sm">
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-border p-6">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-semibold">
            <MailCheck aria-hidden className="h-5 w-5" />
            {t("Journal des envois")}
          </h2>
          <p className="mt-1 text-sm text-muted-foreground">
            {t("Chaque e-mail, SMS et WhatsApp envoyé, avec la réponse réelle du prestataire.")}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={failedOnly} onChange={event => setFailedOnly(event.target.checked)} />
            {t("Échecs seulement")}
          </label>
          <Button variant="outline" size="sm" onClick={() => void load()} disabled={loading}>
            {loading ? <Loader2 aria-hidden className="h-4 w-4 animate-spin" /> : <RefreshCw aria-hidden className="h-4 w-4" />}
            {t("Actualiser")}
          </Button>
        </div>
      </div>

      {journal && (
        <div className="flex flex-wrap gap-x-6 gap-y-2 border-b border-border px-6 py-4 text-sm">
          {(Object.keys(CHANNEL_LABEL) as Channel[]).map(channel => (
            <span key={channel} className="flex items-center gap-2">
              <span
                className="h-2 w-2 rounded-full"
                style={{ background: journal.channels[channel] ? "var(--viz-1)" : "var(--muted-foreground)" }}
                aria-hidden
              />
              {t(CHANNEL_LABEL[channel])} :{" "}
              <span className="font-normal">{journal.channels[channel] ? t("configuré") : t("non configuré")}</span>
            </span>
          ))}
          <span className="tabular-nums text-muted-foreground">
            {t("24 h")} : {journal.last24h.sent} {t("envoyés")} · {journal.last24h.failed} {t("en échec")}
          </span>
        </div>
      )}

      {error && <p role="alert" className="p-6 text-sm text-destructive">{error}</p>}
      {journal && journal.logs.length === 0 && (
        <p className="p-6 text-sm text-muted-foreground">{t("Aucun envoi enregistré pour le moment.")}</p>
      )}
      {journal && journal.logs.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-xs text-muted-foreground">
              <tr className="border-b border-border">
                <th className="px-6 py-2 font-normal">{t("Date")}</th>
                <th className="px-4 py-2 font-normal">{t("Objet")}</th>
                <th className="px-4 py-2 font-normal">{t("Canal")}</th>
                <th className="px-4 py-2 font-normal">{t("Destinataire")}</th>
                <th className="px-4 py-2 font-normal">{t("Résultat")}</th>
              </tr>
            </thead>
            <tbody>
              {journal.logs.map(row => (
                <tr key={row.id} className="border-b border-border last:border-0 align-top">
                  <td className="whitespace-nowrap px-6 py-2 tabular-nums">
                    {new Date(row.created_at).toLocaleString(intlLocale(), { dateStyle: "short", timeStyle: "short" })}
                  </td>
                  <td className="px-4 py-2">
                    {t(PURPOSE_LABEL[row.purpose] ?? row.purpose)}
                    <div className="text-xs text-muted-foreground">{row.reseller || row.meter || ""}</div>
                  </td>
                  <td className="px-4 py-2">
                    {t(CHANNEL_LABEL[row.channel] ?? row.channel)}
                    <div className="text-xs text-muted-foreground">{row.provider}</div>
                  </td>
                  <td className="px-4 py-2 tabular-nums">{row.recipient}</td>
                  <td className="px-4 py-2">
                    {row.status === "SENT" ? (
                      <span className="font-normal">{t("Envoyé")}</span>
                    ) : (
                      <span className="font-normal text-destructive">{t("Échec")}</span>
                    )}
                    {row.delivery_status && (
                      <div
                        className={`text-xs font-normal ${["failed", "undelivered"].includes(row.delivery_status) ? "text-destructive" : ""}`}
                      >
                        {t(DELIVERY_LABEL[row.delivery_status] ?? row.delivery_status)}
                        {row.delivery_error ? ` · ${row.delivery_error}` : ""}
                      </div>
                    )}
                    {row.attempts > 1 && (
                      <span className="text-xs text-muted-foreground"> · {row.attempts} {t("essais")}</span>
                    )}
                    <div className="max-w-xs break-words text-xs text-muted-foreground">
                      {row.error || row.provider_message_id}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
