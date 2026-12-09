import type { ReactNode } from "react";
import { BadgeCheck, Gauge, LockKeyhole, MessageCircle, ShieldCheck, Smartphone, Zap } from "lucide-react";

import { t } from "@/i18n";

/**
 * Vitrine des pages de connexion (abonné et revendeur).
 *
 * Photo réelle du réseau sous un voile nuit, halos lumineux, accroche et une
 * carte « verre » qui montre le produit en action : un token qui part chez le
 * client (revendeur) ou le compteur en direct (abonné). Purement décorative :
 * cachée aux lecteurs d'écran sauf l'accroche, animations coupées si le
 * système demande moins de mouvement (index.css).
 */

type Variant = "reseller" | "subscriber";

const CONTENT: Record<Variant, { image: string; eyebrow: string; title: string; text: string }> = {
  reseller: {
    image: "/img/pylones-champs.jpg",
    eyebrow: "Réseau de revendeurs agréés",
    title: "Votre boutique devient un point d'énergie.",
    text: "Le client donne le code de son compteur, vous encaissez, le token signé arrive aussitôt sur son téléphone.",
  },
  subscriber: {
    image: "/img/virunga-volcan.jpg",
    eyebrow: "Espace abonné",
    title: "Votre énergie, en direct, dans votre main.",
    text: "Solde, consommation et recharge depuis votre téléphone, sans file d'attente ni code à recopier.",
  },
};

function TokenTicket() {
  return (
    <div className="vse-auth-glass vse-auth-float w-full max-w-[340px] rounded-xl p-6 text-white">
      <div className="flex items-center justify-between">
        <span className="inline-flex items-center gap-2 rounded-full bg-emerald-400/15 px-2 py-1 text-xs font-semibold uppercase tracking-wider text-emerald-300">
          <span className="vse-auth-pulse h-1.5 w-1.5 rounded-full bg-emerald-400" />
          {t("Vente réussie")}
        </span>
        <span className="font-mono text-xs text-white/55">REV-0042</span>
      </div>
      <p className="mt-4 text-xs font-semibold uppercase tracking-[.16em] text-white/55">{t("Le client reçoit")}</p>
      <p className="mt-1 flex items-baseline gap-2">
        <span className="text-2xl font-semibold tracking-tight">4,0</span>
        <span className="text-lg font-semibold text-white/70">kWh</span>
      </p>
      <p className="text-sm text-white/65">10 000 FC · {t("client du revendeur")}</p>
      <div className="vse-auth-shine mt-4 rounded-xl border border-dashed border-white/25 bg-black/25 px-4 py-2">
        <p className="truncate font-mono text-xs tracking-wide text-sky-200">4821 0937 5512 8846 3071</p>
      </div>
      <div className="mt-4 flex items-center gap-2 text-xs text-white/70">
        <MessageCircle aria-hidden className="h-4 w-4" />
        {t("Envoyé sur WhatsApp au foyer")}
      </div>
    </div>
  );
}

export function LiveMeter() {
  const bars = [38, 52, 44, 70, 62, 85, 58, 66, 48, 74, 90, 64];
  return (
    <div className="vse-auth-glass vse-auth-float w-full max-w-[340px] rounded-xl p-6 text-white">
      <div className="flex items-center justify-between">
        <span className="inline-flex items-center gap-2 rounded-full bg-emerald-400/15 px-2 py-1 text-xs font-semibold uppercase tracking-wider text-emerald-300">
          <span className="vse-auth-pulse h-1.5 w-1.5 rounded-full bg-emerald-400" />
          {t("En ligne")}
        </span>
        {/* Illustration (page publique) : aucune donnée réelle d'abonné n'est montrée ici. */}
        <span className="rounded-full bg-white/10 px-2 py-1 text-xs font-semibold uppercase tracking-wider text-white/70 ring-1 ring-white/15">
          {t("Exemple")}
        </span>
      </div>
      <p className="mt-4 text-xs font-semibold uppercase tracking-[.16em] text-white/55">{t("Solde du compteur")}</p>
      <p className="mt-1 flex items-baseline gap-2">
        <span className="text-2xl font-semibold tracking-tight">24,6</span>
        <span className="text-lg font-semibold text-white/70">kWh</span>
      </p>
      <p className="text-sm text-white/65">{t("≈ 9 jours au rythme actuel")}</p>
      <div className="mt-4 flex h-14 items-end gap-2" aria-hidden>
        {bars.map((height, index) => (
          <span
            key={index}
            className={`flex-1 rounded-t-md ${index === bars.length - 2 ? "bg-amber-300" : "bg-sky-300/70"}`}
            style={{ height: `${height}%` }}
          />
        ))}
      </div>
      <div className="mt-4 flex items-center justify-between text-xs text-white/70">
        <span className="inline-flex items-center gap-2"><Gauge aria-hidden className="h-4 w-4" />218 V · 1,2 kW</span>
        <span className="inline-flex items-center gap-2"><Zap aria-hidden className="h-4 w-4" />{t("Courant rétabli")}</span>
      </div>
    </div>
  );
}

function TrustItem({ icon, label }: { icon: ReactNode; label: string }) {
  return (
    <li className="flex items-center gap-2 text-xs font-normal text-white/75">
      <span className="flex h-7 w-7 items-center justify-center rounded-xl bg-white/10 text-sky-200">{icon}</span>
      {label}
    </li>
  );
}

export function AuthShowcase({ variant, compact = false }: { variant: Variant; compact?: boolean }) {
  const content = CONTENT[variant];
  return (
    <div className="relative isolate flex h-full min-h-full flex-col overflow-hidden bg-[#060c1a] text-white">
      <img src={content.image} alt="" aria-hidden className="absolute inset-0 -z-20 h-full w-full object-cover opacity-70" />
      <div aria-hidden className="vse-auth-veil absolute inset-0 -z-10" />
      <div aria-hidden className="vse-auth-grid absolute inset-0 -z-10" />
      <div aria-hidden className="vse-auth-glow vse-auth-glow--blue -left-24 top-1/4 -z-10 h-72 w-72" />
      <div aria-hidden className="vse-auth-glow vse-auth-glow--amber -right-16 bottom-10 -z-10 h-60 w-60" />

      <div className={`flex flex-1 flex-col ${compact ? "gap-8 p-8" : "gap-10 p-8 xl:p-14"}`}>
        <a href={variant === "reseller" ? "/revendeur" : "/"} className="flex w-fit items-center gap-2">
          <img src="/img/vse-mark.svg" alt="" className="h-11 w-11 rounded-xl bg-white/10 p-1 ring-1 ring-white/20" />
          <span>
            <span className="block text-sm font-semibold tracking-[.18em]">VIRUNGA SMART ENERGY</span>
            <span className="block text-xs tracking-[.16em] text-white/60">
              {variant === "reseller" ? t("ESPACE REVENDEUR") : t("COMPTEUR PRÉPAYÉ · NORD-KIVU")}
            </span>
          </span>
        </a>

        <div className="vse-auth-in my-auto space-y-6">
          <p className="inline-flex w-fit items-center gap-2 rounded-full border border-white/20 bg-white/10 px-4 py-1 text-xs font-semibold uppercase tracking-[.18em] text-sky-100 backdrop-blur">
            <BadgeCheck aria-hidden className="h-4 w-4" />
            {t(content.eyebrow)}
          </p>
          <h2 className={`vse-auth-title max-w-xl font-semibold leading-[1.02] tracking-[-.045em] ${compact ? "text-2xl" : "text-2xl "}`}>
            {t(content.title)}
          </h2>
          <p className="max-w-md text-sm leading-7 text-white/70">{t(content.text)}</p>
          <div aria-hidden className="pt-2">{variant === "reseller" ? <TokenTicket /> : <LiveMeter />}</div>
        </div>

        <ul className={`grid gap-4 ${compact ? "grid-cols-1" : "grid-cols-1 sm:grid-cols-3"}`}>
          {variant === "reseller" ? (
            <>
              <TrustItem icon={<ShieldCheck aria-hidden className="h-4 w-4" />} label={t("Tokens signés, infalsifiables")} />
              <TrustItem icon={<MessageCircle aria-hidden className="h-4 w-4" />} label={t("Livraison WhatsApp")} />
              <TrustItem icon={<BadgeCheck aria-hidden className="h-4 w-4" />} label={t("Dossier vérifié par Virunga")} />
            </>
          ) : (
            <>
              <TrustItem icon={<Smartphone aria-hidden className="h-4 w-4" />} label={t("Mobile money ou carte")} />
              <TrustItem icon={<LockKeyhole aria-hidden className="h-4 w-4" />} label={t("Code secret personnel")} />
              <TrustItem icon={<Zap aria-hidden className="h-4 w-4" />} label={t("Crédit livré en moins d'une minute")} />
            </>
          )}
        </ul>
      </div>
    </div>
  );
}
