import type { ReactNode } from "react";
import { BadgeCheck, LockKeyhole, MessageCircle, ShieldCheck, Smartphone, Zap } from "lucide-react";

import { t } from "@/i18n";

/**
 * Vitrine des pages de connexion (abonné et revendeur).
 *
 * Photo réelle du réseau sous un voile nuit et accroche. Aucune donnée, même
 * fictive (vente, token, solde), n'est montrée avant la connexion : elle pourrait
 * être prise pour celle d'un vrai client.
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
          <p className="max-w-md text-sm leading-6 text-white/85">{t(content.text)}</p>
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
