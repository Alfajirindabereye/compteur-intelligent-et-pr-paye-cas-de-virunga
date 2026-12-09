import { Cpu, Power, Radio, XCircle } from "lucide-react";
import { formatDateTime } from "@/lib/format";
import { t } from "@/i18n";

import type { DjangoDevice, DevicesSnapshot } from "@/lib/djangoEnergy";
import { EmptyState, LoadingState } from "./EmptyState";
import { SectionCard } from "./SectionCard";
import { DeviceStateBadge } from "./StatusBadge";

function deviceIcon(kind: string) {
  const value = kind.toLowerCase();
  if (value.includes("gsm") || value.includes("communication"))
    return <Radio aria-hidden className="h-4 w-4" />;
  if (value.includes("relais") || value.includes("contacteur"))
    return <Power aria-hidden className="h-4 w-4" />;
  return <Cpu aria-hidden className="h-4 w-4" />;
}

function formatMoment(value: string | null): string {
  if (!value) return "—";
  return formatDateTime(value) || "—";
}

/**
 * Page « Appareils connectés » : appareil, état, connexion, dernière activité.
 * Tableau à partir du palier « md », cartes empilées en dessous (mobile) —
 * aucun débordement horizontal. Les états utilisent les badges sobres du
 * design system (CONNECTÉ / HORS LIGNE / EN ATTENTE).
 */
export function DevicesPanel({
  snapshot,
  isLoading,
  error,
}: {
  snapshot: DevicesSnapshot | null;
  isLoading: boolean;
  error: Error | null;
}) {
  const devices: DjangoDevice[] = snapshot?.devices ?? [];
  const online = snapshot?.online ?? 0;

  return (
    <SectionCard
      id="panel-appareils"
      eyebrow="Appareils connectés"
      title={t("Parc rattaché à votre compteur")}
      hint="État, connexion et dernière activité de chaque appareil, d'après les relevés du compteur."
      icon={<Cpu aria-hidden className="h-4 w-4" />}
      actions={
        snapshot ? (
          <span className="text-xs text-muted-foreground">
            <span className="font-mono font-semibold text-foreground">
              {online}
            </span>{" "}
            {t("en ligne sur")}{" "}
            <span className="font-mono font-semibold text-foreground">
              {snapshot.count}
            </span>{" "}
            {snapshot.count > 1 ? t("appareils") : t("appareil")}
          </span>
        ) : undefined
      }
      bodyClassName="px-0 py-0 sm:px-0"
    >
      {isLoading && devices.length === 0 && (
        <LoadingState label={t("Chargement des appareils…")} />
      )}

      {!isLoading && error && devices.length === 0 && (
        <div className="px-4 py-4 sm:px-6">
          <EmptyState
            icon={<XCircle aria-hidden className="h-6 w-6 text-danger-ink" />}
            title={t("Appareils indisponibles")}
            description={error.message}
            compact
          />
        </div>
      )}

      {devices.length > 0 && (
        <>
          {/* Tableau (tablette / ordinateur) */}
          <div className="hidden overflow-x-auto md:block">
            <table className="w-full min-w-[640px] table-fixed border-collapse text-sm">
              <thead>
                <tr className="border-b border-border text-left">
                  <th className="w-[36%] px-4 py-2 text-xs font-semibold uppercase tracking-[.14em] text-muted-foreground sm:px-6">
                    {t("Appareil")}
                  </th>
                  <th className="w-[22%] px-4 py-2 text-xs font-semibold uppercase tracking-[.14em] text-muted-foreground">{t("État")}</th>
                  <th className="w-[22%] px-4 py-2 text-xs font-semibold uppercase tracking-[.14em] text-muted-foreground">
                    {t("Connexion")}
                  </th>
                  <th className="w-[20%] px-4 py-2 text-xs font-semibold uppercase tracking-[.14em] text-muted-foreground sm:px-6">{t("Dernière activité")}</th>
                </tr>
              </thead>
              <tbody>
                {devices.map(device => (
                  <tr
                    key={device.id}
                    className="border-b border-border transition-colors duration-150 last:border-b-0 hover:bg-muted/40"
                  >
                    <td className="px-4 py-4 sm:px-6">
                      <div className="flex items-start gap-2">
                        <span className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-xl border border-border bg-muted/50 text-muted-foreground">
                          {deviceIcon(device.kind)}
                        </span>
                        <span className="min-w-0">
                          <span className="block truncate font-normal">
                            {device.name}
                          </span>
                          <span className="block truncate text-xs text-muted-foreground">
                            {device.kind} · {device.id}
                          </span>
                        </span>
                      </div>
                    </td>
                    <td className="px-4 py-4">
                      <DeviceStateBadge
                        state={device.state}
                        pulse={device.state === "CONNECTE"}
                      />
                    </td>
                    <td className="px-4 py-4 text-xs text-muted-foreground">
                      <span className="block truncate">{device.connection}</span>
                      <span className="block truncate text-xs">
                        {device.detail}
                      </span>
                    </td>
                    <td className="px-4 py-4 sm:px-6">
                      <span className="block font-mono text-xs">
                        {formatMoment(device.last_activity)}
                      </span>
                      <span className="block text-xs text-muted-foreground">
                        {device.last_activity_label}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Cartes empilées (mobile) */}
          <ul className="divide-y divide-border md:hidden">
            {devices.map(device => (
              <li key={device.id} className="px-4 py-4">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex min-w-0 items-start gap-2">
                    <span className="mt-1 flex h-7 w-7 shrink-0 items-center justify-center rounded-xl border border-border bg-muted/50 text-muted-foreground">
                      {deviceIcon(device.kind)}
                    </span>
                    <div className="min-w-0">
                      <p className="truncate text-sm font-normal">
                        {device.name}
                      </p>
                      <p className="truncate text-xs text-muted-foreground">
                        {device.kind}
                      </p>
                    </div>
                  </div>
                  <DeviceStateBadge
                    state={device.state}
                    pulse={device.state === "CONNECTE"}
                  />
                </div>
                <dl className="mt-4 grid grid-cols-2 gap-2 text-xs">
                  <div>
                    <dt className="text-muted-foreground">Connexion</dt>
                    <dd className="mt-1">{device.connection}</dd>
                  </div>
                  <div>
                    <dt className="text-muted-foreground">{t("Dernière activité")}</dt>
                    <dd className="mt-1 font-mono">
                      {formatMoment(device.last_activity)}
                    </dd>
                    <dd className="text-muted-foreground">
                      {device.last_activity_label}
                    </dd>
                  </div>
                </dl>
              </li>
            ))}
          </ul>

          <p className="mt-1 border-t border-border px-4 py-4 text-xs leading-5 text-muted-foreground sm:px-6">
            {t("Sources :")} {devices.map(device => device.origin).join(" · ")}.{" "}
            {t("Un appareil sans relevé récent est signalé hors ligne — aucune valeur n'est estimée.")}
          </p>
        </>
      )}

      {!isLoading && !error && devices.length === 0 && (
        <div className="px-4 py-4 sm:px-6">
          <EmptyState
            title={t("Aucun appareil rattaché")}
            description={t("Aucun appareil n'est associé à ce compteur pour le moment.")}
            compact
          />
        </div>
      )}
    </SectionCard>
  );
}
