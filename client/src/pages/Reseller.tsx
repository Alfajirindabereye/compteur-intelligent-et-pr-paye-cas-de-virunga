import { useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  BadgeCheck,
  Camera,
  CheckCircle2,
  Clock3,
  Copy,
  FileCheck2,
  FileUp,
  Gauge,
  Hand,
  KeyRound,
  Loader2,
  LocateFixed,
  LockKeyhole,
  LogOut,
  MapPin,
  MessageCircle,
  ReceiptText,
  RefreshCw,
  Search,
  ShieldCheck,
  Store,
  Users,
  Wallet,
  X,
  XCircle,
  Zap,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { t, intlLocale } from "@/i18n";
import { formatDateTime, formatKwh } from "@/lib/format";
import { useLocale } from "@/i18n/I18nContext";
import { Brand, ThemeToggle } from "@/components/vse/Brand";
import { hasSessionHint } from "@/lib/djangoEnergy";
import { LanguageSwitch } from "@/components/vse/LanguageSwitch";
import { AuthShowcase } from "@/components/vse/AuthShowcase";
import {
  FormField,
  PLACE_SUGGESTIONS,
  RememberCheckbox,
  SecretCodeInput,
  StepIndicator,
  describedBy,
} from "@/components/vse/AuthFields";
import { ApiError, getRememberedIdentity, setRememberedIdentity, type RememberedIdentity } from "@/lib/djangoEnergy";
import {
  formatMeterCode,
  isValidEmail,
  isValidMeterCode,
  isValidSecretCode,
  isValidWhatsappNumber,
  normalizeMeterCode,
  normalizeWhatsappNumber,
} from "@/lib/meterValidation";
import { groupKeypadCode } from "@/lib/keypadCode";
import {
  DOC_TYPE_LABELS,
  formatCdf,
  getResellerDashboard,
  getResellerSales,
  getResellerToken,
  loginReseller,
  logoutReseller,
  lookupMeter,
  refreshResellerSession,
  isResellerRemembered,
  registerReseller,
  sellCredit,
  type BusinessDocType,
  type MeterLookup,
  type ResellerDashboard,
  type ResellerSale,
} from "@/lib/resellerApi";

/**
 * Espace revendeur (route /revendeur).
 *
 * - Visiteur : présentation + connexion (nom, prénom, code secret) ou
 *   inscription en 4 étapes (identité, commerce et document, emplacement et
 *   zone de vente avec photo/GPS facultatifs, code secret).
 * - Revendeur connecté : statut de vérification, indicateurs de vente, vente
 *   d'un token au client (vérification du compteur, montant, envoi WhatsApp)
 *   et historique.
 */

const nf = (value: number, digits = 0) => new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: digits }).format(value);

/** Fermeture automatique de l'espace revendeur sans activité (15 minutes). */
export const RESELLER_IDLE_MS = 15 * 60 * 1000;

export default function Reseller() {
  useLocale();
  const [state, setState] = useState<"loading" | "public" | "dashboard">("loading");
  const [dashboard, setDashboard] = useState<ResellerDashboard | null>(null);

  const load = useCallback(async () => {
    const data = await getResellerDashboard();
    setDashboard(data);
    setState("dashboard");
  }, []);

  // Reconnexion automatique SEULEMENT si « Se souvenir de moi » a été coché. Sinon, chaque
  // ouverture de l'espace revendeur redemande nom, prénom et code : la session précédente
  // (jeton en mémoire et cookie) est fermée côté serveur.
  useEffect(() => {
    let active = true;
    (async () => {
      try {
        if (!getResellerToken()) {
          // Jamais connecté sur ce navigateur : accueil public, sans requête inutile.
          if (!hasSessionHint("reseller")) throw new Error("Aucune session");
          await refreshResellerSession();
        }
        if (!isResellerRemembered()) {
          await logoutReseller();
          throw new Error("Session non mémorisée");
        }
        if (active) await load();
      } catch {
        if (active) setState("public");
      }
    })();
    return () => {
      active = false;
    };
  }, [load]);

  const signOut = async () => {
    await logoutReseller();
    setDashboard(null);
    setState("public");
  };

  // Boutique : un poste peut rester ouvert. Sans activité (souris, clavier, toucher)
  // pendant RESELLER_IDLE_MS, la session est fermée sur le serveur et le code redemandé.
  const [idleClosed, setIdleClosed] = useState(false);
  useEffect(() => {
    if (state !== "dashboard") return;
    let timer = window.setTimeout(expire, RESELLER_IDLE_MS);
    function expire() {
      void logoutReseller().finally(() => {
        setDashboard(null);
        setIdleClosed(true);
        setState("public");
      });
    }
    const reset = () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(expire, RESELLER_IDLE_MS);
    };
    const events = ["pointerdown", "keydown", "wheel", "touchstart"] as const;
    events.forEach(name => window.addEventListener(name, reset, { passive: true }));
    return () => {
      window.clearTimeout(timer);
      events.forEach(name => window.removeEventListener(name, reset));
    };
  }, [state]);

  if (state === "loading")
    return (
      <div className="flex min-h-screen items-center justify-center bg-background text-muted-foreground">
        <Loader2 aria-hidden className="mr-2 h-5 w-5 animate-spin" />
        {t("Chargement de l'espace revendeur…")}
      </div>
    );
  if (state === "dashboard" && dashboard)
    return <ResellerHome data={dashboard} setData={setDashboard} reload={load} signOut={signOut} />;
  return (
    <>
      {idleClosed && (
        <p role="status" className="sticky top-0 z-50 flex items-center justify-center gap-2 bg-amber-500/15 px-4 py-2 text-sm text-foreground">
          <LockKeyhole aria-hidden className="h-4 w-4" />
          {t("Session fermée après 15 minutes sans activité. Reconnectez-vous pour continuer.")}
        </p>
      )}
      <ResellerPublic onSession={async () => { setIdleClosed(false); await load(); }} />
    </>
  );
}

// ---------------------------------------------------------------------------
// En-tête commun
// ---------------------------------------------------------------------------
function TopBar({ children }: { children?: ReactNode }) {
  return (
    <header className="sticky top-0 z-40 border-b border-border bg-background/95 backdrop-blur">
      <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-2 px-4 sm:h-20 sm:px-6 lg:px-8">
        <a href="/revendeur" className="min-w-0">
          <Brand subtitle={t("ESPACE REVENDEUR")} />
        </a>
        <div className="flex shrink-0 items-center gap-2">
          {children}
          <LanguageSwitch />
          <ThemeToggle />
        </div>
      </div>
    </header>
  );
}

// ---------------------------------------------------------------------------
// Visiteur : présentation + connexion / inscription
// ---------------------------------------------------------------------------
function ResellerPublic({ onSession }: { onSession: () => Promise<void> }) {
  // « Devenir revendeur » (pied de page de l'accueil) ouvre directement l'inscription.
  const [mode, setMode] = useState<"login" | "register">(() =>
    window.location.hash === "#inscription" ? "register" : "login"
  );
  return (
    <div className="min-h-screen overflow-x-clip bg-background text-foreground lg:grid lg:grid-cols-[minmax(0,1.08fr)_minmax(0,1fr)]">
      {/* Vitrine : fixe à gauche sur grand écran, le formulaire défile à droite. */}
      <aside className="hidden lg:sticky lg:top-0 lg:block lg:h-screen">
        <AuthShowcase variant="reseller" />
      </aside>

      <div className="vse-auth-paper flex min-h-screen flex-col">
        <header className="flex items-center justify-between gap-2 px-4 py-4 sm:px-8 lg:px-12">
          <a href="/revendeur" className="min-w-0 lg:invisible">
            <Brand subtitle={t("ESPACE REVENDEUR")} />
          </a>
          <div className="flex shrink-0 items-center gap-2">
            <a href="/" className="hidden min-h-9 items-center rounded-full px-4 text-sm font-semibold text-muted-foreground hover:text-foreground sm:inline-flex">
              {t("Espace abonné")}
            </a>
            <LanguageSwitch />
            <ThemeToggle />
          </div>
        </header>

        {/* Petit écran : la vitrine devient un bandeau. */}
        <div className="px-4 sm:px-8 lg:hidden">
          <div className="relative isolate overflow-hidden rounded-xl bg-[#060c1a] p-6 text-white">
            <img src="/img/pylones-champs.jpg" alt="" aria-hidden className="absolute inset-0 -z-20 h-full w-full object-cover opacity-60" />
            <div aria-hidden className="vse-auth-veil absolute inset-0 -z-10" />
            <p className="text-xs font-semibold uppercase tracking-[.18em] text-sky-100">{t("Réseau de revendeurs agréés")}</p>
            <h1 className="vse-auth-title mt-2 text-2xl font-semibold leading-[1.05] tracking-[-.04em]">{t("Votre boutique devient un point d'énergie.")}</h1>
            <p className="mt-2 text-sm leading-6 text-white/70">{t("Tokens signés, livrés sur WhatsApp, ventes suivies en direct.")}</p>
          </div>
        </div>

        <main className="flex flex-1 justify-center px-4 py-8 sm:px-8 lg:items-center lg:px-12 lg:py-10">
          <section aria-label={t("Accès revendeur")} className="vse-auth-in w-full max-w-[480px]">
            <div
              role="tablist"
              aria-label={t("Accès revendeur")}
              data-active={mode === "login" ? "0" : "1"}
              className="vse-auth-tabs grid grid-cols-2 rounded-xl border border-border bg-muted/70 p-1"
            >
              {([["login", t("Se connecter")], ["register", t("Devenir revendeur")]] as const).map(([value, label]) => (
                <button
                  key={value}
                  type="button"
                  role="tab"
                  aria-selected={mode === value}
                  onClick={() => setMode(value)}
                  className={`min-h-11 rounded-xl px-4 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-brand-blue ${
                    mode === value ? "text-foreground" : "text-muted-foreground hover:text-foreground"
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <div className="mt-8">
              {mode === "login" ? (
                <ResellerLogin onSession={onSession} goRegister={() => setMode("register")} />
              ) : (
                <ResellerRegister onSession={onSession} />
              )}
            </div>

            <ol className="mt-10 grid grid-cols-3 gap-4 border-t border-border pt-6">
              {[
                [t("Inscrivez-vous"), t("Identité, commerce, emplacement.")],
                [t("Vérification"), t("Virunga contrôle votre dossier.")],
                [t("Vendez"), t("Tokens émis dès l'agrément.")],
              ].map(([title, text], index) => (
                <li key={title}>
                  <span className="flex h-7 w-7 items-center justify-center rounded-full bg-brand-blue/10 text-xs font-semibold text-brand-blue-ink">{index + 1}</span>
                  <p className="mt-2 text-xs font-semibold">{title}</p>
                  <p className="mt-1 text-xs leading-4 text-muted-foreground">{text}</p>
                </li>
              ))}
            </ol>
          </section>
        </main>

        <footer className="flex flex-wrap items-center justify-between gap-2 px-4 pb-6 text-xs text-muted-foreground sm:px-8 lg:px-12">
          <span className="inline-flex items-center gap-2"><LockKeyhole aria-hidden className="h-4 w-4" />{t("Connexion chiffrée · code secret jamais stocké en clair")}</span>
          <span>© 2026 Virunga Smart Energy</span>
        </footer>
      </div>
    </div>
  );
}

function ServerAlert({ message, extra }: { message: string; extra?: ReactNode }) {
  if (!message) return null;
  return (
    <div role="alert" className="flex gap-2 rounded-xl border border-red-500/40 bg-red-500/5 p-4 text-sm leading-5">
      <LockKeyhole aria-hidden className="mt-1 h-4 w-4 shrink-0" />
      <div>
        <p>{message}</p>
        {extra}
      </div>
    </div>
  );
}

function ResellerLogin({ onSession, goRegister }: { onSession: () => Promise<void>; goRegister: () => void }) {
  const uid = useId().replace(/:/g, "");
  const [remembered, setRemembered] = useState<RememberedIdentity | null>(() => getRememberedIdentity("reseller"));
  const [lastName, setLastName] = useState(remembered?.lastName ?? "");
  const [firstName, setFirstName] = useState(remembered?.firstName ?? "");
  const [secret, setSecret] = useState("");
  const [remember, setRemember] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [serverError, setServerError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const found: Record<string, string> = {};
    if (lastName.trim().length < 2) found.lastName = t("Le nom est requis.");
    if (firstName.trim().length < 2) found.firstName = t("Le prénom est requis.");
    if (!secret) found.secret = t("Saisissez votre code secret.");
    setErrors(found);
    setServerError("");
    if (Object.keys(found).length) return;
    setBusy(true);
    try {
      await loginReseller({ lastName: lastName.trim(), firstName: firstName.trim(), secretCode: secret, remember });
      await onSession();
    } catch (error) {
      setSecret("");
      setServerError(error instanceof Error ? error.message : t("Connexion impossible."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form noValidate onSubmit={submit} className="space-y-4">
      <div className="mb-2">
        <span className="mb-4 flex h-12 w-12 items-center justify-center rounded-xl bg-brand-blue text-white">
          <Store aria-hidden className="h-6 w-6" />
        </span>
        <h2 className="text-2xl font-semibold tracking-[-.035em]">{remembered ? t("Bon retour !") : t("Connexion revendeur")}</h2>
        <p className="mt-2 text-sm leading-6 text-muted-foreground">
          {remembered ? t("Saisissez simplement votre code secret.") : t("Votre nom, votre prénom et votre code secret suffisent.")}
        </p>
      </div>
      {remembered ? (
        <div className="flex items-center gap-2 rounded-xl border border-border bg-muted/40 p-4">
          <span aria-hidden className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-brand-blue text-sm font-semibold text-white">
            {(remembered.firstName[0] ?? "").toUpperCase()}
            {(remembered.lastName[0] ?? "").toUpperCase()}
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate font-semibold">{remembered.firstName} {remembered.lastName.toUpperCase()}</p>
            <button
              type="button"
              onClick={() => {
                setRememberedIdentity("reseller", null);
                setRemembered(null);
                setLastName("");
                setFirstName("");
              }}
              className="text-xs font-semibold text-brand-blue-ink underline-offset-2 hover:underline"
            >
              {t("Ce n'est pas vous ? Changer de compte")}
            </button>
          </div>
          <input type="text" name="username" autoComplete="username" value={`${lastName} ${firstName}`} readOnly hidden />
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <FormField id={`${uid}-ln`} label={t("Nom")} error={errors.lastName}>
            <Input id={`${uid}-ln`} autoComplete="family-name" value={lastName} onChange={event => setLastName(event.target.value)}
              aria-invalid={Boolean(errors.lastName)} aria-describedby={describedBy(`${uid}-ln`, errors.lastName)} className="h-12" placeholder="Ex. Kahindo" />
          </FormField>
          <FormField id={`${uid}-fn`} label={t("Prénom")} error={errors.firstName}>
            <Input id={`${uid}-fn`} autoComplete="given-name" value={firstName} onChange={event => setFirstName(event.target.value)}
              aria-invalid={Boolean(errors.firstName)} aria-describedby={describedBy(`${uid}-fn`, errors.firstName)} className="h-12" placeholder="Ex. Furaha" />
          </FormField>
        </div>
      )}
      <SecretCodeInput id={`${uid}-secret`} label={t("Code secret")} value={secret} onChange={setSecret} error={errors.secret} mode="login" />
      <RememberCheckbox id={`${uid}-remember`} checked={remember} onChange={setRemember} />
      <ServerAlert message={serverError} />
      <Button type="submit" disabled={busy} className="vse-auth-cta group h-13 min-h-12 w-full rounded-xl text-sm font-semibold">
        {busy ? <Loader2 aria-hidden className="mr-2 h-5 w-5 animate-spin" /> : <KeyRound aria-hidden className="mr-2 h-5 w-5" />}
        {busy ? t("Vérification…") : t("Se connecter")}
        {!busy && <ArrowRight aria-hidden className="ml-2 h-5 w-5 transition-transform group-hover:translate-x-0.5" />}
      </Button>
      <p className="text-center text-xs text-muted-foreground">
        {t("Pas encore revendeur ?")}{" "}
        <button type="button" onClick={goRegister} className="inline-flex min-h-10 items-center font-semibold text-brand-blue-ink underline-offset-2 hover:underline lg:min-h-0">
          {t("Déposer mon dossier")}
        </button>
      </p>
    </form>
  );
}

// ---------------------------------------------------------------------------
// Inscription revendeur (4 étapes)
// ---------------------------------------------------------------------------
const EMPTY_RESELLER = {
  lastName: "", middleName: "", firstName: "", phone: "", phone2: "", email: "", idNumber: "",
  businessName: "", businessDocType: "RCCM" as BusinessDocType, businessDocNumber: "",
  shopCity: "", shopLocality: "", shopAvenue: "", shopNumber: "", shopLandmark: "", salesZone: "",
  secretCode: "", secretConfirm: "",
};
type ResellerForm = typeof EMPTY_RESELLER;
const STEP_FIELDS: Record<string, number> = {
  lastName: 0, middleName: 0, firstName: 0, phone: 0, phone2: 0, email: 0, idNumber: 0,
  businessName: 1, businessDocType: 1, businessDocNumber: 1, businessDocFile: 1,
  shopCity: 2, shopLocality: 2, shopAvenue: 2, shopNumber: 2, shopLandmark: 2, salesZone: 2, locationPhoto: 2, gps: 2,
  secretCode: 3, secretConfirm: 3,
};
const SERVER_TO_FORM: Record<string, string> = {
  last_name: "lastName", middle_name: "middleName", first_name: "firstName", phone: "phone", phone_2: "phone2",
  email: "email", id_number: "idNumber", business_name: "businessName", business_doc_type: "businessDocType",
  business_doc_number: "businessDocNumber", business_doc_file: "businessDocFile", shop_city: "shopCity",
  shop_locality: "shopLocality", shop_avenue: "shopAvenue", shop_number: "shopNumber", shop_landmark: "shopLandmark",
  sales_zone: "salesZone", location_photo: "locationPhoto", latitude: "gps", longitude: "gps", secret_code: "secretCode",
};
const MAX_FILE = 5 * 1024 * 1024;
const ACCEPT = "image/jpeg,image/png,image/webp,application/pdf";

function FilePicker({
  id,
  label,
  hint,
  error,
  file,
  onChange,
  optional,
  capture,
  icon,
}: {
  id: string;
  label: string;
  hint: string;
  error?: string;
  file: File | null;
  onChange: (file: File | null) => void;
  optional?: boolean;
  capture?: boolean;
  icon: ReactNode;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const preview = useMemo(() => (file && file.type.startsWith("image/") ? URL.createObjectURL(file) : ""), [file]);
  useEffect(() => () => {
    if (preview) URL.revokeObjectURL(preview);
  }, [preview]);
  return (
    <FormField id={id} label={label} optional={optional} error={error} hint={hint}>
      <input
        ref={inputRef}
        id={id}
        type="file"
        accept={capture ? "image/jpeg,image/png,image/webp" : ACCEPT}
        capture={capture ? "environment" : undefined}
        className="sr-only"
        aria-invalid={Boolean(error)}
        aria-describedby={describedBy(id, error, hint)}
        onChange={event => onChange(event.target.files?.[0] ?? null)}
      />
      {file ? (
        <div className="flex items-center gap-2 rounded-xl border border-emerald-500/40 bg-emerald-500/5 p-4">
          {preview ? (
            <img src={preview} alt="" className="h-14 w-14 shrink-0 rounded-xl object-cover" />
          ) : (
            <span className="flex h-14 w-14 shrink-0 items-center justify-center rounded-xl bg-emerald-500/10">
              <FileCheck2 aria-hidden className="h-6 w-6" />
            </span>
          )}
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-semibold">{file.name}</p>
            <p className="text-xs text-muted-foreground">{nf(file.size / 1024)} Ko</p>
          </div>
          <button type="button" onClick={() => { onChange(null); if (inputRef.current) inputRef.current.value = ""; }}
            aria-label={t("Retirer le fichier")} className="flex h-9 w-9 items-center justify-center rounded-full hover:bg-muted">
            <X aria-hidden className="h-4 w-4" />
          </button>
        </div>
      ) : (
        <label
          htmlFor={id}
          className={`flex min-h-24 cursor-pointer flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed p-4 text-center text-sm transition-colors hover:border-brand-blue hover:bg-brand-blue-wash ${
            error ? "border-red-500/60" : "border-border"
          }`}
        >
          {icon}
          <span className="font-semibold">{capture ? t("Prendre ou choisir une photo") : t("Choisir une photo ou un PDF")}</span>
          <span className="text-xs text-muted-foreground">{t("JPG, PNG, WebP ou PDF — 5 Mo maximum")}</span>
        </label>
      )}
    </FormField>
  );
}

function ResellerRegister({ onSession }: { onSession: () => Promise<void> }) {
  const uid = useId().replace(/:/g, "");
  const [step, setStep] = useState(0);
  const [form, setForm] = useState<ResellerForm>(EMPTY_RESELLER);
  const [docFile, setDocFile] = useState<File | null>(null);
  const [photo, setPhoto] = useState<File | null>(null);
  const [gps, setGps] = useState<{ lat: number; lng: number; accuracy: number } | null>(null);
  const [gpsState, setGpsState] = useState<"idle" | "busy" | "error">("idle");
  const [remember, setRemember] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [serverError, setServerError] = useState("");
  const [busy, setBusy] = useState(false);
  const formRef = useRef<HTMLFormElement>(null);
  const steps = [t("Identité"), t("Commerce"), t("Emplacement"), t("Code secret")];

  const set = (key: keyof ResellerForm) => (value: string) => {
    setForm(current => ({ ...current, [key]: value }));
    if (errors[key]) setErrors(current => ({ ...current, [key]: "" }));
  };

  const checkFile = (file: File | null, key: string, setter: (file: File | null) => void) => {
    if (file && file.size > MAX_FILE) {
      setErrors(current => ({ ...current, [key]: t("Fichier trop lourd : 5 Mo maximum.") }));
      return;
    }
    setErrors(current => ({ ...current, [key]: "" }));
    setter(file);
  };

  const locate = () => {
    if (!navigator.geolocation) {
      setGpsState("error");
      return;
    }
    setGpsState("busy");
    navigator.geolocation.getCurrentPosition(
      position => {
        setGps({ lat: position.coords.latitude, lng: position.coords.longitude, accuracy: position.coords.accuracy });
        setGpsState("idle");
      },
      () => setGpsState("error"),
      { enableHighAccuracy: true, timeout: 15000 }
    );
  };

  const validate = (target: number) => {
    const next: Record<string, string> = {};
    if (target === 0) {
      if (form.lastName.trim().length < 2) next.lastName = t("Le nom est requis.");
      if (form.firstName.trim().length < 2) next.firstName = t("Le prénom est requis.");
      if (!isValidWhatsappNumber(form.phone)) next.phone = t("Numéro WhatsApp invalide.");
      if (form.phone2 && !isValidWhatsappNumber(form.phone2)) next.phone2 = t("Numéro invalide.");
      if (form.email.trim() && !isValidEmail(form.email)) next.email = t("Adresse e-mail invalide.");
    }
    if (target === 1) {
      if (form.businessName.trim().length < 2) next.businessName = t("Le nom du commerce est requis.");
      if (form.businessDocNumber.trim().length < 3) next.businessDocNumber = t("Le numéro du document de commerce est requis.");
      if (!docFile) next.businessDocFile = t("Joignez une photo ou un PDF du document de commerce.");
    }
    if (target === 2) {
      if (form.shopCity.trim().length < 2) next.shopCity = t("La ville ou le territoire du commerce est requis.");
      if (form.salesZone.trim().length < 3) next.salesZone = t("Indiquez où vous allez commencer à vendre.");
    }
    if (target === 3) {
      if (!isValidSecretCode(form.secretCode, [form.lastName, form.firstName, form.middleName]))
        next.secretCode = t("Le code ne respecte pas encore toutes les règles ci-dessous.");
      if (form.secretConfirm !== form.secretCode) next.secretConfirm = t("Les deux codes ne sont pas identiques.");
    }
    return next;
  };

  const focusFirst = (found: Record<string, string>) => {
    const key = Object.keys(STEP_FIELDS).find(name => found[name]);
    if (key) window.setTimeout(() => formRef.current?.querySelector<HTMLElement>(`#${uid}-${key}`)?.focus(), 0);
  };

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const found = validate(step);
    setErrors(found);
    if (Object.keys(found).length) {
      focusFirst(found);
      return;
    }
    if (step < 3) {
      setStep(step + 1);
      return;
    }
    setBusy(true);
    setServerError("");
    try {
      await registerReseller({
        lastName: form.lastName.trim(),
        middleName: form.middleName.trim(),
        firstName: form.firstName.trim(),
        phone: form.phone,
        phone2: form.phone2,
        email: form.email.trim(),
        idNumber: form.idNumber.trim(),
        businessName: form.businessName.trim(),
        businessDocType: form.businessDocType,
        businessDocNumber: form.businessDocNumber.trim(),
        businessDocFile: docFile as File,
        shopCity: form.shopCity.trim(),
        shopLocality: form.shopLocality.trim(),
        shopAvenue: form.shopAvenue.trim(),
        shopNumber: form.shopNumber.trim(),
        shopLandmark: form.shopLandmark.trim(),
        salesZone: form.salesZone.trim(),
        latitude: gps?.lat ?? null,
        longitude: gps?.lng ?? null,
        locationPhoto: photo,
        secretCode: form.secretCode,
        remember,
      });
      await onSession();
    } catch (error) {
      if (error instanceof ApiError) {
        const mapped: Record<string, string> = {};
        for (const [key, message] of Object.entries(error.fieldErrors))
          if (SERVER_TO_FORM[key]) mapped[SERVER_TO_FORM[key]] = message;
        if (Object.keys(mapped).length) {
          setErrors(mapped);
          setStep(Math.min(...Object.keys(mapped).map(key => STEP_FIELDS[key] ?? 3)));
          focusFirst(mapped);
        }
      }
      setServerError(error instanceof Error ? error.message : t("Inscription impossible."));
    } finally {
      setBusy(false);
    }
  };

  const text = (
    key: keyof ResellerForm,
    label: string,
    options: { optional?: boolean; hint?: string; placeholder?: string; autoComplete?: string; list?: string; type?: string; inputMode?: "tel" | "email" | "text" } = {}
  ) => (
    <FormField id={`${uid}-${key}`} label={label} optional={options.optional} hint={options.hint} error={errors[key]}>
      <Input
        id={`${uid}-${key}`}
        type={options.type ?? "text"}
        inputMode={options.inputMode}
        value={form[key]}
        onChange={event => set(key)(options.type === "tel" ? normalizeWhatsappNumber(event.target.value) : event.target.value)}
        autoComplete={options.autoComplete ?? "off"}
        list={options.list}
        aria-invalid={Boolean(errors[key])}
        aria-describedby={describedBy(`${uid}-${key}`, errors[key], options.hint)}
        className={`h-12 ${options.type === "tel" ? "font-mono" : ""}`}
        placeholder={options.placeholder}
      />
    </FormField>
  );

  return (
    <form ref={formRef} noValidate onSubmit={submit} className="space-y-6">
      <div>
        <h2 className="text-2xl font-semibold tracking-[-.035em]">{t("Devenir revendeur")}</h2>
        <p className="mt-2 text-sm leading-6 text-muted-foreground">{t("Votre dossier est vérifié par Virunga avant la première vente.")}</p>
      </div>
      <StepIndicator steps={steps} current={step} />
      <datalist id={`${uid}-places`}>
        {PLACE_SUGGESTIONS.map(place => <option key={place} value={place} />)}
      </datalist>

      {step === 0 && (
        <fieldset className="space-y-4">
          <legend className="sr-only">{steps[0]}</legend>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {text("lastName", t("Nom"), { autoComplete: "family-name", placeholder: "Ex. Kahindo" })}
            {text("middleName", t("Postnom"), { optional: true, autoComplete: "additional-name" })}
          </div>
          {text("firstName", t("Prénom"), { autoComplete: "given-name", placeholder: "Ex. Furaha" })}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {text("phone", t("Numéro WhatsApp"), { type: "tel", inputMode: "tel", autoComplete: "tel", placeholder: "0993 456 789" })}
            {text("phone2", t("Second numéro"), { optional: true, type: "tel", inputMode: "tel", placeholder: "0970 000 000" })}
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {text("email", t("E-mail"), { optional: true, type: "email", inputMode: "email", autoComplete: "email" })}
            {text("idNumber", t("N° carte d'électeur / pièce d'identité"), { optional: true })}
          </div>
        </fieldset>
      )}

      {step === 1 && (
        <fieldset className="space-y-4">
          <legend className="sr-only">{steps[1]}</legend>
          {text("businessName", t("Nom du commerce"), { placeholder: t("Ex. Boutique La Grâce") })}
          <FormField id={`${uid}-businessDocType`} label={t("Document de commerce")} hint={t("Un document que seul le commerçant détient.")}>
            <select
              id={`${uid}-businessDocType`}
              value={form.businessDocType}
              onChange={event => set("businessDocType")(event.target.value)}
              aria-describedby={`${uid}-businessDocType-hint`}
              className="h-12 w-full rounded-xl border border-input bg-background px-4 text-sm focus-visible:outline-2 focus-visible:outline-brand-blue"
            >
              {(Object.keys(DOC_TYPE_LABELS) as BusinessDocType[]).map(key => (
                <option key={key} value={key}>{t(DOC_TYPE_LABELS[key])}</option>
              ))}
            </select>
          </FormField>
          {text("businessDocNumber", t("Numéro du document"), { placeholder: "Ex. CD/GOM/RCCM/24-A-01234" })}
          <FilePicker
            id={`${uid}-businessDocFile`}
            label={t("Copie du document")}
            hint={t("Photo lisible ou scan PDF : il est vu uniquement par l'équipe Virunga.")}
            error={errors.businessDocFile}
            file={docFile}
            onChange={file => checkFile(file, "businessDocFile", setDocFile)}
            icon={<FileUp aria-hidden className="h-6 w-6" />}
          />
        </fieldset>
      )}

      {step === 2 && (
        <fieldset className="space-y-4">
          <legend className="sr-only">{steps[2]}</legend>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {text("shopCity", t("Ville ou territoire"), { list: `${uid}-places`, placeholder: "Ex. Goma" })}
            {text("shopLocality", t("Commune, quartier ou village"), { optional: true, placeholder: "Ex. Katindo" })}
          </div>
          <div className="grid grid-cols-[1fr_7rem] gap-4">
            {text("shopAvenue", t("Avenue"), { optional: true })}
            {text("shopNumber", t("Numéro"), { optional: true })}
          </div>
          {text("shopLandmark", t("Point de repère"), { optional: true, placeholder: t("Ex. en face du marché Virunga") })}
          {text("salesZone", t("Où allez-vous commencer à vendre ?"), {
            placeholder: t("Ex. Katindo, Mabanga Sud et Office"),
            hint: t("Quartiers ou villages que vous desservez."),
          })}
          <FormField id={`${uid}-gps`} label={t("Position GPS du point de vente")} optional error={errors.gps}
            hint={gps ? undefined : t("Renforce la sécurité : la boutique est retrouvée sur la carte.")}>
            {gps ? (
              <div className="flex items-center gap-2 rounded-xl border border-green-600/40 bg-green-600/5 p-4 text-sm">
                <MapPin aria-hidden className="h-5 w-5 shrink-0 text-success-ink" />
                <span className="min-w-0 flex-1 font-mono text-xs">
                  {gps.lat.toFixed(5)}, {gps.lng.toFixed(5)} <span className="text-muted-foreground">(± {nf(gps.accuracy)} m)</span>
                </span>
                <button type="button" onClick={() => setGps(null)} aria-label={t("Retirer la position")} title={t("Retirer la position")} className="flex h-11 w-11 items-center justify-center rounded-xl hover:bg-muted lg:h-9 lg:w-9">
                  <X aria-hidden className="h-4 w-4" />
                </button>
              </div>
            ) : (
              <Button id={`${uid}-gps`} type="button" variant="outline" onClick={locate} disabled={gpsState === "busy"} className="h-12 w-full rounded-xl">
                {gpsState === "busy" ? <Loader2 aria-hidden className="mr-2 h-4 w-4 animate-spin" /> : <LocateFixed aria-hidden className="mr-2 h-4 w-4" />}
                {gpsState === "error" ? t("Position indisponible — réessayer") : t("Utiliser ma position actuelle")}
              </Button>
            )}
          </FormField>
          <FilePicker
            id={`${uid}-locationPhoto`}
            label={t("Photo de l'emplacement")}
            optional
            capture
            hint={t("Façade ou enseigne de la boutique, si possible.")}
            error={errors.locationPhoto}
            file={photo}
            onChange={file => checkFile(file, "locationPhoto", setPhoto)}
            icon={<Camera aria-hidden className="h-6 w-6" />}
          />
        </fieldset>
      )}

      {step === 3 && (
        <fieldset className="space-y-4">
          <legend className="sr-only">{steps[3]}</legend>
          <dl className="divide-y divide-border rounded-xl border border-border text-sm">
            {[
              [t("Revendeur"), `${form.firstName} ${form.lastName.toUpperCase()} ${form.middleName}`.trim()],
              [t("Commerce"), form.businessName],
              [t("Document"), `${t(DOC_TYPE_LABELS[form.businessDocType])} · ${form.businessDocNumber}`],
              [t("Zone de vente"), form.salesZone],
              [t("Pièces jointes"), [docFile ? t("document") : "", photo ? t("photo") : "", gps ? "GPS" : ""].filter(Boolean).join(" · ")],
            ].map(([label, value]) => (
              <div key={label} className="flex justify-between gap-2 px-4 py-2">
                <dt className="text-muted-foreground">{label}</dt>
                <dd className="min-w-0 truncate text-right font-semibold">{value}</dd>
              </div>
            ))}
          </dl>
          <input type="text" name="username" autoComplete="username" value={`${form.lastName} ${form.firstName}`} readOnly hidden />
          <SecretCodeInput
            id={`${uid}-secretCode`}
            label={t("Choisissez votre code secret")}
            value={form.secretCode}
            onChange={set("secretCode")}
            error={errors.secretCode}
            mode="create"
            names={[form.lastName, form.firstName, form.middleName]}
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
        </fieldset>
      )}

      <ServerAlert message={serverError} />
      <div className="flex gap-2">
        {step > 0 && (
          <Button type="button" variant="outline" onClick={() => setStep(step - 1)} className="min-h-12 rounded-xl px-4">
            <ArrowLeft aria-hidden className="h-5 w-5" />
            <span className="sr-only sm:not-sr-only sm:ml-1">{t("Retour")}</span>
          </Button>
        )}
        <Button type="submit" disabled={busy} className="vse-auth-cta min-h-12 flex-1 rounded-xl text-sm font-semibold">
          {busy && <Loader2 aria-hidden className="mr-2 h-5 w-5 animate-spin" />}
          {busy ? t("Envoi du dossier…") : step < 3 ? t("Continuer") : t("Envoyer mon dossier")}
          {!busy && step < 3 && <ArrowRight aria-hidden className="ml-2 h-5 w-5" />}
          {!busy && step === 3 && <ShieldCheck aria-hidden className="ml-2 h-5 w-5" />}
        </Button>
      </div>
    </form>
  );
}

// ---------------------------------------------------------------------------
// Revendeur connecté
// ---------------------------------------------------------------------------
function StatusBanner({ data }: { data: ResellerDashboard }) {
  const { reseller } = data;
  if (reseller.status === "APPROVED")
    return (
      <div className="flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-4 text-sm">
        <BadgeCheck aria-hidden className="h-5 w-5 shrink-0" />
        <p><span className="font-semibold">{t("Revendeur agréé")}</span> — {t("vous pouvez vendre du crédit à vos clients.")}</p>
      </div>
    );
  if (reseller.status === "PENDING")
    return (
      <div className="flex items-start gap-2 rounded-xl border border-amber-500/40 bg-amber-500/10 px-4 py-4 text-sm">
        <Clock3 aria-hidden className="mt-1 h-5 w-5 shrink-0" />
        <div>
          <p className="font-semibold">{t("Dossier en cours de vérification")}</p>
          <p className="mt-1 leading-6 text-muted-foreground">
            {t("Virunga contrôle votre document de commerce et votre emplacement. La vente s'ouvrira automatiquement dès l'agrément.")}
          </p>
        </div>
      </div>
    );
  return (
    <div role="alert" className="flex items-start gap-2 rounded-xl border border-red-500/40 bg-red-500/10 px-4 py-4 text-sm">
      <AlertTriangle aria-hidden className="mt-1 h-5 w-5 shrink-0" />
      <div>
        <p className="font-semibold">{t(reseller.status_label)}</p>
        {reseller.status_reason && <p className="mt-1 text-muted-foreground">{t("Motif")} : {reseller.status_reason}</p>}
        <p className="mt-1 text-muted-foreground">{t("Contactez votre agence Virunga pour régulariser le dossier.")}</p>
      </div>
    </div>
  );
}

function Kpi({ icon, label, value, sub, tone = "blue" }: { icon: ReactNode; label: string; value: string; sub?: string; tone?: "blue" | "amber" | "emerald" }) {
  const tones = {
    blue: "bg-brand-blue/10 text-brand-blue-ink",
    amber: "bg-amber-500/10 text-amber-700 dark:text-amber-400",
    emerald: "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400",
  } as const;
  return (
    <div className="vse-card-hover group rounded-xl border border-border bg-card p-4 shadow-sm sm:p-6">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{label}</p>
        <span className={`flex h-9 w-9 items-center justify-center rounded-xl ${tones[tone]}`}>{icon}</span>
      </div>
      <p className="mt-4 text-2xl font-semibold tracking-[-.03em] tabular-nums">{value}</p>
      {sub && <p className="mt-1 text-xs text-muted-foreground">{sub}</p>}
    </div>
  );
}

async function copyText(value: string) {
  try {
    await navigator.clipboard.writeText(value);
    return true;
  } catch {
    return false;
  }
}

function ResellerHome({
  data,
  setData,
  reload,
  signOut,
}: {
  data: ResellerDashboard;
  setData: (data: ResellerDashboard) => void;
  reload: () => Promise<void>;
  signOut: () => Promise<void>;
}) {
  const { reseller, stats } = data;
  const [sales, setSales] = useState<ResellerSale[]>([]);
  const [salesError, setSalesError] = useState("");
  const [salesPage, setSalesPage] = useState<{ page: number; hasNext: boolean; count: number }>({ page: 1, hasNext: false, count: 0 });
  const [loadingMore, setLoadingMore] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const loadSales = useCallback(async () => {
    try {
      const result = await getResellerSales(1);
      setSales(result.sales);
      setSalesPage({ page: 1, hasNext: Boolean(result.pagination?.has_next), count: result.pagination?.count ?? result.sales.length });
      setSalesError("");
    } catch (error) {
      setSalesError(error instanceof Error ? error.message : t("Historique indisponible."));
    }
  }, []);

  useEffect(() => {
    void loadSales();
  }, [loadSales]);

  // Un dossier en attente se met à jour seul quand l'administrateur l'agrée.
  useEffect(() => {
    if (reseller.status !== "PENDING") return;
    const timer = window.setInterval(() => void reload().catch(() => undefined), 30000);
    return () => window.clearInterval(timer);
  }, [reseller.status, reload]);

  // Ventes plus anciennes : page suivante ajoutée à la liste (l'API ne renvoie jamais tout l'historique).
  const loadMoreSales = async () => {
    setLoadingMore(true);
    try {
      const next = salesPage.page + 1;
      const result = await getResellerSales(next);
      setSales(current => [...current, ...result.sales.filter(sale => !current.some(item => item.id === sale.id))]);
      setSalesPage({ page: next, hasNext: Boolean(result.pagination?.has_next), count: result.pagination?.count ?? salesPage.count });
    } catch (error) {
      setSalesError(error instanceof Error ? error.message : t("Historique indisponible."));
    } finally {
      setLoadingMore(false);
    }
  };

  const refresh = async () => {
    setRefreshing(true);
    try {
      await Promise.all([reload(), loadSales()]);
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <div className="vse-page-in vse-auth-paper min-h-screen overflow-x-clip text-foreground">
      <TopBar>
        <Button variant="ghost" size="sm" onClick={() => void signOut()} className="min-h-9 rounded-full">
          <LogOut aria-hidden className="h-4 w-4 sm:mr-2" />
          <span className="hidden sm:inline">{t("Se déconnecter")}</span>
        </Button>
      </TopBar>
      <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
        <div className="relative isolate overflow-hidden rounded-xl bg-[#060c1a] px-6 py-6 text-white shadow-sm sm:px-8 sm:py-8">
          <img src="/img/pylones-champs.jpg" alt="" aria-hidden className="absolute inset-0 -z-20 h-full w-full object-cover opacity-45" />
          <div aria-hidden className="vse-auth-veil absolute inset-0 -z-10" />
          <div className="flex flex-wrap items-end justify-between gap-6">
            <div className="min-w-0">
              <p className="flex items-center gap-2 text-sm text-white/70">
                {t("Bonjour")} {reseller.first_name}
                <Hand aria-hidden className="h-4 w-4" />
              </p>
              <h1 className="mt-1 truncate text-2xl font-semibold tracking-[-.04em]">{reseller.business_name}</h1>
              <p className="mt-4 flex flex-wrap items-center gap-2 text-sm text-white/75">
                <span className="rounded-full bg-white/10 px-2 py-1 font-mono text-xs font-semibold text-white ring-1 ring-white/20">{reseller.reseller_code}</span>
                <span className="inline-flex items-center gap-1"><MapPin aria-hidden className="h-4 w-4" />{reseller.shop_address || reseller.shop_city}</span>
                {reseller.is_demo && <span className="rounded-full bg-amber-400/20 px-2 py-1 text-xs font-semibold text-amber-200">DEMO</span>}
              </p>
            </div>
            <div className="flex items-center gap-2">
              <div className="vse-auth-glass hidden rounded-xl px-4 py-4 sm:block">
                <p className="text-xs font-semibold uppercase tracking-[.16em] text-white/60">{t("Aujourd'hui")}</p>
                <p className="text-lg font-semibold tabular-nums">{formatCdf(stats.today_amount_cdf)}</p>
              </div>
              <Button variant="outline" onClick={() => void refresh()} disabled={refreshing}
                className="rounded-full border-white/25 bg-white/10 text-white hover:bg-white/20 hover:text-white">
                <RefreshCw aria-hidden className={`mr-2 h-4 w-4 ${refreshing ? "animate-spin" : ""}`} />
                {t("Actualiser")}
              </Button>
            </div>
          </div>
        </div>

        <StatusBanner data={data} />

        <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
          <Kpi tone="blue" icon={<ReceiptText aria-hidden className="h-4 w-4" />} label={t("Ventes du jour")} value={nf(stats.today_count)} sub={formatCdf(stats.today_amount_cdf)} />
          <Kpi tone="blue" icon={<Wallet aria-hidden className="h-4 w-4" />} label={t("Total encaissé")} value={formatCdf(stats.total_amount_cdf)} sub={`${nf(stats.total_count)} ${t("ventes")}`} />
          <Kpi tone="blue" icon={<Zap aria-hidden className="h-4 w-4" />} label={t("Énergie vendue")} value={formatKwh(stats.total_energy_kwh)} sub={t("depuis l'agrément")} />
          <Kpi tone="blue" icon={<Users aria-hidden className="h-4 w-4" />} label={t("Clients servis")} value={nf(stats.customers)} sub={t("compteurs distincts")} />
        </div>

        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1.35fr)_minmax(0,1fr)]">
          <SellPanel
            data={data}
            onSold={(result, nextStats) => {
              setData({ ...data, stats: nextStats });
              setSales(current => [result, ...current]);
            }}
          />
          <ShopCard data={data} />
        </div>

        <SalesHistory sales={sales} error={salesError} total={salesPage.count}
          onMore={salesPage.hasNext ? () => void loadMoreSales() : undefined} loadingMore={loadingMore} />
      </main>
    </div>
  );
}

// 500 FC (0,8 kWh au tarif de 625 FC) : la plus petite vente, utile aussi pour la démonstration.
const QUICK_AMOUNTS = [500, 2500, 5000, 10000, 25000, 50000];

function SellPanel({
  data,
  onSold,
}: {
  data: ResellerDashboard;
  onSold: (sale: ResellerSale, stats: ResellerDashboard["stats"]) => void;
}) {
  const uid = useId().replace(/:/g, "");
  const canSell = data.reseller.can_sell;
  const rate = data.tariff.cdf_per_kwh || 625;
  const [meterCode, setMeterCode] = useState("");
  const [meter, setMeter] = useState<MeterLookup | null>(null);
  const [amount, setAmount] = useState(5000);
  const [custom, setCustom] = useState("");
  const [customerPhone, setCustomerPhone] = useState("");
  const [sendWhatsapp, setSendWhatsapp] = useState(true);
  // Redemandé à chaque vente, jamais gardé après (effacé après la vente ou l'erreur).
  const [saleSecret, setSaleSecret] = useState("");
  const [busy, setBusy] = useState<"" | "lookup" | "sell">("");
  const [error, setError] = useState("");
  const [result, setResult] = useState<(ResellerSale & { token: string; delivery: { household: string; customer: string } }) | null>(null);
  const [copied, setCopied] = useState(false);

  const effective = custom ? Number(custom) : amount;
  const kwh = effective > 0 ? Math.floor((effective / rate) * 1000) / 1000 : 0;

  const verify = async (event?: FormEvent) => {
    event?.preventDefault();
    setError("");
    if (!isValidMeterCode(meterCode)) {
      setError(t("Le code compteur doit contenir exactement 20 chiffres."));
      return;
    }
    setBusy("lookup");
    try {
      setMeter(await lookupMeter(meterCode));
    } catch (cause) {
      setMeter(null);
      setError(cause instanceof Error ? cause.message : t("Compteur introuvable."));
    } finally {
      setBusy("");
    }
  };

  const sell = async (event: FormEvent) => {
    event.preventDefault();
    setError("");
    if (!meter) return;
    if (!Number.isFinite(effective) || effective < 500) {
      setError(t("Montant minimum : 500 FC."));
      return;
    }
    if (customerPhone && !isValidWhatsappNumber(customerPhone)) {
      setError(t("Numéro du client invalide."));
      return;
    }
    if (!saleSecret) {
      setError(t("Tapez votre code secret pour confirmer la vente."));
      return;
    }
    setBusy("sell");
    try {
      const sale = await sellCredit({ meterCode, amountCdf: Math.round(effective), customerPhone, sendWhatsapp, secretCode: saleSecret });
      setResult(sale);
      onSold(sale, sale.stats);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("Vente impossible."));
    } finally {
      setSaleSecret("");
      setBusy("");
    }
  };

  const restart = () => {
    setResult(null);
    setMeter(null);
    setMeterCode("");
    setCustom("");
    setCustomerPhone("");
    setCopied(false);
    window.setTimeout(() => document.getElementById(`${uid}-meter`)?.focus(), 0);
  };

  const whatsappShare = result
    ? `https://wa.me/${(customerPhone || "").replace(/\D/g, "")}?text=${encodeURIComponent(
        `${t("Virunga Smart Energy — votre code de recharge, à taper au clavier du compteur")} (${formatKwh(result.energy_kwh)}) :\n${groupKeypadCode(result.token)}`
      )}`
    : "";

  return (
    <section aria-labelledby={`${uid}-title`} className="relative overflow-hidden rounded-xl border border-border bg-card shadow-sm">
      <div className="border-b border-border bg-brand-blue px-6 py-6 text-white">
        <h2 id={`${uid}-title`} className="flex items-center gap-2 text-lg font-semibold tracking-tight">
          <Zap aria-hidden className="h-5 w-5" />
          {t("Vendre du crédit")}
        </h2>
        <p className="mt-1 text-sm text-white/80">{t("1 kWh = {r} FC · le token est signé par Virunga Smart Energy.", { r: nf(rate) })}</p>
      </div>

      <div className="p-6 sm:p-6">
        {result ? (
          <div className="space-y-4" role="status">
            <div className="flex items-center gap-2">
              <CheckCircle2 aria-hidden className="h-6 w-6 shrink-0" />
              <div>
                <p className="text-lg font-semibold">{t("Token émis : {k}", { k: formatKwh(result.energy_kwh) })}</p>
                <p className="text-sm text-muted-foreground">{formatCdf(result.amount_cdf)} · {result.holder} · {formatMeterCode(result.meter_code)}</p>
              </div>
            </div>
            <div className="rounded-xl border-2 border-dashed border-brand-blue/50 bg-brand-blue-wash p-4">
              <p className="text-xs font-semibold uppercase tracking-wider text-brand-blue-ink">{t("Code à taper sur le clavier du compteur")}</p>
              <p className="mt-2 break-all font-mono text-lg font-semibold leading-7 tracking-wider">{groupKeypadCode(result.token)}</p>
            </div>
            <div className="grid gap-2 sm:grid-cols-2">
              <Button type="button" variant="outline" className="h-11 rounded-xl" onClick={async () => setCopied(await copyText(result.token))}>
                <Copy aria-hidden className="mr-2 h-4 w-4" />
                {copied ? t("Copié !") : t("Copier le token")}
              </Button>
              <Button asChild variant="outline" className="h-11 rounded-xl">
                <a href={whatsappShare} target="_blank" rel="noreferrer">
                  <MessageCircle aria-hidden className="mr-2 h-4 w-4" />
                  {t("Partager sur WhatsApp")}
                </a>
              </Button>
            </div>
            <p className="text-xs leading-5 text-muted-foreground">
              {result.delivery.household === "queued"
                ? t("Envoi automatique au foyer en cours (WhatsApp / SMS / e-mail selon la configuration du serveur).")
                : t("Aucun envoi automatique : remettez le token au client.")}
            </p>
            <Button type="button" onClick={restart} className="h-12 w-full rounded-xl bg-brand-blue text-sm font-semibold">
              {t("Nouvelle vente")}
            </Button>
          </div>
        ) : (
          <div className={canSell ? "" : "pointer-events-none select-none opacity-50"} aria-disabled={!canSell}>
            <form noValidate onSubmit={verify} className="space-y-2">
              <FormField id={`${uid}-meter`} label={t("1. Code du compteur du client")} hint={t("{n}/20 chiffres", { n: meterCode.length })}>
                <div className="flex gap-2">
                  <Input
                    id={`${uid}-meter`}
                    inputMode="numeric"
                    value={formatMeterCode(meterCode)}
                    onChange={event => {
                      setMeterCode(normalizeMeterCode(event.target.value));
                      setMeter(null);
                    }}
                    className="h-12 flex-1 font-mono text-base tracking-wider"
                    placeholder="0000 0000 0000 0000 0000"
                    maxLength={24}
                    disabled={!canSell}
                    aria-describedby={`${uid}-meter-hint`}
                  />
                  <Button type="submit" variant="outline" disabled={!canSell || busy === "lookup"} className="h-12 rounded-xl px-4">
                    {busy === "lookup" ? <Loader2 aria-hidden className="h-4 w-4 animate-spin" /> : <Search aria-hidden className="h-4 w-4" />}
                    <span className="ml-2 hidden sm:inline">{t("Vérifier")}</span>
                  </Button>
                </div>
              </FormField>
            </form>

            {meter && (
              <form noValidate onSubmit={sell} className="mt-4 space-y-6">
                <div className="flex items-center gap-2 rounded-xl border border-emerald-500/30 bg-emerald-500/5 p-4">
                  <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-emerald-600 text-white"><Gauge aria-hidden className="h-5 w-5" /></span>
                  <div className="min-w-0">
                    <p className="font-semibold">{meter.holder}</p>
                    <p className="truncate text-xs text-muted-foreground">
                      {[meter.locality, meter.city, meter.sector].filter(Boolean).join(" · ") || t("Compteur Virunga")}
                      {!meter.registered && ` · ${t("espace abonné non activé")}`}
                    </p>
                  </div>
                </div>
                <div>
                  <p className="text-sm font-semibold">{t("2. Montant encaissé")}</p>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {QUICK_AMOUNTS.map(value => (
                      <button
                        key={value}
                        type="button"
                        aria-pressed={!custom && amount === value}
                        onClick={() => {
                          setAmount(value);
                          setCustom("");
                        }}
                        className={`min-h-11 rounded-xl border px-4 text-sm font-semibold transition-colors ${
                          !custom && amount === value ? "border-brand-blue bg-brand-blue text-white" : "border-border hover:border-brand-blue"
                        }`}
                      >
                        {nf(value)}
                      </button>
                    ))}
                  </div>
                  <FormField id={`${uid}-custom`} label={t("Autre montant (FC)")} optional className="mt-4">
                    <Input id={`${uid}-custom`} inputMode="numeric" value={custom}
                      onChange={event => setCustom(event.target.value.replace(/\D/g, "").slice(0, 7))} className="h-12" placeholder="Ex. 7500" />
                  </FormField>
                  <p className="mt-4 rounded-xl bg-muted/60 px-4 py-4 text-sm">
                    {t("Le client reçoit")} <span className="font-semibold">{formatKwh(kwh)}</span> {t("pour")} <span className="font-semibold">{formatCdf(effective || 0)}</span>
                  </p>
                </div>
                <FormField id={`${uid}-phone`} label={t("3. WhatsApp du client")} optional hint={t("Pour lui envoyer le token directement.")}>
                  <Input id={`${uid}-phone`} type="tel" inputMode="tel" value={customerPhone}
                    onChange={event => setCustomerPhone(normalizeWhatsappNumber(event.target.value))} className="h-12 font-mono" placeholder="0993 456 789"
                    aria-describedby={`${uid}-phone-hint`} />
                </FormField>
                <label className="flex cursor-pointer items-center gap-2 text-sm">
                  <input type="checkbox" checked={sendWhatsapp} onChange={event => setSendWhatsapp(event.target.checked)} className="h-5 w-5 accent-brand-blue" />
                  {t("Envoyer aussi le token aux responsables du foyer")}
                </label>
                <SecretCodeInput id={`${uid}-sale-secret`} label={t("4. Votre code secret (confirmation)")} value={saleSecret}
                  onChange={setSaleSecret} mode="login" />
                <Button type="submit" disabled={busy === "sell"} className="vse-auth-cta h-12 w-full rounded-xl text-sm font-semibold">
                  {busy === "sell" ? <Loader2 aria-hidden className="mr-2 h-5 w-5 animate-spin" /> : <ShieldCheck aria-hidden className="mr-2 h-5 w-5" />}
                  {t("Émettre le token")}
                </Button>
              </form>
            )}
            {error && (
              <p role="alert" className="mt-4 flex items-start gap-2 rounded-xl border border-red-500/40 bg-red-500/5 p-4 text-sm">
                <XCircle aria-hidden className="h-4 w-4 text-danger-ink" />
                {error}
              </p>
            )}
          </div>
        )}
      </div>
      {!canSell && !result && (
        <div className="absolute inset-x-0 bottom-0 top-[88px] flex items-center justify-center p-6">
          <div className="max-w-xs rounded-xl border border-border bg-card/95 p-6 text-center shadow-sm backdrop-blur">
            <LockKeyhole aria-hidden className="mx-auto h-6 w-6" />
            <p className="mt-2 font-semibold">{t("Vente verrouillée")}</p>
            <p className="mt-1 text-sm leading-6 text-muted-foreground">{t("Elle s'ouvrira dès que Virunga aura agréé votre dossier.")}</p>
          </div>
        </div>
      )}
    </section>
  );
}

function ShopCard({ data }: { data: ResellerDashboard }) {
  const { reseller } = data;
  const rows: Array<[string, string]> = [
    [t("Titulaire"), `${reseller.first_name} ${reseller.last_name.toUpperCase()} ${reseller.middle_name}`.trim()],
    [t("Document"), `${t(DOC_TYPE_LABELS[reseller.business_doc_type])} · ${reseller.business_doc_number}`],
    [t("Adresse"), [reseller.shop_address, reseller.shop_landmark && `(${reseller.shop_landmark})`].filter(Boolean).join(" ") || "—"],
    [t("Zone de vente"), reseller.sales_zone],
    [t("WhatsApp"), [reseller.phone, reseller.phone_2].filter(Boolean).join(" · ")],
  ];
  return (
    <section className="rounded-xl border border-border bg-card p-6 shadow-sm sm:p-6">
      <h2 className="flex items-center gap-2 text-lg font-semibold"><Store aria-hidden className="h-5 w-5" />{t("Mon point de vente")}</h2>
      <dl className="mt-4 space-y-4 text-sm">
        {rows.map(([label, value]) => (
          <div key={label}>
            <dt className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{label}</dt>
            <dd className="mt-1 font-normal leading-6">{value}</dd>
          </div>
        ))}
      </dl>
      <div className="mt-4 flex flex-wrap gap-2 text-xs">
        <span className={`inline-flex items-center gap-1 rounded-full px-2 py-1 font-semibold ${reseller.has_document ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400" : "bg-muted text-muted-foreground"}`}>
          <FileCheck2 aria-hidden className="h-4 w-4" />{reseller.has_document ? t("Document transmis") : t("Document absent")}
        </span>
        <span className={`inline-flex items-center gap-1 rounded-full px-2 py-1 font-semibold ${reseller.has_location_photo ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400" : "bg-muted text-muted-foreground"}`}>
          <Camera aria-hidden className="h-4 w-4" />{reseller.has_location_photo ? t("Photo transmise") : t("Sans photo")}
        </span>
        {reseller.latitude != null && reseller.longitude != null && (
          <a
            href={`https://www.openstreetmap.org/?mlat=${reseller.latitude}&mlon=${reseller.longitude}#map=18/${reseller.latitude}/${reseller.longitude}`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 rounded-full bg-brand-blue-wash px-2 py-1 font-semibold text-brand-blue-ink hover:underline"
          >
            <MapPin aria-hidden className="h-4 w-4" />{t("Voir sur la carte")}
          </a>
        )}
      </div>
    </section>
  );
}

function SalesHistory({ sales, error, total, onMore, loadingMore }: {
  sales: ResellerSale[]; error: string; total: number; onMore?: () => void; loadingMore?: boolean;
}) {
  const [copiedId, setCopiedId] = useState<number | null>(null);
  return (
    <section className="rounded-xl border border-border bg-card shadow-sm">
      <div className="flex items-center justify-between gap-2 border-b border-border px-6 py-4 sm:px-6">
        <h2 className="flex items-center gap-2 text-lg font-semibold"><ReceiptText aria-hidden className="h-5 w-5" />{t("Historique des ventes")}</h2>
        <span className="text-xs text-muted-foreground">{t("{n} sur {total}", { n: sales.length, total: Math.max(total, sales.length) })}</span>
      </div>
      {error ? (
        <p role="alert" className="flex items-start gap-2 p-6 text-sm text-danger-ink">
          <XCircle aria-hidden className="h-4 w-4" />
          {error}
        </p>
      ) : sales.length === 0 ? (
        <div className="p-10 text-center text-sm text-muted-foreground">
          <ReceiptText aria-hidden className="mx-auto mb-2 h-6 w-6" />
          {t("Aucune vente pour le moment. Votre première vente apparaîtra ici.")}
        </div>
      ) : (
        <ul className="divide-y divide-border">
          {sales.map(sale => (
            <li key={sale.id} className="grid grid-cols-[1fr_auto] items-center gap-x-4 gap-y-1 px-6 py-4 sm:grid-cols-[9rem_1fr_8rem_7rem_auto] sm:px-6">
              <p className="text-xs text-muted-foreground">
                {formatDateTime(sale.created_at)}
              </p>
              <p className="order-first col-span-2 min-w-0 truncate font-semibold sm:order-none sm:col-span-1">
                {sale.holder} <span className="font-mono text-xs font-normal text-muted-foreground">…{sale.meter_code.slice(-6)}</span>
              </p>
              <p className="text-sm font-semibold sm:text-right">{formatCdf(sale.amount_cdf)}</p>
              <p className="hidden text-sm text-muted-foreground sm:block sm:text-right">{formatKwh(sale.energy_kwh)}</p>
              <div className="col-span-2 flex items-center justify-between gap-2 sm:col-span-1 sm:justify-end">
                <span className={`inline-flex items-center gap-1 rounded-full px-2 py-1 text-xs font-semibold ${sale.token_used ? "bg-green-600/10 text-success-ink" : "bg-amber-500/10 text-warning-ink"}`}>
                  {sale.token_used ? <CheckCircle2 aria-hidden className="h-4 w-4" /> : <Clock3 aria-hidden className="h-4 w-4" />}
                  {sale.token_used ? t("Utilisé") : t("En attente")}
                </span>
                {sale.token && (
                  <button
                    type="button"
                    onClick={async () => {
                      if (await copyText(sale.token ?? "")) setCopiedId(sale.id);
                    }}
                    aria-label={t("Copier le token")}
                    title={t("Copier le token")}
                    className="flex h-11 w-11 items-center justify-center rounded-xl hover:bg-muted lg:h-9 lg:w-9"
                  >
                    {copiedId === sale.id ? <CheckCircle2 aria-hidden className="h-4 w-4" /> : <Copy aria-hidden className="h-4 w-4" />}
                  </button>
                )}
              </div>
            </li>
          ))}
        </ul>
      )}
      {onMore && !error && (
        <div className="border-t border-border p-4 text-center">
          <Button type="button" variant="outline" onClick={onMore} disabled={loadingMore} className="rounded-full px-6">
            {loadingMore && <Loader2 aria-hidden className="mr-2 h-4 w-4 animate-spin" />}
            {t("Voir les ventes plus anciennes")}
          </Button>
        </div>
      )}
    </section>
  );
}
