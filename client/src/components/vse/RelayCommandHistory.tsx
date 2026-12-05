import { useEffect, useState } from "react";
import { History, Loader2 } from "lucide-react";
import { intlLocale, t } from "@/i18n";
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
  return new Date(iso).toLocaleString(intlLocale(), {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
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
    <div className="mt-3 border-t border-border pt-2">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen(value => !value)}
        className="inline-flex min-h-9 items-center gap-1.5 text-xs font-medium text-foreground hover:underline"
      >
        <History className="h-3.5 w-3.5" />
        {open ? t("Masquer l'historique des commandes") : t("Historique des commandes")}
      </button>
      {open && (
        <div className="mt-2 space-y-2" aria-live="polite">
          {error && <p className="text-xs text-red-600">{error}</p>}
          {!error && commands === null && (
            <p role="status" className="flex items-center gap-2 text-xs text-muted-foreground">
              <Loader2 className="h-3.5 w-3.5 animate-spin" /> {t("Chargement…")}
            </p>
          )}
          {commands?.length === 0 && (
            <p className="text-xs text-muted-foreground">{t("Aucune commande pour l'instant.")}</p>
          )}
          {commands?.map(command => (
            <details key={command.id} className="rounded-lg border border-border bg-card p-2 text-xs">
              <summary className="flex cursor-pointer flex-wrap items-center justify-between gap-2">
                <span className="font-medium">
                  {command.desired_state === "OFF" ? t("Isolement") : t("Rétablissement")}
                  {command.created_at && (
                    <span className="ml-1 font-normal text-muted-foreground">· {when(command.created_at)}</span>
                  )}
                </span>
                <StatusBadge tone={TONE[command.status] ?? "neutral"}>
                  {t(RELAY_STATUS_LABEL[command.status] ?? command.status)}
                </StatusBadge>
              </summary>
              <ol className="mt-2 space-y-1 border-l border-border pl-3">
                {(command.events ?? []).map((event, index) => (
                  <li key={`${event.at}-${index}`}>
                    <span className="font-medium">{t(RELAY_STATUS_LABEL[event.status] ?? event.status)}</span>
                    <span className="text-muted-foreground"> · {when(event.at)}</span>
                    {event.detail && <p className="text-[11px] text-muted-foreground">{event.detail}</p>}
                  </li>
                ))}
              </ol>
              <p className="mt-1 break-all font-mono text-[10px] text-muted-foreground">
                {t("Identifiant de la commande")} : {command.id}
              </p>
            </details>
          ))}
        </div>
      )}
    </div>
  );
}
