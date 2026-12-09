import { useCallback, useEffect, useState } from "react";
import { Archive, Loader2, Megaphone, Send, Sparkles, Trash2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { t } from "@/i18n";
import { formatDateTime } from "@/lib/format";
import {
  broadcastAction,
  deleteBroadcast,
  draftBroadcast,
  editBroadcast,
  formatPeriod,
  getBroadcasts,
  type AdminBroadcast,
  type BroadcastKind,
  type SectorOption,
} from "@/lib/broadcastApi";

const KINDS: Array<[BroadcastKind, string]> = [
  ["COUPURE", "Coupure programmée"],
  ["MAINTENANCE", "Maintenance"],
  ["INFORMATION", "Information"],
];
const STATUS_LABEL: Record<AdminBroadcast["status"], string> = {
  DRAFT: "Brouillon — à valider",
  PUBLISHED: "Publié",
  ARCHIVED: "Archivé",
};
const STATUS_TONE: Record<AdminBroadcast["status"], string> = {
  DRAFT: "border-amber-600/30 text-amber-800 dark:text-amber-300",
  PUBLISHED: "border-emerald-600/30 text-emerald-800 dark:text-emerald-300",
  ARCHIVED: "border-border text-muted-foreground",
};

/**
 * Messages de diffusion : l'administrateur saisit l'information brute,
 * l'agent IA rédige l'avis, l'administrateur relit, corrige puis publie.
 * Rien n'est visible des abonnés avant la publication.
 */
export function AdminBroadcasts({ token }: { token: string }) {
  const [items, setItems] = useState<AdminBroadcast[]>([]);
  const [sectors, setSectors] = useState<SectorOption[]>([]);
  const [kind, setKind] = useState<BroadcastKind>("COUPURE");
  const [raw, setRaw] = useState("");
  const [sectorId, setSectorId] = useState<string>("");
  const [startsAt, setStartsAt] = useState("");
  const [endsAt, setEndsAt] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [drafts, setDrafts] = useState<Record<number, { title: string; body: string }>>({});

  const load = useCallback(async () => {
    try {
      const data = await getBroadcasts(token);
      setItems(data.broadcasts);
      setSectors(data.sectors);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("Liste indisponible."));
    }
  }, [token]);

  useEffect(() => {
    void load();
  }, [load]);

  const run = async (key: string, task: () => Promise<void>) => {
    setBusy(key);
    setError("");
    try {
      await task();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("Action impossible."));
    } finally {
      setBusy(null);
    }
  };

  const submitDraft = () =>
    run("draft", async () => {
      const created = await draftBroadcast(token, {
        kind,
        rawInput: raw,
        sectorId: sectorId ? Number(sectorId) : null,
        startsAt,
        endsAt,
      });
      setItems(current => [created, ...current]);
      setRaw("");
    });

  const replace = (updated: AdminBroadcast) =>
    setItems(current => current.map(item => (item.id === updated.id ? updated : item)));

  const editing = (item: AdminBroadcast) => drafts[item.id] ?? { title: item.title, body: item.body };
  const dirty = (item: AdminBroadcast) =>
    drafts[item.id] !== undefined &&
    (drafts[item.id].title !== item.title || drafts[item.id].body !== item.body);

  const publish = (item: AdminBroadcast) =>
    run(`pub-${item.id}`, async () => {
      if (dirty(item)) await editBroadcast(token, item.id, editing(item));
      replace(await broadcastAction(token, item.id, "publish"));
    });

  return (
    <section className="rounded-xl border border-border bg-card shadow-sm">
      <div className="border-b border-border p-6">
        <h2 className="flex items-center gap-2 text-lg font-semibold">
          <Megaphone aria-hidden className="h-5 w-5" />
          {t("Messages de diffusion")}
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          {t("Saisissez l'information brute : l'agent IA rédige l'avis, vous le relisez puis le publiez aux abonnés concernés.")}
        </p>
      </div>

      <div className="grid gap-4 border-b border-border p-6 md:grid-cols-2">
        <label className="space-y-1 text-sm">
          <span className="font-normal">{t("Type d'avis")}</span>
          <select
            value={kind}
            onChange={event => setKind(event.target.value as BroadcastKind)}
            className="h-10 w-full rounded-xl border border-input bg-background px-4"
          >
            {KINDS.map(([value, label]) => (
              <option key={value} value={value}>{t(label)}</option>
            ))}
          </select>
        </label>
        <label className="space-y-1 text-sm">
          <span className="font-normal">{t("Secteur concerné")}</span>
          <select
            value={sectorId}
            onChange={event => setSectorId(event.target.value)}
            className="h-10 w-full rounded-xl border border-input bg-background px-4"
          >
            <option value="">{t("Tout le réseau")}</option>
            {sectors.map(sector => (
              <option key={sector.id} value={sector.id}>{sector.name}</option>
            ))}
          </select>
        </label>
        <label className="space-y-1 text-sm">
          <span className="font-normal">{t("Début")} <span className="font-normal text-muted-foreground">({t("facultatif")})</span></span>
          <Input type="datetime-local" value={startsAt} onChange={event => setStartsAt(event.target.value)} className="h-10" />
        </label>
        <label className="space-y-1 text-sm">
          <span className="font-normal">{t("Fin")} <span className="font-normal text-muted-foreground">({t("facultatif")})</span></span>
          <Input type="datetime-local" value={endsAt} onChange={event => setEndsAt(event.target.value)} className="h-10" />
        </label>
        <label className="space-y-1 text-sm md:col-span-2">
          <span className="font-normal">{t("Information brute")}</span>
          <Textarea
            value={raw}
            onChange={event => setRaw(event.target.value)}
            rows={3}
            maxLength={1000}
            placeholder={t("Ex. : remplacement du transformateur de l'avenue du Lac, équipe sur place dès 8 h")}
          />
        </label>
        <div className="md:col-span-2">
          <Button onClick={() => void submitDraft()} disabled={raw.trim().length < 10 || busy === "draft"}>
            {busy === "draft" ? <Loader2 aria-hidden className="mr-2 h-4 w-4 animate-spin" /> : <Sparkles aria-hidden className="mr-2 h-4 w-4" />}
            {t("Rédiger l'avis avec l'agent IA")}
          </Button>
        </div>
      </div>

      {error && <p role="alert" className="mx-6 mt-4 rounded-xl border border-red-500/40 bg-red-500/5 p-4 text-sm">{error}</p>}

      <div className="space-y-4 p-6">
        {items.length === 0 && <p className="text-sm text-muted-foreground">{t("Aucun message pour l'instant.")}</p>}
        {items.map(item => {
          const draft = item.status === "DRAFT";
          const value = editing(item);
          return (
            <article key={item.id} className="rounded-xl border border-border p-4">
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div className="text-xs text-muted-foreground">
                  {t(item.kind_label)} · {item.sector ?? t("Tout le réseau")}
                  {formatPeriod(item.starts_at, item.ends_at) && ` · ${formatPeriod(item.starts_at, item.ends_at)}`}
                </div>
                <span className={`rounded-xl border px-2 py-1 text-xs font-normal ${STATUS_TONE[item.status]}`}>
                  {t(STATUS_LABEL[item.status])}
                </span>
              </div>
              {draft ? (
                <div className="mt-4 space-y-2">
                  <Input
                    aria-label={t("Titre de l'avis")}
                    value={value.title}
                    onChange={event => setDrafts(current => ({ ...current, [item.id]: { ...value, title: event.target.value } }))}
                    className="h-10 font-semibold"
                  />
                  <Textarea
                    aria-label={t("Texte de l'avis")}
                    value={value.body}
                    rows={6}
                    onChange={event => setDrafts(current => ({ ...current, [item.id]: { ...value, body: event.target.value } }))}
                  />
                </div>
              ) : (
                <>
                  <h3 className="mt-2 font-semibold">{item.title}</h3>
                  <p className="mt-1 whitespace-pre-line text-sm text-muted-foreground">{item.body}</p>
                </>
              )}
              <p className="mt-2 text-xs text-muted-foreground">
                {t("Information brute")} : « {item.raw_input} » · {t("rédigé par")}{" "}
                {item.drafted_by_engine === "deepseek" ? t("l'agent IA (DeepSeek)") : t("le modèle de rédaction local (IA non configurée)")}
                {item.published_at && ` · ${t("publié par")} ${item.published_by} ${t("le")} ${formatDateTime(item.published_at)}`}
              </p>
              <div className="mt-4 flex flex-wrap gap-2">
                {draft && (
                  <>
                    <Button size="sm" onClick={() => void publish(item)} disabled={busy === `pub-${item.id}`}>
                      <Send aria-hidden className="mr-2 h-4 w-4" />{t("Valider et publier")}
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      onClick={() => void run(`del-${item.id}`, async () => {
                        await deleteBroadcast(token, item.id);
                        setItems(current => current.filter(entry => entry.id !== item.id));
                      })}
                    >
                      <Trash2 aria-hidden className="mr-2 h-4 w-4" />{t("Abandonner")}
                    </Button>
                  </>
                )}
                {item.status === "PUBLISHED" && (
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => void run(`arc-${item.id}`, async () => replace(await broadcastAction(token, item.id, "archive")))}
                  >
                    <Archive aria-hidden className="mr-2 h-4 w-4" />{t("Archiver")}
                  </Button>
                )}
              </div>
            </article>
          );
        })}
      </div>
    </section>
  );
}
