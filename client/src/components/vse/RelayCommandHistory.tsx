import { useEffect, useState } from "react";
import { History, XCircle } from "lucide-react";
import { formatDateTime } from "@/lib/format";
import { LoadingState } from "./EmptyState";
import { t } from "@/i18n";
import { fetchRelayCommands, type RelayCommandInfo, type RelayCommandStatus } from "@/lib/djangoEnergy";
import { RELAY_STATUS_LABEL } from "@/lib/relayCommands";
import { StatusBadge, type StatusTone } from "./StatusBadge";

const TONE: Record<RelayCommandStatus, StatusTone> = {
  PENDING: "warning",
  SENT: "info",
  RECEIVED: "info",
  APPLIED: "success",
  FAILED: "danger",
  EXPIRED: "danger",
  SUPERSEDED: "neutral",
};

function when(iso: string) {
  return formatDateTime(iso);
}

/**
 * Historique des commandes de relais de l'abonné : chaque commande, son statut et
 * toutes ses opérations (création, envoi, réception, exécution, échec, expiration).
 * Chargé à l'ouverture, puis rechargé quand la dernière commande change de statut.
 */
export function RelayCommandHistory({
  accessToken,
  version,
}: {
  accessToken: string | null | undefined;
  /** Change quand une commande avance : l'historique ouvert est relu. */
  version: string;
}) {
  const [open, setOpen] = useState(false);
  const [commands, setCommands] = useState<RelayCommandInfo[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open || !accessToken) return;
    let cancelled = false;
    setError("");
    fetchRelayCommands(accessToken)
      .then(result => {
        if (!cancelled) setCommands(result.commands);
      })
      .catch(cause => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : t("Historique indisponible."));
      });
    return () => {
      cancelled = true;
    };
  }, [open, accessToken, version]);

  return (
    <div className="mt-4 border-t border-border pt-2">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(value => !value)}
        className="inline-flex min-h-11 items-center gap-2 lg:min-h-9 text-xs font-normal text-foreground hover:underline"
      >
        <History aria-hidden className="h-4 w-4" />
        {open ? t("Masquer l'historique des commandes") : t("Historique des commandes")}
      </button>
      {open && (
        <div className="mt-2 space-y-2" aria-live="polite">
          {error && (
            <p role="alert" className="flex items-start gap-2 text-xs text-danger-ink">
              <XCircle aria-hidden className="h-4 w-4" />
              {error}
            </p>
          )}
          {!error && commands === null && <LoadingState label={t("Chargement…")} rows={2} />}
          {commands?.length === 0 && (
            <p className="text-xs text-muted-foreground">{t("Aucune commande pour l'instant.")}</p>
          )}
          {commands?.map(command => (
            <details key={command.id} className="rounded-xl border border-border bg-card p-2 text-xs">
              <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-2">
                <span className="font-normal">
                  {command.desired_state === "OFF" ? t("Isolement") : t("Rétablissement")}
                  {command.created_at && (
                    <span className="ml-1 font-normal text-muted-foreground">· {when(command.created_at)}</span>
                  )}
                </span>
                <StatusBadge tone={TONE[command.status] ?? "neutral"}>
                  {t(RELAY_STATUS_LABEL[command.status] ?? command.status)}
                </StatusBadge>
              </summary>
              <ol className="mt-2 space-y-1 border-l border-border pl-4">
                {(command.events ?? []).map((event, index) => (
                  <li key={`${event.at}-${index}`}>
                    <span className="font-normal">{t(RELAY_STATUS_LABEL[event.status] ?? event.status)}</span>
                    <span className="text-muted-foreground"> · {when(event.at)}</span>
                    {event.detail && <p className="text-xs text-muted-foreground">{event.detail}</p>}
                  </li>
                ))}
              </ol>
              <p className="mt-1 break-all font-mono text-xs text-muted-foreground">
                {t("Identifiant de la commande")} : {command.id}
              </p>
            </details>
          ))}
        </div>
      )}
    </div>
  );
}
