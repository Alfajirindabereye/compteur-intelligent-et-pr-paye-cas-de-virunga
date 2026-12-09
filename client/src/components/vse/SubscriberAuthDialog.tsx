import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { ArrowLeft, ArrowRight, KeyRound, Loader2, LockKeyhole, ShieldCheck, UserRound } from "lucide-react";

import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { AuthShowcase } from "@/components/vse/AuthShowcase";
import { CodeResetDialog } from "@/components/vse/CodeResetDialog";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { t } from "@/i18n";
import {
  ApiError,
  getRememberedIdentity,
  setRememberedIdentity,
  type RememberedIdentity,
  type SubscriberLogin,
  type SubscriberRegistration,
} from "@/lib/djangoEnergy";
import {
  formatMeterCode,
  isValidEmail,
  isValidMeterCode,
  isValidSecretCode,
  isValidWhatsappNumber,
  normalizeMeterCode,
  normalizeWhatsappNumber,
} from "@/lib/meterValidation";
import {
  FormField,
  PLACE_SUGGESTIONS,
  RememberCheckbox,
  SecretCodeInput,
  StepIndicator,
  describedBy,
} from "@/components/vse/AuthFields";

/**
 * Connexion / création du compte de l'Espace Abonné.
 *
 * - PREMIÈRE FOIS : « Créer mon compte » en 4 étapes courtes — compteur et
 *   identité (nom, postnom, prénom), adresse complète, deux responsables
 *   WhatsApp, puis code secret de 8 caractères (lettres + chiffres + signe).
 * - FOIS SUIVANTES : nom + prénom + code secret. Avec « Se souvenir de moi »
 *   (décoché par défaut), la session dure 30 jours (cookie HTTP-only) et le nom est
 *   pré-rempli ; sinon elle se ferme avec le navigateur.
 */

type Mode = "login" | "register";
type Errors = Partial<Record<string, string>>;

const STEP_OF_FIELD: Record<string, number> = {
  meterCode: 0, lastName: 0, middleName: 0, firstName: 0,
  city: 1, locality: 1, avenue: 1, parcelNumber: 1, landmark: 1,
  phone: 2, responsible1Name: 2, phone2: 2, responsible2Name: 2, email: 2,
  secretCode: 3, secretConfirm: 3,
};
const SERVER_FIELDS: Record<string, string> = {
  meter_code: "meterCode", last_name: "lastName", middle_name: "middleName", first_name: "firstName",
  city: "city", locality: "locality", avenue: "avenue", parcel_number: "parcelNumber", landmark: "landmark",
  phone: "phone", phone_2: "phone2", email: "email", secret_code: "secretCode",
};
const EMPTY_FORM = {
  meterCode: "", lastName: "", middleName: "", firstName: "",
  city: "", locality: "", avenue: "", parcelNumber: "", landmark: "",
  phone: "", responsible1Name: "", phone2: "", responsible2Name: "", email: "",
  secretCode: "", secretConfirm: "",
};
type FormState = typeof EMPTY_FORM;

export function SubscriberAuthDialog({
  open,
  setOpen,
  submit,
  register,
  brand,
}: {
  open: boolean;
  setOpen: (value: boolean) => void;
  submit: (value: SubscriberLogin) => Promise<void>;
  register: (value: SubscriberRegistration) => Promise<void>;
  brand?: ReactNode;
}) {
  const uid = useId().replace(/:/g, "");
  const [remembered, setRemembered] = useState<RememberedIdentity | null>(() => getRememberedIdentity("subscriber"));
  const [mode, setMode] = useState<Mode>("login");
  const [step, setStep] = useState(0);
  const [form, setForm] = useState<FormState>(() => ({
    ...EMPTY_FORM,
    lastName: remembered?.lastName ?? "",
    firstName: remembered?.firstName ?? "",
  }));
  const [remember, setRemember] = useState(false);
  const [forgotOpen, setForgotOpen] = useState(false);
  const [errors, setErrors] = useState<Errors>({});
  const [serverError, setServerError] = useState("");
  const [notice, setNotice] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [lockedUntil, setLockedUntil] = useState<number | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const formRef = useRef<HTMLFormElement>(null);

  // À chaque ouverture : identité mémorisée relue (elle a pu changer dans un autre onglet).
  useEffect(() => {
    if (!open) return;
    const identity = getRememberedIdentity("subscriber");
    setRemembered(identity);
    if (identity && mode === "login")
      setForm(current => ({ ...current, lastName: identity.lastName, firstName: identity.firstName }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  // Compte à rebours du verrouillage (5 codes faux = 15 min).
  useEffect(() => {
    if (!lockedUntil) return;
    const timer = window.setInterval(() => {
      const current = Date.now();
      setNow(current);
      if (current >= lockedUntil) {
        setLockedUntil(null);
        setServerError("");
      }
    }, 1000);
    return () => window.clearInterval(timer);
  }, [lockedUntil]);

  const set = (key: keyof FormState) => (value: string) => {
    setForm(current => ({ ...current, [key]: value }));
    if (errors[key]) setErrors(current => ({ ...current, [key]: undefined }));
  };

  const switchMode = (next: Mode, message = "") => {
    setMode(next);
    setStep(0);
    setErrors({});
    setServerError("");
    setNotice(message);
    setForm(current => ({
      ...current,
      secretCode: "",
      secretConfirm: "",
      ...(next === "login" && remembered ? { lastName: remembered.lastName, firstName: remembered.firstName } : {}),
      ...(next === "register" ? { lastName: "", firstName: "" } : {}),
    }));
  };

  const forgetIdentity = () => {
    setRememberedIdentity("subscriber", null);
    setRemembered(null);
    setForm(current => ({ ...current, lastName: "", firstName: "", secretCode: "" }));
    window.setTimeout(() => formRef.current?.querySelector<HTMLInputElement>(`#${uid}-lastName`)?.focus(), 0);
  };

  const names = [form.lastName, form.firstName, form.middleName];

  const validateStep = (target: number): Errors => {
    const next: Errors = {};
    if (mode === "login") {
      if (form.lastName.trim().length < 2) next.lastName = t("Le nom est requis.");
      if (form.firstName.trim().length < 2) next.firstName = t("Le prénom est requis.");
      if (!form.secretCode) next.secretCode = t("Saisissez votre code secret.");
      return next;
    }
    if (target === 0) {
      if (!isValidMeterCode(form.meterCode)) next.meterCode = t("Le code compteur doit contenir exactement 20 chiffres.");
      if (form.lastName.trim().length < 2) next.lastName = t("Le nom est requis.");
      if (form.firstName.trim().length < 2) next.firstName = t("Le prénom est requis.");
    }
    if (target === 1) {
      if (form.city.trim().length < 2) next.city = t("La ville ou le territoire est requis.");
      if (!form.avenue.trim()) next.avenue = t("L'avenue est requise.");
      if (!form.parcelNumber.trim()) next.parcelNumber = t("Le numéro de parcelle est requis.");
    }
    if (target === 2) {
      if (!isValidWhatsappNumber(form.phone)) next.phone = t("Numéro WhatsApp invalide.");
      if (!isValidWhatsappNumber(form.phone2)) next.phone2 = t("Numéro WhatsApp invalide.");
      else if (form.phone2.replace(/\D/g, "").slice(-9) === form.phone.replace(/\D/g, "").slice(-9))
        next.phone2 = t("Les deux responsables doivent avoir des numéros différents.");
      if (form.email.trim() && !isValidEmail(form.email)) next.email = t("Adresse e-mail invalide.");
    }
    if (target === 3) {
      if (!isValidSecretCode(form.secretCode, names))
        next.secretCode = t("Le code ne respecte pas encore toutes les règles ci-dessous.");
      if (form.secretConfirm !== form.secretCode) next.secretConfirm = t("Les deux codes ne sont pas identiques.");
    }
    return next;
  };

  const focusFirstError = (found: Errors) => {
    const first = Object.keys(STEP_OF_FIELD).find(key => found[key]);
    if (!first) return;
    window.setTimeout(() => formRef.current?.querySelector<HTMLInputElement>(`#${uid}-${first}`)?.focus(), 0);
  };

  const goNext = () => {
    const found = validateStep(step);
    setErrors(found);
    if (Object.keys(found).length) {
      focusFirstError(found);
      return;
    }
    setStep(current => current + 1);
    window.setTimeout(() => formRef.current?.querySelector<HTMLInputElement>("input:not([type=hidden])")?.focus(), 0);
  };

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (submitting || lockedUntil) return;
    if (mode === "register" && step < 3) {
      goNext();
      return;
    }
    setServerError("");
    setNotice("");
    const found = validateStep(mode === "login" ? 0 : 3);
    setErrors(found);
    if (Object.keys(found).length) {
      focusFirstError(found);
      return;
    }
    setSubmitting(true);
    try {
      if (mode === "login") {
        await submit({
          lastName: form.lastName.trim(),
          firstName: form.firstName.trim(),
          secretCode: form.secretCode,
          remember,
        });
      } else {
        await register({
          meterCode: form.meterCode,
          lastName: form.lastName.trim(),
          middleName: form.middleName.trim(),
          firstName: form.firstName.trim(),
          city: form.city.trim(),
          locality: form.locality.trim(),
          avenue: form.avenue.trim(),
          parcelNumber: form.parcelNumber.trim(),
          landmark: form.landmark.trim(),
          phone: form.phone.trim(),
          responsible1Name: form.responsible1Name.trim(),
          phone2: form.phone2.trim(),
          responsible2Name: form.responsible2Name.trim(),
          email: form.email.trim(),
          secretCode: form.secretCode,
          remember,
        });
      }
      setRemembered(getRememberedIdentity("subscriber"));
      setForm(current => ({ ...EMPTY_FORM, lastName: current.lastName, firstName: current.firstName }));
      setStep(0);
      setMode("login");
      setOpen(false);
    } catch (error) {
      setForm(current => ({ ...current, secretCode: mode === "login" ? "" : current.secretCode }));
      if (error instanceof ApiError) {
        if (error.code === "secret_locked" && error.retryAfter) {
          const lockedAt = Date.now();
          setNow(lockedAt);
          setLockedUntil(lockedAt + error.retryAfter * 1000);
        }
        if (error.code === "secret_not_set") {
          switchMode("register", t("Votre compte n'est pas encore activé : créez-le avec le code de votre compteur."));
          return;
        }
        if (error.code === "already_registered") {
          switchMode("login", error.message);
          return;
        }
        const mapped: Errors = {};
        for (const [key, message] of Object.entries(error.fieldErrors))
          if (SERVER_FIELDS[key]) mapped[SERVER_FIELDS[key]] = message;
        if (Object.keys(mapped).length) {
          setErrors(mapped);
          if (mode === "register") {
            const firstStep = Math.min(...Object.keys(mapped).map(key => STEP_OF_FIELD[key] ?? 3));
            setStep(firstStep);
          }
          focusFirstError(mapped);
        }
      }
      setServerError(
        error instanceof Error ? error.message : mode === "login" ? t("Connexion impossible.") : t("Création du compte impossible.")
      );
      if (mode === "login")
        window.setTimeout(() => formRef.current?.querySelector<HTMLInputElement>(`#${uid}-secretCode`)?.focus(), 0);
    } finally {
      setSubmitting(false);
    }
  };

  const remaining = lockedUntil ? Math.max(0, Math.ceil((lockedUntil - now) / 1000)) : 0;
  const countdown = `${Math.floor(remaining / 60)}:${String(remaining % 60).padStart(2, "0")}`;
  const showRememberedCard = mode === "login" && remembered !== null;

  const textInput = (
    key: keyof FormState,
    label: string,
    options: { optional?: boolean; hint?: string; placeholder?: string; autoComplete?: string; list?: string; className?: string } = {}
  ) => (
    <FormField id={`${uid}-${key}`} label={label} optional={options.optional} hint={options.hint} error={errors[key]} className={options.className}>
      <Input
        id={`${uid}-${key}`}
        value={form[key]}
        onChange={event => set(key)(event.target.value)}
        autoComplete={options.autoComplete ?? "off"}
        list={options.list}
        aria-invalid={Boolean(errors[key])}
        aria-describedby={describedBy(`${uid}-${key}`, errors[key], options.hint)}
        className="h-12"
        placeholder={options.placeholder}
      />
    </FormField>
  );

  const phoneInput = (key: "phone" | "phone2", label: string, hint: string) => (
    <FormField id={`${uid}-${key}`} label={label} hint={hint} error={errors[key]}>
      <Input
        id={`${uid}-${key}`}
        type="tel"
        inputMode="tel"
        autoComplete={key === "phone" ? "tel" : "off"}
        value={form[key]}
        onChange={event => set(key)(normalizeWhatsappNumber(event.target.value))}
        aria-invalid={Boolean(errors[key])}
        aria-describedby={describedBy(`${uid}-${key}`, errors[key], hint)}
        className="h-12 font-mono"
        placeholder="0993 456 789"
      />
    </FormField>
  );

  const registerSteps = [t("Compteur"), t("Adresse"), t("Responsables"), t("Code secret")];

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="vse-auth-dialog max-h-[94vh] w-[calc(100%-1.5rem)] gap-0 overflow-hidden rounded-xl border-border p-0 shadow-sm sm:max-w-[540px] lg:grid lg:max-w-[1040px] lg:grid-cols-[minmax(0,1fr)_540px]">
        {/* Grand écran : vitrine à gauche. Petit écran : simple bandeau de marque. */}
        <div className="hidden lg:block lg:max-h-[94vh]">
          <AuthShowcase variant="subscriber" compact />
        </div>
        <div className="vse-auth-paper max-h-[94vh] overflow-y-auto">
        {brand && <div className="relative overflow-hidden bg-[#060c1a] px-6 py-4 lg:hidden"><div aria-hidden className="vse-auth-veil absolute inset-0" /><div className="relative">{brand}</div></div>}
        <div className="px-6 pb-6 pt-6 sm:px-8 sm:pt-8">
          <DialogHeader className="gap-1 text-left">
            <DialogTitle className="text-2xl font-semibold tracking-[-.035em]">
              {mode === "login"
                ? showRememberedCard
                  ? t("Bon retour !")
                  : t("Connexion à mon espace")
                : t("Créer mon compte abonné")}
            </DialogTitle>
            <DialogDescription className="text-sm leading-6">
              {mode === "login"
                ? showRememberedCard
                  ? t("Saisissez simplement votre code secret.")
                  : t("Votre nom, votre prénom et votre code secret suffisent.")
                : t("Une seule fois : le code à 20 chiffres de votre compteur, votre adresse et vos contacts.")}
            </DialogDescription>
          </DialogHeader>

          <div role="tablist" aria-label={t("Espace Abonné")} data-active={mode === "login" ? "0" : "1"} className="vse-auth-tabs mt-6 grid grid-cols-2 rounded-xl border border-border bg-muted/70 p-1">
            {([["login", t("Se connecter")], ["register", t("Créer mon compte")]] as const).map(([value, label]) => (
              <button
                key={value}
                type="button"
                role="tab"
                id={`${uid}-tab-${value}`}
                aria-selected={mode === value}
                aria-controls={`${uid}-panel`}
                onClick={() => switchMode(value)}
                className={`min-h-11 rounded-xl px-4 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-brand-blue ${
                  mode === value ? "text-foreground" : "text-muted-foreground hover:text-foreground"
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          <form
            ref={formRef}
            id={`${uid}-panel`}
            role="tabpanel"
            aria-labelledby={`${uid}-tab-${mode}`}
            noValidate
            onSubmit={onSubmit}
            className="mt-6 space-y-4"
          >
            <datalist id={`${uid}-places`}>
              {PLACE_SUGGESTIONS.map(place => <option key={place} value={place} />)}
            </datalist>

            {notice && (
              <p role="status" className="rounded-xl border border-brand-blue/30 bg-brand-blue-wash p-4 text-sm leading-5">
                {notice}
              </p>
            )}

            {mode === "login" && (
              <>
                {showRememberedCard ? (
                  <div className="flex items-center gap-2 rounded-xl border border-border bg-muted/40 p-4">
                    <span aria-hidden className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-brand-blue text-sm font-semibold text-white">
                      {(remembered.firstName[0] ?? "").toUpperCase()}
                      {(remembered.lastName[0] ?? "").toUpperCase()}
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-semibold">
                        {remembered.firstName} {remembered.lastName.toUpperCase()}
                      </p>
                      <button type="button" onClick={forgetIdentity} className="text-xs font-semibold text-brand-blue-ink underline-offset-2 hover:underline">
                        {t("Ce n'est pas vous ? Changer de compte")}
                      </button>
                    </div>
                    {/* Identifiant lu par le gestionnaire de mots de passe du navigateur. */}
                    <input type="text" name="username" autoComplete="username" value={`${form.lastName} ${form.firstName}`} readOnly hidden />
                  </div>
                ) : (
                  <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                    {textInput("lastName", t("Nom"), { autoComplete: "family-name", placeholder: "Ex. Kambale" })}
                    {textInput("firstName", t("Prénom"), { autoComplete: "given-name", placeholder: "Ex. Amani" })}
                  </div>
                )}
                <SecretCodeInput
                  id={`${uid}-secretCode`}
                  label={t("Code secret")}
                  value={form.secretCode}
                  onChange={set("secretCode")}
                  error={errors.secretCode}
                  hint={t("Les 8 caractères choisis à la création du compte.")}
                  mode="login"
                />
                <RememberCheckbox id={`${uid}-remember`} checked={remember} onChange={setRemember} />
              </>
            )}

            {mode === "register" && (
              <>
                <StepIndicator steps={registerSteps} current={step} />
                {step === 0 && (
                  <fieldset className="space-y-4">
                    <legend className="sr-only">{registerSteps[0]}</legend>
                    <FormField
                      id={`${uid}-meterCode`}
                      label={t("Code du compteur")}
                      hint={t("{n}/20 chiffres — imprimé sur l'étiquette du compteur.", { n: form.meterCode.length })}
                      error={errors.meterCode}
                    >
                      <Input
                        id={`${uid}-meterCode`}
                        inputMode="numeric"
                        autoComplete="off"
                        value={formatMeterCode(form.meterCode)}
                        onChange={event => set("meterCode")(normalizeMeterCode(event.target.value))}
                        aria-invalid={Boolean(errors.meterCode)}
                        aria-describedby={errors.meterCode ? `${uid}-meterCode-error` : `${uid}-meterCode-hint`}
                        className="h-12 font-mono text-base tracking-wider"
                        placeholder="0000 0000 0000 0000 0000"
                        maxLength={24}
                      />
                    </FormField>
                    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                      {textInput("lastName", t("Nom"), { autoComplete: "family-name", placeholder: "Ex. Kambale" })}
                      {textInput("middleName", t("Postnom"), { optional: true, autoComplete: "additional-name", placeholder: "Ex. Mumbere" })}
                    </div>
                    {textInput("firstName", t("Prénom"), { autoComplete: "given-name", placeholder: "Ex. Amani" })}
                  </fieldset>
                )}
                {step === 1 && (
                  <fieldset className="space-y-4">
                    <legend className="sr-only">{registerSteps[1]}</legend>
                    <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                      {textInput("city", t("Ville ou territoire"), { list: `${uid}-places`, placeholder: "Ex. Goma" })}
                      {textInput("locality", t("Commune, quartier ou village"), { optional: true, placeholder: "Ex. Himbi" })}
                    </div>
                    <div className="grid grid-cols-[1fr_8rem] gap-4">
                      {textInput("avenue", t("Avenue"), { autoComplete: "address-line1", placeholder: "Ex. du Lac" })}
                      {textInput("parcelNumber", t("N° parcelle"), { placeholder: "Ex. 12" })}
                    </div>
                    {textInput("landmark", t("Point de repère"), {
                      optional: true,
                      placeholder: t("Ex. derrière l'église CBCA"),
                      hint: t("Aide le technicien à trouver la maison."),
                    })}
                  </fieldset>
                )}
                {step === 2 && (
                  <fieldset className="space-y-4">
                    <legend className="text-sm leading-6 text-muted-foreground">
                      {t("Deux responsables de la maison recevront les alertes de crédit sur WhatsApp.")}
                    </legend>
                    <div className="rounded-xl border border-border p-4">
                      <p className="mb-4 flex items-center gap-2 text-sm font-semibold"><UserRound aria-hidden className="h-4 w-4" />{t("1er responsable")}</p>
                      <div className="space-y-4">
                        {textInput("responsible1Name", t("Nom complet"), { optional: true })}
                        {phoneInput("phone", t("Numéro WhatsApp"), t("Format 0993 456 789 ou +243 993 456 789."))}
                      </div>
                    </div>
                    <div className="rounded-xl border border-border p-4">
                      <p className="mb-4 flex items-center gap-2 text-sm font-semibold"><UserRound aria-hidden className="h-4 w-4" />{t("2e responsable")}</p>
                      <div className="space-y-4">
                        {textInput("responsible2Name", t("Nom complet"), { optional: true })}
                        {phoneInput("phone2", t("Numéro WhatsApp"), t("Un numéro différent du premier."))}
                      </div>
                    </div>
                    <FormField id={`${uid}-email`} label={t("E-mail")} optional hint={t("Pour recevoir aussi les reçus par e-mail.")} error={errors.email}>
                      <Input id={`${uid}-email`} type="email" autoComplete="email" value={form.email}
                        onChange={event => set("email")(event.target.value)} aria-invalid={Boolean(errors.email)}
                        aria-describedby={describedBy(`${uid}-email`, errors.email, "x")} className="h-12" placeholder="nom@exemple.com" />
                    </FormField>
                  </fieldset>
                )}
                {step === 3 && (
                  <fieldset className="space-y-4">
                    <legend className="sr-only">{registerSteps[3]}</legend>
                    <input type="text" name="username" autoComplete="username" value={`${form.lastName} ${form.firstName}`} readOnly hidden />
                    <SecretCodeInput
                      id={`${uid}-secretCode`}
                      label={t("Choisissez votre code secret")}
                      value={form.secretCode}
                      onChange={set("secretCode")}
                      error={errors.secretCode}
                      mode="create"
                      names={names}
                      onSuggest={code => setForm(current => ({ ...current, secretCode: code, secretConfirm: code }))}
                    />
                    <SecretCodeInput
                      id={`${uid}-secretConfirm`}
                      label={t("Confirmez le code secret")}
                      value={form.secretConfirm}
                      onChange={set("secretConfirm")}
                      error={errors.secretConfirm}
                      mode="confirm"
                    />
                    <RememberCheckbox id={`${uid}-remember`} checked={remember} onChange={setRemember} />
                    <p className="rounded-xl bg-muted/50 p-4 text-xs leading-5 text-muted-foreground">
                      {t("Notez ce code : avec votre nom et votre prénom, il vous ouvre votre espace et valide vos recharges.")}
                    </p>
                  </fieldset>
                )}
              </>
            )}

            <div aria-live="assertive">
              {serverError && (
                <div role="alert" className="flex gap-2 rounded-xl border border-red-500/40 bg-red-500/5 p-4 text-sm leading-5 text-foreground">
                  <LockKeyhole aria-hidden className="mt-1 h-4 w-4 shrink-0" />
                  <div>
                    <p>{serverError}</p>
                    {lockedUntil && <p className="mt-1 font-mono font-semibold">{t("Nouvel essai possible dans {d}", { d: countdown })}</p>}
                  </div>
                </div>
              )}
            </div>

            <div className="flex gap-2">
              {mode === "register" && step > 0 && (
                <Button type="button" variant="outline" onClick={() => setStep(current => current - 1)} className="min-h-12 rounded-xl px-4">
                  <ArrowLeft aria-hidden className="h-5 w-5" />
                  <span className="sr-only sm:not-sr-only sm:ml-1">{t("Retour")}</span>
                </Button>
              )}
              <Button type="submit" disabled={submitting || Boolean(lockedUntil)} className="vse-auth-cta min-h-12 flex-1 rounded-xl text-sm font-semibold">
                {submitting ? (
                  <Loader2 aria-hidden className="mr-2 h-5 w-5 animate-spin" />
                ) : mode === "login" ? (
                  <KeyRound aria-hidden className="mr-2 h-5 w-5" />
                ) : step < 3 ? null : (
                  <ShieldCheck aria-hidden className="mr-2 h-5 w-5" />
                )}
                {submitting
                  ? mode === "login" ? t("Vérification…") : t("Création du compte…")
                  : mode === "login" ? t("Se connecter") : step < 3 ? t("Continuer") : t("Créer mon compte")}
                {!submitting && mode === "register" && step < 3 && <ArrowRight aria-hidden className="ml-2 h-5 w-5" />}
              </Button>
            </div>

            <p className="text-center text-xs leading-5 text-muted-foreground">
              {mode === "login" ? (
                <>
                  <button type="button" onClick={() => setForgotOpen(true)} className="inline-flex min-h-10 items-center font-semibold text-brand-blue-ink underline-offset-2 hover:underline lg:min-h-0">
                    {t("Code oublié ?")}
                  </button>
                  <br />
                  <button type="button" onClick={() => switchMode("register")} className="mt-1 inline-flex min-h-10 items-center font-semibold text-brand-blue-ink underline-offset-2 hover:underline lg:min-h-0">
                    {t("Première visite ? Créer mon compte")}
                  </button>
                </>
              ) : (
                t("Votre code secret est enregistré sous forme hachée : il n'est jamais conservé en clair.")
              )}
            </p>
          </form>
        </div>
        </div>
      </DialogContent>
      <CodeResetDialog open={forgotOpen} setOpen={setForgotOpen} />
    </Dialog>
  );
}
