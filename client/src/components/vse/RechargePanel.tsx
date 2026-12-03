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

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { t, intlLocale } from "@/i18n";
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

/**
 * Recharge du compteur (achat direct, cahier des charges §3.2 et §6).
 *
 * Parcours en 3 étapes, une décision par écran :
 *   1. Montant (raccourcis + montant libre, équivalence kWh / US$ en direct) ;
 *   2. Moyen de paiement (Airtel Money, Orange Money, M-Pesa, carte bancaire) ;
 *   3. Récapitulatif + PIN, puis suivi du paiement jusqu'à l'injection du crédit.
 * Le jeton manuel n'est proposé qu'en MODE SECOURS (réseau indisponible).
 * Aucun succès n'est simulé : seul le serveur confirme le crédit.
 */

const PRESETS = [2500, 5000, 10000, 20000, 50000];
const MIN_CDF = 500;
const MAX_CDF = 1_000_000;
const PENDING_TIMEOUT_MS = 3 * 60 * 1000;
const POLL_MS = 3000;

type Method = "AIRTEL_COD" | "ORANGE_COD" | "VODACOM_MPESA_COD" | "CARD";
const METHODS: { code: Method; label: string; detail: string; tone: string }[] = [
  { code: "AIRTEL_COD", label: "Airtel Money", detail: "Mobile money · FC", tone: "bg-red-600" },
  { code: "ORANGE_COD", label: "Orange Money", detail: "Mobile money · FC", tone: "bg-orange-500" },
  { code: "VODACOM_MPESA_COD", label: "M-Pesa", detail: "Vodacom · FC", tone: "bg-emerald-600" },
  { code: "CARD", label: "Carte bancaire", detail: "Visa / Mastercard · US$", tone: "bg-slate-800" },
];

type Phase =
  | { kind: "form" }
  | { kind: "pending"; depositId: string; startedAt: number; timedOut: boolean }
  | { kind: "card"; link: string; reference: string }
  | { kind: "success"; rechargeId?: string; balanceKwh?: number; message?: string }
  | { kind: "failed"; message: string };

const nf = (value: number, digits = 2) =>
  new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: digits }).format(value);

function StepIndicator({ step }: { step: 1 | 2 | 3 }) {
  const labels = [t("Montant"), t("Paiement"), t("Confirmation")];
  return (
    <ol className="mt-4 grid grid-cols-3 gap-2" aria-label={t("Étapes de la recharge")}>
      {labels.map((label, index) => {
        const number = index + 1;
        const state = number < step ? "done" : number === step ? "current" : "todo";
        return (
          <li key={label} aria-current={state === "current" ? "step" : undefined} className="flex flex-col gap-1.5">
            <span className={`h-1.5 rounded-full ${state === "todo" ? "bg-muted" : "bg-brand-blue"}`} />
            <span className={`text-xs ${state === "current" ? "font-bold text-foreground" : "text-muted-foreground"}`}>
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
  const rateKwh = cdfPerKwh && cdfPerKwh > 0 ? cdfPerKwh : 2500;

  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [amount, setAmount] = useState(10000);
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

  const effectiveAmount = customAmount ? Number(customAmount) : amount;
  const kwh = effectiveAmount / rateKwh;
  const usd = effectiveAmount / rateUsd;
  const isCard = method === "CARD";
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
    if (!Number.isFinite(effectiveAmount) || effectiveAmount < MIN_CDF || effectiveAmount > MAX_CDF) {
      setErrors({ amount: t("Montant entre {min} et {max} FC.", { min: nf(MIN_CDF, 0), max: nf(MAX_CDF, 0) }) });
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
        const result = await initiatePayment(token, "flutterwave", effectiveAmount, { secretCode: pin });
        if (result.link) {
          window.open(result.link, "_blank", "noopener");
          setPhase({ kind: "card", link: result.link, reference: result.tx_ref ?? "" });
        } else {
          setPhase({ kind: "failed", message: result.detail || t("Page de paiement indisponible.") });
        }
      } else {
        const result = await initiatePayment(token, "pawapay", effectiveAmount, {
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
    if (!token || !tokenValue.trim()) return;
    setTokenBusy(true);
    setTokenMessage(null);
    try {
      const result = await applyManualToken(token, tokenValue.trim());
      setTokenMessage({ ok: true, text: t("Jeton accepté : +{kwh} kWh. Nouveau solde : {bal} kWh.", { kwh: nf(result.energy_kwh), bal: nf(result.balance_kwh) }) });
      setTokenValue("");
      onDone();
    } catch (cause) {
      setTokenMessage({ ok: false, text: cause instanceof Error ? cause.message : t("Jeton invalide.") });
    } finally {
      setTokenBusy(false);
    }
  };

  const lockSeconds = lockedUntil ? Math.max(0, Math.ceil((lockedUntil - now) / 1000)) : 0;
  const summary = (
    <p className="text-sm text-muted-foreground">
      ≈ <strong className="text-foreground">{nf(kwh)} kWh</strong> · {nf(usd)} US$
    </p>
  );

  // ----- Écrans de suivi --------------------------------------------------
  const statusScreen = (() => {
    if (phase.kind === "pending") {
      const elapsed = Math.floor((now - phase.startedAt) / 1000);
      return (
        <div className="mt-5 space-y-4" aria-live="polite">
          <div className="flex items-start gap-3 rounded-xl border border-border bg-muted/40 p-4">
            {phase.timedOut ? <RefreshCw className="mt-0.5 h-6 w-6 text-amber-600" /> : <Loader2 className="mt-0.5 h-6 w-6 animate-spin text-brand-blue-ink" />}
            <div>
              <p className="font-semibold">
                {phase.timedOut ? t("Toujours en attente de confirmation") : t("Validez le paiement sur votre téléphone")}
              </p>
              <p className="mt-1 text-sm text-muted-foreground">
                {phase.timedOut
                  ? t("Le réseau n'a pas encore confirmé. Si vous avez validé, le crédit arrivera automatiquement ; vous pouvez revérifier.")
                  : t("{op} vous envoie une demande : saisissez votre code secret mobile money pour autoriser {amount} FC.", { op: methodInfo.label, amount: nf(effectiveAmount, 0) })}
              </p>
              <p className="mt-2 font-mono text-xs text-muted-foreground">
                {t("Réf.")} {phase.depositId.slice(-8)} · {Math.floor(elapsed / 60)}:{String(elapsed % 60).padStart(2, "0")}
              </p>
            </div>
          </div>
          <ol className="space-y-2 text-sm">
            <li className="flex items-center gap-2"><CheckCircle2 className="h-4 w-4 text-emerald-600" />{t("Demande envoyée à l'opérateur")}</li>
            <li className="flex items-center gap-2"><Loader2 className={`h-4 w-4 ${phase.timedOut ? "" : "animate-spin"} text-muted-foreground`} />{t("Confirmation du paiement")}</li>
            <li className="flex items-center gap-2 text-muted-foreground"><span className="inline-block h-4 w-4 rounded-full border border-border" />{t("Crédit injecté dans le compteur (< 1 min)")}</li>
          </ol>
          <div className="flex flex-wrap gap-2">
            {phase.timedOut && (
              <Button type="button" onClick={() => setPhase({ ...phase, startedAt: Date.now(), timedOut: false })} className="min-h-11 bg-brand-blue">
                <RefreshCw className="mr-2 h-4 w-4" />{t("Vérifier à nouveau")}
              </Button>
            )}
            <Button type="button" variant="outline" onClick={reset} className="min-h-11">{t("Nouvelle recharge")}</Button>
          </div>
        </div>
      );
    }
    if (phase.kind === "card") {
      return (
        <div className="mt-5 space-y-4" aria-live="polite">
          <div className="rounded-xl border border-border bg-muted/40 p-4">
            <p className="font-semibold">{t("Terminez le paiement sur la page sécurisée")}</p>
            <p className="mt-1 text-sm text-muted-foreground">
              {t("La page Flutterwave s'est ouverte dans un nouvel onglet ({usd} US$). Le crédit est ajouté dès que Flutterwave confirme le paiement à notre serveur.", { usd: nf(usd) })}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button type="button" asChild className="min-h-11 bg-brand-blue">
              <a href={phase.link} target="_blank" rel="noopener noreferrer"><ExternalLink className="mr-2 h-4 w-4" />{t("Rouvrir la page de paiement")}</a>
            </Button>
            <Button type="button" variant="outline" onClick={() => { onDone(); reset(); }} className="min-h-11">{t("J'ai terminé")}</Button>
          </div>
        </div>
      );
    }
    if (phase.kind === "success") {
      return (
        <div className="mt-5 space-y-4 text-center" aria-live="polite">
          <CheckCircle2 className="mx-auto h-14 w-14 text-emerald-600" />
          <div>
            <p className="text-xl font-black">{t("Recharge réussie")}</p>
            <p className="mt-1 text-sm text-muted-foreground">
              +{nf(kwh)} kWh · {nf(effectiveAmount, 0)} FC
              {phase.balanceKwh !== undefined && <> — {t("nouveau solde")} <strong className="text-foreground">{nf(phase.balanceKwh)} kWh</strong></>}
            </p>
            <p className="mt-1 text-xs text-muted-foreground">{t("Le compteur reçoit le crédit à sa prochaine transmission (moins d'une minute).")}</p>
          </div>
          <div className="flex flex-wrap justify-center gap-2">
            {phase.rechargeId && (
              <Button type="button" variant="outline" disabled={receiptBusy} onClick={() => downloadReceipt(phase.rechargeId!)} className="min-h-11">
                <Download className="mr-2 h-4 w-4" />{t("Télécharger le reçu PDF")}
              </Button>
            )}
            <Button type="button" onClick={reset} className="min-h-11 bg-brand-blue">{t("Nouvelle recharge")}</Button>
          </div>
        </div>
      );
    }
    if (phase.kind === "failed") {
      return (
        <div className="mt-5 space-y-4" role="alert">
          <div className="flex items-start gap-3 rounded-xl border border-red-500/40 bg-red-500/5 p-4">
            <XCircle className="mt-0.5 h-6 w-6 shrink-0 text-red-600" />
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
    <section aria-labelledby={`${uid}-title`} className="vse-card rounded-2xl border border-border bg-card p-4 shadow-sm sm:p-6">
      <div className="flex items-start gap-3">
        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-brand-blue/10 text-brand-blue-ink">
          <Wallet className="h-5 w-5" />
        </span>
        <div>
          <h2 id={`${uid}-title`} ref={headingRef} tabIndex={-1} className="text-lg font-bold outline-none">
            {t("Recharger mon compteur")}
          </h2>
          <p className="text-sm text-muted-foreground">{t("Le crédit est injecté directement dans le compteur, sans code à recopier.")}</p>
        </div>
      </div>

      {statusScreen ?? (
        <>
          <StepIndicator step={step} />

          {step === 1 && (
            <fieldset className="mt-5">
              <legend className="text-sm font-semibold">{t("Combien voulez-vous recharger ?")}</legend>
              <div className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3">
                {PRESETS.map(value => {
                  const selected = !customAmount && amount === value;
                  return (
                    <label key={value} className={`flex min-h-16 cursor-pointer flex-col justify-center rounded-xl border px-3 py-2 transition ${selected ? "border-brand-blue bg-brand-blue/10 ring-1 ring-brand-blue" : "border-border hover:bg-muted"}`}>
                      <input type="radio" name={`${uid}-amount`} value={value} checked={selected}
                        onChange={() => { setAmount(value); setCustomAmount(""); setErrors({}); }} className="sr-only" />
                      <span className="text-base font-bold">{nf(value, 0)} FC</span>
                      <span className="text-xs text-muted-foreground">≈ {nf(value / rateKwh)} kWh · {nf(value / rateUsd)} US$</span>
                    </label>
                  );
                })}
              </div>
              <div className="mt-3">
                <Label htmlFor={`${uid}-custom`} className="text-sm">{t("Autre montant (FC)")}</Label>
                <Input id={`${uid}-custom`} inputMode="numeric" value={customAmount}
                  onChange={event => { setCustomAmount(event.target.value.replace(/\D/g, "").slice(0, 7)); setErrors({}); }}
                  aria-invalid={Boolean(errors.amount)} aria-describedby={errors.amount ? `${uid}-amount-error` : undefined}
                  className="mt-1.5 h-12 text-base" placeholder={t("Ex. 15 000")} />
                {errors.amount && <p id={`${uid}-amount-error`} className="mt-1.5 text-xs font-medium text-red-600">{errors.amount}</p>}
              </div>
              <div className="mt-4 flex items-center justify-between gap-3">
                {summary}
                <Button type="button" onClick={() => validateAmount() && setStep(2)} className="min-h-11 bg-brand-blue px-6">{t("Continuer")}</Button>
              </div>
            </fieldset>
          )}

          {step === 2 && (
            <fieldset className="mt-5">
              <legend className="text-sm font-semibold">{t("Comment voulez-vous payer ?")}</legend>
              <div className="mt-3 grid gap-2 sm:grid-cols-2">
                {METHODS.map(item => {
                  const selected = method === item.code;
                  return (
                    <label key={item.code} className={`flex min-h-14 cursor-pointer items-center gap-3 rounded-xl border px-3 py-2 transition ${selected ? "border-brand-blue bg-brand-blue/10 ring-1 ring-brand-blue" : "border-border hover:bg-muted"}`}>
                      <input type="radio" name={`${uid}-method`} value={item.code} checked={selected}
                        onChange={() => { setMethod(item.code); setErrors({}); }} className="sr-only" />
                      <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-white ${item.tone}`}>
                        {item.code === "CARD" ? <CreditCard className="h-5 w-5" /> : <Smartphone className="h-5 w-5" />}
                      </span>
                      <span>
                        <span className="block text-sm font-bold">{item.label}</span>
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
                    className="mt-1.5 h-12 font-mono text-base" placeholder="0993 456 789" />
                  <p id={`${uid}-phone-help`} className={`mt-1.5 text-xs ${errors.phone ? "font-medium text-red-600" : "text-muted-foreground"}`}>
                    {errors.phone || t("Vous recevrez une demande de confirmation sur ce téléphone.")}
                  </p>
                </div>
              ) : (
                <p className="mt-4 rounded-xl bg-muted/50 p-3 text-sm text-muted-foreground">
                  {t("Vous serez redirigé vers la page sécurisée Flutterwave. Montant débité : {usd} US$.", { usd: nf(usd) })}
                </p>
              )}
              <div className="mt-4 flex justify-between gap-2">
                <Button type="button" variant="ghost" onClick={() => setStep(1)} className="min-h-11"><ArrowLeft className="mr-1 h-4 w-4" />{t("Retour")}</Button>
                <Button type="button" onClick={() => validateMethod() && setStep(3)} className="min-h-11 bg-brand-blue px-6">{t("Continuer")}</Button>
              </div>
            </fieldset>
          )}

          {step === 3 && (
            <form noValidate onSubmit={event => { event.preventDefault(); void pay(); }} className="mt-5 space-y-4">
              <dl className="divide-y divide-border rounded-xl border border-border text-sm">
                {[
                  [t("Montant"), isCard ? `${nf(usd)} US$ (${nf(effectiveAmount, 0)} FC)` : `${nf(effectiveAmount, 0)} FC`],
                  [t("Énergie créditée"), `≈ ${nf(kwh)} kWh`],
                  [t("Moyen de paiement"), isCard ? methodInfo.label : `${methodInfo.label} · ${phone}`],
                  [t("Destination"), t("Mon compteur")],
                ].map(([label, value]) => (
                  <div key={label} className="flex justify-between gap-3 px-4 py-3">
                    <dt className="text-muted-foreground">{label}</dt>
                    <dd className="text-right font-semibold">{value}</dd>
                  </div>
                ))}
              </dl>
              <SecretCodeInput
                id={`${uid}-pin`}
                label={t("Votre code secret pour valider l'achat")}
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
                <Button type="button" variant="ghost" onClick={() => setStep(2)} className="min-h-11"><ArrowLeft className="mr-1 h-4 w-4" />{t("Retour")}</Button>
                <Button type="submit" disabled={busy || Boolean(lockedUntil)} className="min-h-12 flex-1 bg-brand-blue text-base font-bold sm:flex-none sm:px-8">
                  {busy ? <Loader2 className="mr-2 h-5 w-5 animate-spin" /> : <ShieldCheck className="mr-2 h-5 w-5" />}
                  {busy ? t("Envoi…") : isCard ? t("Payer {v} US$", { v: nf(usd) }) : t("Payer {v} FC", { v: nf(effectiveAmount, 0) })}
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
          <span className="flex items-center gap-2"><KeyRound className="h-4 w-4" />{t("Mode secours : saisir un jeton de recharge")}</span>
          <ChevronDown className={`h-4 w-4 transition-transform ${tokenOpen ? "rotate-180" : ""}`} />
        </button>
        {tokenOpen && (
          <div id={`${uid}-token`} className="mt-2 space-y-2">
            <p className="text-xs text-muted-foreground">{t("À utiliser seulement si le compteur n'a plus de réseau : le jeton signé (VSE.…) fourni par un agent débloque l'énergie, puis tout se réconcilie au retour du signal.")}</p>
            <div className="flex gap-2">
              <Label htmlFor={`${uid}-token-input`} className="sr-only">{t("Jeton de recharge")}</Label>
              <Input id={`${uid}-token-input`} value={tokenValue} onChange={event => setTokenValue(event.target.value)}
                placeholder="VSE.…" className="h-11 font-mono" />
              <Button type="button" disabled={tokenBusy || !tokenValue.trim()} onClick={applyToken} className="h-11 bg-slate-900 text-white hover:bg-slate-800">{t("Appliquer")}</Button>
            </div>
            {tokenMessage && (
              <p role="status" className={`text-xs ${tokenMessage.ok ? "text-emerald-700 dark:text-emerald-400" : "text-red-600"}`}>{tokenMessage.text}</p>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
