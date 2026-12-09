import { useEffect, useId, useRef, useState } from "react";
import {
  ArrowLeft,
  CheckCircle2,
  ChevronDown,
  CreditCard,
  Download,
  ExternalLink,
  KeyRound,
  Loader2,
  RefreshCw,
  ShieldCheck,
  Smartphone,
  Wallet,
  XCircle,
} from "lucide-react";

import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { t } from "@/i18n";
import { formatNumber } from "@/lib/format";
import {
  ApiError,
  applyManualToken,
  downloadReceiptPdf,
  getPawaPayStatus,
  initiatePayment,
} from "@/lib/djangoEnergy";
import {
  isValidWhatsappNumber,
  normalizeWhatsappNumber,
} from "@/lib/meterValidation";
import { SecretCodeInput } from "@/components/vse/AuthFields";
import { formatKeypadInput, isCompleteKeypadCode } from "@/lib/keypadCode";

/**
 * Recharge du compteur (achat direct, cahier des charges §3.2 et §6).
 *
 * Parcours en 3 étapes, une décision par écran :
 *   1. Devise (FC ou US$, au choix de chacun) puis montant (raccourcis + montant libre,
 *      équivalence kWh en direct) ;
 *   2. Moyen de paiement (Airtel Money, Orange Money, M-Pesa, carte bancaire) ;
 *   3. Récapitulatif + PIN, puis suivi du paiement jusqu'à l'injection du crédit.
 * Le jeton manuel n'est proposé qu'en MODE SECOURS (réseau indisponible).
 * Aucun succès n'est simulé : seul le serveur confirme le crédit.
 */

type Currency = "CDF" | "USD";
// Montants rapides et bornes par devise : les bornes couvrent tous les réseaux (M-Pesa :
// 500 FC ou 0,50 US$ minimum ; 1 000 000 FC ou 400 US$ au plus, soit le même plafond).
const CURRENCIES: Record<Currency, { presets: number[]; initial: number; min: number; max: number; digits: number; symbol: string }> = {
  CDF: { presets: [500, 2500, 5000, 10000, 25000, 50000], initial: 10000, min: 500, max: 1_000_000, digits: 0, symbol: "FC" },
  USD: { presets: [0.5, 1, 2, 5, 10, 20], initial: 5, min: 0.5, max: 400, digits: 2, symbol: "US$" },
};
const PENDING_TIMEOUT_MS = 3 * 60 * 1000;
const POLL_MS = 3000;

type Method = "AIRTEL_COD" | "ORANGE_COD" | "VODACOM_MPESA_COD" | "CARD";
const METHODS: { code: Method; label: string; detail: string; tone: string }[] = [
  { code: "AIRTEL_COD", label: "Airtel Money", detail: "Mobile money · FC ou US$", tone: "bg-brand-blue/10 text-brand-blue-ink" },
  { code: "ORANGE_COD", label: "Orange Money", detail: "Mobile money · FC ou US$", tone: "bg-brand-blue/10 text-brand-blue-ink" },
  { code: "VODACOM_MPESA_COD", label: "M-Pesa", detail: "Vodacom · FC ou US$", tone: "bg-brand-blue/10 text-brand-blue-ink" },
  { code: "CARD", label: "Carte bancaire", detail: "Visa / Mastercard · US$", tone: "bg-brand-blue/10 text-brand-blue-ink" },
];

type Phase =
  | { kind: "form" }
  | { kind: "pending"; depositId: string; startedAt: number; timedOut: boolean }
  | { kind: "card"; link: string; reference: string }
  | { kind: "success"; rechargeId?: string; balanceKwh?: number; message?: string }
  | { kind: "failed"; message: string };

/** Saisie libre : chiffres seuls en FC ; en US$, une virgule (ou un point) et 2 décimales. */
function cleanAmount(raw: string, currency: Currency) {
  if (currency === "CDF") return raw.replace(/\D/g, "").slice(0, 7);
  const [whole, ...rest] = raw.replace(/\./g, ",").replace(/[^\d,]/g, "").split(",");
  return rest.length ? `${whole.slice(0, 3)},${rest.join("").slice(0, 2)}` : whole.slice(0, 3);
}

// Décimales fixes partout : « 25 000 FC », « 10,00 US$ », « 40,00 kWh » (lib/format.ts).
const nf = (value: number, digits = 2) => formatNumber(value, digits);

function StepIndicator({ step }: { step: 1 | 2 | 3 }) {
  const labels = [t("Montant"), t("Paiement"), t("Confirmation")];
  return (
    <ol className="mt-4 grid grid-cols-3 gap-2" aria-label={t("Étapes de la recharge")}>
      {labels.map((label, index) => {
        const number = index + 1;
        const state = number < step ? "done" : number === step ? "current" : "todo";
        return (
          <li key={label} aria-current={state === "current" ? "step" : undefined} className="flex flex-col gap-2">
            <span className={`h-1.5 rounded-full ${state === "todo" ? "bg-muted" : "bg-brand-blue"}`} />
            <span className={`text-xs ${state === "current" ? "font-semibold text-foreground" : "text-muted-foreground"}`}>
              {number}. {label}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

export function RechargePanel({
  token,
  onDone,
  cdfPerUsd,
  cdfPerKwh,
}: {
  token?: string | null;
  onDone: () => void;
  cdfPerUsd?: number;
  cdfPerKwh?: number;
}) {
  const uid = useId().replace(/:/g, "");
  const rateUsd = cdfPerUsd && cdfPerUsd > 0 ? cdfPerUsd : 2500;
  const rateKwh = cdfPerKwh && cdfPerKwh > 0 ? cdfPerKwh : 625;  // 40 kWh = 25 000 FC = 10 US$

  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [currency, setCurrency] = useState<Currency>("CDF");
  const [amount, setAmount] = useState(CURRENCIES.CDF.initial);
  const [customAmount, setCustomAmount] = useState("");
  const [method, setMethod] = useState<Method>("AIRTEL_COD");
  const [phone, setPhone] = useState("");
  const [pin, setPin] = useState("");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [phase, setPhase] = useState<Phase>({ kind: "form" });
  const [lockedUntil, setLockedUntil] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [receiptBusy, setReceiptBusy] = useState(false);
  const [tokenOpen, setTokenOpen] = useState(false);
  const [tokenValue, setTokenValue] = useState("");
  const [tokenBusy, setTokenBusy] = useState(false);
  const [tokenMessage, setTokenMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const onDoneRef = useRef(onDone);
  onDoneRef.current = onDone;

  const unit = CURRENCIES[currency];
  // Montant choisi, dans la devise choisie : c'est EXACTEMENT ce qui est envoyé au serveur.
  const effectiveAmount = customAmount ? Number(customAmount.replace(",", ".")) : amount;
  const amountCdf = currency === "CDF" ? effectiveAmount : effectiveAmount * rateUsd;
  const kwh = amountCdf / rateKwh;
  const usd = currency === "USD" ? effectiveAmount : amountCdf / rateUsd;
  const isCard = method === "CARD";
  // La carte est toujours débitée en US$ ; le mobile money dans la devise choisie.
  const chargedUsd = isCard || currency === "USD";
  const money = (value: number, cur: Currency) => `${nf(value, CURRENCIES[cur].digits)} ${CURRENCIES[cur].symbol}`;
  const charged = chargedUsd ? money(usd, "USD") : money(effectiveAmount, "CDF");
  const chooseCurrency = (next: Currency) => {
    setCurrency(next);
    setAmount(CURRENCIES[next].initial);
    setCustomAmount("");
    setErrors({});
  };
  const methodInfo = METHODS.find(item => item.code === method)!;

  // Horloge : compte à rebours du verrouillage et durée d'attente du paiement.
  useEffect(() => {
    if (!lockedUntil && phase.kind !== "pending") return;
    const timer = window.setInterval(() => {
      const current = Date.now();
      setNow(current);
      if (lockedUntil && current >= lockedUntil) setLockedUntil(null);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [lockedUntil, phase.kind]);

  // Suivi du dépôt mobile money : interrogation serveur (qui interroge PawaPay),
  // arrêtée au résultat final ou après 3 minutes (pas de sondage infini).
  const pendingId = phase.kind === "pending" && !phase.timedOut ? phase.depositId : null;
  const pendingStart = phase.kind === "pending" ? phase.startedAt : 0;
  useEffect(() => {
    if (!pendingId || !token) return;
    let stopped = false;
    const tick = async () => {
      if (Date.now() - pendingStart > PENDING_TIMEOUT_MS) {
        setPhase(current => (current.kind === "pending" ? { ...current, timedOut: true } : current));
        return;
      }
      try {
        const result = await getPawaPayStatus(token, pendingId);
        if (stopped) return;
        if (result.applied) {
          setPhase({ kind: "success", rechargeId: result.recharge_id ? String(result.recharge_id) : undefined,
                     balanceKwh: result.balance_kwh, message: result.customer_message });
          // Message bref qui se ferme seul : l'abonné le voit même s'il a changé d'écran.
          toast.success(t("Recharge confirmée"), { description: t("Asante ! Votre recharge est confirmée") });
          onDoneRef.current();
        } else if (result.failed) {
          setPhase({ kind: "failed", message: result.detail || t("Paiement refusé par le réseau.") });
        }
      } catch {
        // Erreur passagère (réseau) : on réessaie au prochain tour, sans alarmer l'abonné.
      }
    };
    void tick();
    const timer = window.setInterval(tick, POLL_MS);
    return () => {
      stopped = true;
      window.clearInterval(timer);
    };
  }, [pendingId, pendingStart, token]);

  // Lecteurs d'écran : à chaque changement d'étape, le focus revient au titre.
  // Jamais au premier affichage (la page ne doit pas sauter vers ce panneau).
  const mounted = useRef(false);
  useEffect(() => {
    if (!mounted.current) {
      mounted.current = true;
      return;
    }
    headingRef.current?.focus({ preventScroll: true });
  }, [step, phase.kind]);

  const validateAmount = () => {
    if (!Number.isFinite(effectiveAmount) || effectiveAmount < unit.min || effectiveAmount > unit.max) {
      setErrors({ amount: t("Montant entre {min} et {max}.", { min: money(unit.min, currency), max: money(unit.max, currency) }) });
      return false;
    }
    setErrors({});
    return true;
  };
  const validateMethod = () => {
    if (!isCard && !isValidWhatsappNumber(phone)) {
      setErrors({ phone: t("Numéro mobile money invalide (ex. 0993 456 789).") });
      return false;
    }
    setErrors({});
    return true;
  };

  const reset = () => {
    setPhase({ kind: "form" });
    setStep(1);
    setPin("");
    setErrors({});
  };

  const pay = async () => {
    if (!token || busy || lockedUntil) return;
    if (pin.length < 4) {
      setErrors({ pin: t("Saisissez votre code secret (8 caractères).") });
      return;
    }
    setBusy(true);
    setErrors({});
    try {
      if (isCard) {
        const result = await initiatePayment(token, "flutterwave", effectiveAmount, currency, { secretCode: pin });
        if (result.link) {
          window.open(result.link, "_blank", "noopener");
          setPhase({ kind: "card", link: result.link, reference: result.tx_ref ?? "" });
        } else {
          setPhase({ kind: "failed", message: result.detail || t("Page de paiement indisponible.") });
        }
      } else {
        const result = await initiatePayment(token, "pawapay", effectiveAmount, currency, {
          secretCode: pin,
          phoneNumber: phone.replace(/\D/g, ""),
          network: method,
        });
        if (result.accepted && result.deposit_id) {
          setPhase({ kind: "pending", depositId: result.deposit_id, startedAt: Date.now(), timedOut: false });
        } else {
          setPhase({ kind: "failed", message: result.detail || t("Le dépôt n'a pas été accepté.") });
        }
      }
      setPin("");
    } catch (cause) {
      setPin("");
      if (cause instanceof ApiError && cause.code?.startsWith("secret_")) {
        if (cause.code === "secret_locked" && cause.retryAfter) {
          const lockedAt = Date.now();
          setNow(lockedAt);
          setLockedUntil(lockedAt + cause.retryAfter * 1000);
        }
        setErrors({ pin: cause.message });
      } else if (cause instanceof ApiError && cause.status === 503) {
        setPhase({ kind: "failed", message: t("Paiement en ligne momentanément indisponible (prestataire non configuré). Aucun montant n'a été débité.") });
      } else {
        setPhase({ kind: "failed", message: cause instanceof Error ? cause.message : t("Paiement impossible.") });
      }
    } finally {
      setBusy(false);
    }
  };

  const downloadReceipt = async (rechargeId: string) => {
    if (!token) return;
    setReceiptBusy(true);
    try {
      const blob = await downloadReceiptPdf(token, rechargeId);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `recu-${rechargeId}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } finally {
      setReceiptBusy(false);
    }
  };

  const applyToken = async () => {
    if (!token || !isCompleteKeypadCode(tokenValue)) return;
    setTokenBusy(true);
    setTokenMessage(null);
    try {
      const result = await applyManualToken(token, tokenValue.trim());
      setTokenMessage({ ok: true, text: t("Code accepté : +{kwh} kWh. Nouveau solde : {bal} kWh.", { kwh: nf(result.energy_kwh), bal: nf(result.balance_kwh) }) });
      setTokenValue("");
      onDone();
    } catch (cause) {
      setTokenMessage({ ok: false, text: cause instanceof Error ? cause.message : t("Code invalide.") });
    } finally {
      setTokenBusy(false);
    }
  };

  const lockSeconds = lockedUntil ? Math.max(0, Math.ceil((lockedUntil - now) / 1000)) : 0;
  const summary = (
    <p className="text-sm text-muted-foreground">
      ≈ <strong className="text-foreground">{nf(kwh)} kWh</strong> · {currency === "CDF" ? money(usd, "USD") : money(amountCdf, "CDF")}
    </p>
  );

  // ----- Écrans de suivi --------------------------------------------------
  const statusScreen = (() => {
    if (phase.kind === "pending") {
      // « now » avance chaque seconde : juste après le départ il peut précéder startedAt.
      const elapsed = Math.max(0, Math.floor((now - phase.startedAt) / 1000));
      return (
        <div className="mt-6 space-y-4" aria-live="polite">
          <div className="flex items-start gap-2 rounded-xl border border-border bg-muted/40 p-4">
            {phase.timedOut ? <RefreshCw aria-hidden className="mt-1 h-6 w-6" /> : <Loader2 aria-hidden className="mt-1 h-6 w-6 animate-spin" />}
            <div>
              <p className="font-semibold">
                {phase.timedOut ? t("Toujours en attente de confirmation") : t("Validez le paiement sur votre téléphone")}
              </p>
              <p className="mt-1 text-sm text-muted-foreground">
                {phase.timedOut
                  ? t("Le réseau n'a pas encore confirmé. Si vous avez validé, le crédit arrivera automatiquement ; vous pouvez revérifier.")
                  : t("{op} vous envoie une demande : saisissez votre code secret mobile money pour autoriser {amount}.", { op: methodInfo.label, amount: charged })}
              </p>
              <p className="mt-2 font-mono text-xs text-muted-foreground">
                {t("Réf.")} {phase.depositId.slice(-8)} · {Math.floor(elapsed / 60)}:{String(elapsed % 60).padStart(2, "0")}
              </p>
            </div>
          </div>
          <ol className="space-y-2 text-sm">
            <li className="flex items-center gap-2"><CheckCircle2 aria-hidden className="h-4 w-4" />{t("Demande envoyée à l'opérateur")}</li>
            <li className="flex items-center gap-2"><Loader2 aria-hidden className={`h-4 w-4 ${phase.timedOut ? "" : "animate-spin"} text-muted-foreground`} />{t("Confirmation du paiement")}</li>
            <li className="flex items-center gap-2 text-muted-foreground"><span className="inline-block h-4 w-4 rounded-full border border-border" />{t("Crédit injecté dans le compteur (< 1 min)")}</li>
          </ol>
          <div className="flex flex-wrap gap-2">
            {phase.timedOut && (
              <Button type="button" onClick={() => setPhase({ ...phase, startedAt: Date.now(), timedOut: false })} className="min-h-11 bg-brand-blue">
                <RefreshCw aria-hidden className="mr-2 h-4 w-4" />{t("Vérifier à nouveau")}
              </Button>
            )}
            <Button type="button" variant="outline" onClick={reset} className="min-h-11">{t("Nouvelle recharge")}</Button>
          </div>
        </div>
      );
    }
    if (phase.kind === "card") {
      return (
        <div className="mt-6 space-y-4" aria-live="polite">
          <div className="rounded-xl border border-border bg-muted/40 p-4">
            <p className="font-semibold">{t("Terminez le paiement sur la page sécurisée")}</p>
            <p className="mt-1 text-sm text-muted-foreground">
              {t("La page Flutterwave s'est ouverte dans un nouvel onglet ({usd} US$). Le crédit est ajouté dès que Flutterwave confirme le paiement à notre serveur.", { usd: nf(usd) })}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button type="button" asChild className="min-h-11 bg-brand-blue">
              <a href={phase.link} target="_blank" rel="noopener noreferrer"><ExternalLink aria-hidden className="mr-2 h-4 w-4" />{t("Rouvrir la page de paiement")}</a>
            </Button>
            <Button type="button" variant="outline" onClick={() => { onDone(); reset(); }} className="min-h-11">{t("J'ai terminé")}</Button>
          </div>
        </div>
      );
    }
    if (phase.kind === "success") {
      return (
        <div className="vse-pop-in mt-6 space-y-4 text-center" aria-live="polite">
          <CheckCircle2 aria-hidden className="mx-auto h-14 w-14 text-success-ink" />
          <div>
            <p className="text-lg font-semibold">{t("Asante ! Votre recharge est confirmée")}</p>
            <p className="mt-1 text-sm text-muted-foreground">
              +{nf(kwh)} kWh · {charged}
              {phase.balanceKwh !== undefined && <> — {t("nouveau solde")} <strong className="text-foreground">{nf(phase.balanceKwh)} kWh</strong></>}
            </p>
            <p className="mt-1 text-xs text-muted-foreground">{t("Le compteur reçoit le crédit à sa prochaine transmission (moins d'une minute).")}</p>
          </div>
          <div className="flex flex-wrap justify-center gap-2">
            {phase.rechargeId && (
              <Button type="button" variant="outline" disabled={receiptBusy} onClick={() => downloadReceipt(phase.rechargeId!)} className="min-h-11">
                <Download aria-hidden className="mr-2 h-4 w-4" />{t("Télécharger le reçu PDF")}
              </Button>
            )}
            <Button type="button" onClick={reset} className="min-h-11 bg-brand-blue">{t("Nouvelle recharge")}</Button>
          </div>
        </div>
      );
    }
    if (phase.kind === "failed") {
      return (
        <div className="mt-6 space-y-4" role="alert">
          <div className="flex items-start gap-2 rounded-xl border border-red-500/40 bg-red-500/5 p-4">
            <XCircle aria-hidden className="mt-1 h-6 w-6 shrink-0" />
            <div>
              <p className="font-semibold">{t("Paiement non abouti")}</p>
              <p className="mt-1 text-sm text-muted-foreground">{phase.message}</p>
            </div>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button type="button" onClick={() => { setPhase({ kind: "form" }); setStep(3); }} className="min-h-11 bg-brand-blue">{t("Réessayer")}</Button>
            <Button type="button" variant="outline" onClick={reset} className="min-h-11">{t("Modifier la recharge")}</Button>
          </div>
        </div>
      );
    }
    return null;
  })();

  return (
    <section aria-labelledby={`${uid}-title`} className="vse-card rounded-xl border border-border bg-card p-4 shadow-sm sm:p-6">
      <div className="flex items-start gap-2">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-blue/10 text-brand-blue-ink">
          <Wallet aria-hidden className="h-5 w-5" />
        </span>
        <div>
          <h2 id={`${uid}-title`} ref={headingRef} tabIndex={-1} className="text-lg font-semibold outline-none">
            {t("Recharger mon compteur")}
          </h2>
          <p className="text-sm text-muted-foreground">{t("Le crédit est injecté directement dans le compteur, sans code à recopier.")}</p>
        </div>
      </div>

      {statusScreen ?? (
        <>
          <StepIndicator step={step} />

          {step === 1 && (
            <fieldset className="mt-6">
              <legend className="text-sm font-semibold">{t("Combien voulez-vous recharger ?")}</legend>
              <div role="radiogroup" aria-label={t("Devise du paiement")} className="mt-4 inline-flex rounded-xl border border-border bg-muted/50 p-1">
                {(["CDF", "USD"] as Currency[]).map(code => (
                  <button key={code} type="button" role="radio" aria-checked={currency === code} onClick={() => chooseCurrency(code)}
                    className={`min-h-10 rounded-xl px-4 text-sm font-semibold transition ${currency === code ? "bg-card text-foreground shadow-sm ring-1 ring-brand-blue" : "text-muted-foreground hover:text-foreground"}`}>
                    {code === "CDF" ? t("Francs (FC)") : t("Dollars (US$)")}
                  </button>
                ))}
              </div>
              <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3">
                {unit.presets.map(value => {
                  const selected = !customAmount && amount === value;
                  return (
                    <label key={value} className={`flex min-h-16 cursor-pointer flex-col justify-center rounded-xl border px-4 py-2 transition ${selected ? "border-brand-blue bg-brand-blue/10 ring-1 ring-brand-blue" : "border-border hover:bg-muted"}`}>
                      <input type="radio" name={`${uid}-amount`} value={value} checked={selected}
                        onChange={() => { setAmount(value); setCustomAmount(""); setErrors({}); }} className="sr-only" />
                      <span className="text-sm font-semibold">{money(value, currency)}</span>
                      <span className="text-xs text-muted-foreground">
                        ≈ {nf((currency === "CDF" ? value : value * rateUsd) / rateKwh)} kWh · {currency === "CDF" ? money(value / rateUsd, "USD") : money(value * rateUsd, "CDF")}
                      </span>
                    </label>
                  );
                })}
              </div>
              <div className="mt-4">
                <Label htmlFor={`${uid}-custom`} className="text-sm">{currency === "CDF" ? t("Autre montant (FC)") : t("Autre montant (US$)")}</Label>
                <Input id={`${uid}-custom`} inputMode={currency === "CDF" ? "numeric" : "decimal"} value={customAmount}
                  onChange={event => { setCustomAmount(cleanAmount(event.target.value, currency)); setErrors({}); }}
                  aria-invalid={Boolean(errors.amount)} aria-describedby={errors.amount ? `${uid}-amount-error` : undefined}
                  className="mt-2 h-12 text-base" placeholder={currency === "CDF" ? t("Ex. 15 000") : t("Ex. 7,50")} />
                {errors.amount && (
                  <p id={`${uid}-amount-error`} className="mt-2 flex items-start gap-2 text-xs text-danger-ink">
                    <XCircle aria-hidden className="h-4 w-4" />
                    {errors.amount}
                  </p>
                )}
              </div>
              <div className="mt-4 flex items-center justify-between gap-2">
                {summary}
                <Button type="button" onClick={() => validateAmount() && setStep(2)} className="min-h-11 bg-brand-blue px-6">{t("Continuer")}</Button>
              </div>
            </fieldset>
          )}

          {step === 2 && (
            <fieldset className="mt-6">
              <legend className="text-sm font-semibold">{t("Comment voulez-vous payer ?")}</legend>
              <div className="mt-4 grid gap-2 sm:grid-cols-2">
                {METHODS.map(item => {
                  const selected = method === item.code;
                  return (
                    <label key={item.code} className={`flex min-h-14 cursor-pointer items-center gap-2 rounded-xl border px-4 py-2 transition ${selected ? "border-brand-blue bg-brand-blue/10 ring-1 ring-brand-blue" : "border-border hover:bg-muted"}`}>
                      <input type="radio" name={`${uid}-method`} value={item.code} checked={selected}
                        onChange={() => { setMethod(item.code); setErrors({}); }} className="sr-only" />
                      {/* Icône du moyen de paiement : téléphone (mobile money) ou carte bancaire. */}
                      <span className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl ${item.tone}`}>
                        {item.code === "CARD" ? <CreditCard aria-hidden className="h-5 w-5" /> : <Smartphone aria-hidden className="h-5 w-5" />}
                      </span>
                      <span>
                        <span className="block text-sm font-semibold">{item.label}</span>
                        <span className="block text-xs text-muted-foreground">{t(item.detail)}</span>
                      </span>
                    </label>
                  );
                })}
              </div>
              {!isCard ? (
                <div className="mt-4">
                  <Label htmlFor={`${uid}-phone`} className="text-sm">{t("Numéro {op}", { op: methodInfo.label })}</Label>
                  <Input id={`${uid}-phone`} type="tel" inputMode="tel" autoComplete="tel" value={phone}
                    onChange={event => { setPhone(normalizeWhatsappNumber(event.target.value)); setErrors({}); }}
                    aria-invalid={Boolean(errors.phone)} aria-describedby={`${uid}-phone-help`}
                    className="mt-2 h-12 font-mono text-base" placeholder="0993 456 789" />
                  <p id={`${uid}-phone-help`} className={`mt-2 flex items-start gap-2 text-xs ${errors.phone ? "text-danger-ink" : "text-muted-foreground"}`}>
                    {errors.phone && <XCircle aria-hidden className="h-4 w-4" />}
                    {errors.phone || t("Vous recevrez une demande de confirmation sur ce téléphone.")}
                  </p>
                </div>
              ) : (
                <p className="mt-4 rounded-xl bg-muted/50 p-4 text-sm text-muted-foreground">
                  {t("Vous serez redirigé vers la page sécurisée Flutterwave. Montant débité : {usd} US$.", { usd: nf(usd, 2) })}
                </p>
              )}
              <div className="mt-4 flex justify-between gap-2">
                <Button type="button" variant="ghost" onClick={() => setStep(1)} className="min-h-11"><ArrowLeft aria-hidden className="mr-2 h-4 w-4" />{t("Retour")}</Button>
                <Button type="button" onClick={() => validateMethod() && setStep(3)} className="min-h-11 bg-brand-blue px-6">{t("Continuer")}</Button>
              </div>
            </fieldset>
          )}

          {step === 3 && (
            <form noValidate onSubmit={event => { event.preventDefault(); void pay(); }} className="mt-6 space-y-4">
              <dl className="divide-y divide-border rounded-xl border border-border text-sm">
                {[
                  [t("Montant"), isCard && currency === "CDF" ? `${charged} (${money(effectiveAmount, "CDF")})` : charged],
                  [t("Énergie créditée"), `≈ ${nf(kwh)} kWh`],
                  [t("Moyen de paiement"), isCard ? methodInfo.label : `${methodInfo.label} · ${phone}`],
                  [t("Destination"), t("Mon compteur")],
                ].map(([label, value]) => (
                  <div key={label} className="flex justify-between gap-2 px-4 py-4">
                    <dt className="text-muted-foreground">{label}</dt>
                    <dd className="text-right font-semibold">{value}</dd>
                  </div>
                ))}
              </dl>
              <SecretCodeInput
                id={`${uid}-pin`}
                label={t("Votre code secret pour valider la recharge")}
                value={pin}
                onChange={setPin}
                mode="login"
                error={
                  errors.pin
                    ? lockedUntil ? `${errors.pin} (${Math.floor(lockSeconds / 60)}:${String(lockSeconds % 60).padStart(2, "0")})` : errors.pin
                    : undefined
                }
                hint={t("Le code secret de votre espace abonné (8 caractères), vérifié par le serveur.")}
              />
              <div className="flex justify-between gap-2">
                <Button type="button" variant="ghost" onClick={() => setStep(2)} className="min-h-11"><ArrowLeft aria-hidden className="mr-2 h-4 w-4" />{t("Retour")}</Button>
                <Button type="submit" disabled={busy || Boolean(lockedUntil)} aria-busy={busy} className="min-h-12 flex-1 bg-brand-blue text-sm font-semibold sm:flex-none sm:px-8">
                  {busy ? (
                    <Loader2 aria-hidden className="h-5 w-5 animate-spin" />
                  ) : isCard ? (
                    <CreditCard aria-hidden className="h-5 w-5" />
                  ) : (
                    <Smartphone aria-hidden className="h-5 w-5" />
                  )}
                  {busy ? t("Paiement en cours…") : t("Payer {v}", { v: charged })}
                </Button>
              </div>
            </form>
          )}
        </>
      )}

      {/* Mode secours : jeton manuel, UNIQUEMENT si le réseau du compteur est coupé. */}
      <div className="mt-6 border-t border-border pt-4">
        <button type="button" onClick={() => setTokenOpen(open => !open)} aria-expanded={tokenOpen} aria-controls={`${uid}-token`}
          className="flex min-h-11 w-full items-center justify-between gap-2 text-left text-sm font-semibold text-muted-foreground hover:text-foreground">
          <span className="flex items-center gap-2"><KeyRound aria-hidden className="h-4 w-4" />{t("Mode secours : taper un code de recharge")}</span>
          <ChevronDown aria-hidden className={`h-4 w-4 transition-transform ${tokenOpen ? "rotate-180" : ""}`} />
        </button>
        {tokenOpen && (
          <div id={`${uid}-token`} className="mt-2 space-y-2">
            <p className="text-xs text-muted-foreground">{t("À utiliser seulement si le compteur n'a pas reçu le crédit (coupure réseau) : tapez les 20 chiffres reçus par message après votre paiement ou obtenus chez un revendeur. Chaque code ne crédite qu'une fois.")}</p>
            <Label htmlFor={`${uid}-token-input`} className="block text-sm">{t("Code de recharge (20 chiffres)")}</Label>
            <div className="flex gap-2">
              <Input id={`${uid}-token-input`} value={tokenValue} onChange={event => setTokenValue(formatKeypadInput(event.target.value))}
                inputMode="numeric" autoComplete="off" placeholder="1234 5678 9012 3456 7890" className="h-11 font-mono tracking-wider" />
              <Button type="button" disabled={tokenBusy || !isCompleteKeypadCode(tokenValue)} onClick={applyToken} variant="outline" className="h-11">{t("Appliquer")}</Button>
            </div>
            {tokenMessage && (
              <p role={tokenMessage.ok ? "status" : "alert"} className={`flex items-start gap-2 text-xs ${tokenMessage.ok ? "text-success-ink" : "text-danger-ink"}`}>
                {tokenMessage.ok ? <CheckCircle2 aria-hidden className="h-4 w-4" /> : <XCircle aria-hidden className="h-4 w-4" />}
                {tokenMessage.text}
              </p>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
