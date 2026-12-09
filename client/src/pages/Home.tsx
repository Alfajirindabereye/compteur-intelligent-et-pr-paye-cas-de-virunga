import React, { useEffect, useId, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { alertTitle } from "@/lib/alertLabels";
import { isActiveRelayStatus, newIdempotencyKey, RELAY_STATUS_LABEL } from "@/lib/relayCommands";
import { RelayCommandHistory } from "@/components/vse/RelayCommandHistory";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  acknowledgeAlert,
  askDjangoAssistant,
  clearSubscriberSession,
  downloadReceiptPdf,
  getBudget,
  getProfile,
  loginSubscriber,
  logoutSubscriber,
  hasSessionHint,
  refreshSubscriberSession,
  registerSubscriber,
  requestRelayCommand,
  sendTestNotification,
  updateBudget,
  deleteBudget,
  updateProfile,
  useDjangoConsumption,
  useDjangoDashboard,
  useDjangoDevices,
  useLocalNews,
  type ChannelState,
  type DjangoSnapshot,
  type NotificationChannel,
  type SubscriberLogin,
  type SubscriberRegistration,
} from "@/lib/djangoEnergy";
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  BarChart3,
  BellRing,
  LockKeyhole,
  Bolt,
  Bot,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  CircleDollarSign,
  CircleGauge,
  Clock3,
  Code2,
  CreditCard,
  Cpu,
  Database,
  Download,
  FileText,
  Gauge as GaugeIcon,
  History,
  Info,
  LayoutDashboard,
  Leaf,
  Loader2,
  LogOut,
  MapPin,
  Mail,
  Megaphone,
  Menu,
  MessageCircle,
  Moon,
  Paintbrush,
  Power,
  Search,
  Send,
  Server,
  ShieldCheck,
  Signal,
  Smartphone,
  Store,
  Sun,
  TrendingUp,
  UserPlus,
  Wifi,
  X,
  Zap,
} from "lucide-react";
import { t, intlLocale } from "@/i18n";
import { isValidEmail, isValidWhatsappNumber } from "@/lib/meterValidation";
import { useLocale } from "@/i18n/I18nContext";
import { LanguageSwitch } from "@/components/vse/LanguageSwitch";
import { Streamdown } from "streamdown";
import { AppHeader } from "@/components/vse/AppHeader";
import { AppShellNav } from "@/components/vse/AppSidebar";
import { DevicesPanel } from "@/components/vse/DevicesPanel";
import { EmptyState } from "@/components/vse/EmptyState";
import { EnergyPlanPanel } from "@/components/vse/EnergyPlanPanel";
import { RechargePanel } from "@/components/vse/RechargePanel";
import { SubscriberAuthDialog } from "@/components/vse/SubscriberAuthDialog";
import { PeriodTabs, type PeriodKey } from "@/components/vse/PeriodTabs";
import { KpiCard, SectionCard } from "@/components/vse/SectionCard";
import { StatusBadge } from "@/components/vse/StatusBadge";
import { Brand, ThemeToggle, useTheme } from "@/components/vse/Brand";
import { NAV_BY_ID, PANEL_TO_NAV, type NavId } from "@/components/vse/nav";
import { useTweened } from "@/lib/useTweened";
const format = (value: number, digits = 2) =>
  new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: digits }).format(
    value
  );
type Subscriber = {
  firstName: string;
  lastName: string;
  meterCode: string;
  accessToken?: string;
};
function PublicView({ login }: { login: () => void }) {
  const [index, setIndex] = useState(0);
  const [menu, setMenu] = useState(false);
  // Les actualités n'apparaissent que si l'équipe en a publié : pas de rubrique vide.
  const { data: news } = useLocalNews();
  const hasNews = news.length > 0;
  // Fond du bandeau : photos nettes (≥ 2048 px, version 1280 px pour les téléphones).
  // Sources et licences : client/public/img/CREDITS.md.
  const slides = [
    ["/img/hero-matebe-prise-eau.jpg", "MATEBE · RUTSHURU", "Une infrastructure pensée pour le Nord-Kivu."],
    ["/img/hero-goma-lac-kivu.jpg", "GOMA · PRÉPAYÉ", "Recharger simplement. Suivre précisément."],
    ["/img/hero-pylone-foret.jpg", "RÉSEAU · TERRAIN", "Une énergie qui traverse le territoire sans le défigurer."],
    ["/img/hero-virunga-paysage.jpg", "VIRUNGA · TERRITOIRE", "Voir l'énergie, agir avec confiance."],
    ["/img/hero-coucher-lac-kivu.jpg", "LAC KIVU · QUOTIDIEN", "Le lac Kivu, au cœur de la vie de Goma."],
  ];
  const current = slides[index];
  // Défilement automatique du fond, suspendu au survol pour laisser le temps de lire.
  const [paused, setPaused] = useState(false);
  const slideCount = slides.length;
  useEffect(() => {
    if (paused) return;
    const timer = window.setInterval(() => setIndex(value => (value + 1) % slideCount), 6000);
    return () => window.clearInterval(timer);
  }, [paused, slideCount]);
  const steps = [
    { icon: UserPlus, title: "Créez votre compte", text: "Le code à 20 chiffres de votre compteur, votre nom et deux numéros WhatsApp du foyer : c'est tout." },
    { icon: Smartphone, title: "Rechargez où vous voulez", text: "Airtel Money, Orange Money, M-Pesa, carte bancaire ou chez un revendeur agréé près de chez vous." },
    { icon: Activity, title: "Suivez en direct", text: "Solde, consommation heure par heure et alertes WhatsApp avant que le crédit ne s'épuise." },
  ];
  const features = [
    { icon: Activity, title: "Consommation en direct", text: "Puissance, tension et énergie mises à jour toutes les quelques secondes." },
    { icon: BellRing, title: "Alertes avant la coupure", text: "Prévenu à 15, 10, 5, 3 et 1 % de votre crédit, par WhatsApp et e-mail." },
    { icon: Power, title: "Courant à distance", text: "Coupez ou rétablissez l'alimentation depuis votre téléphone." },
    { icon: Bot, title: "Assistant intelligent", text: "Des réponses claires sur votre solde, votre consommation et vos économies." },
    { icon: FileText, title: "Reçus et rapports", text: "Chaque recharge a son reçu PDF ; l'historique se télécharge en un clic." },
    { icon: ShieldCheck, title: "Sécurité de bout en bout", text: "Tokens signés, échanges chiffrés et code secret personnel." },
  ];
  const payments = [
    { icon: Smartphone, label: "Airtel Money" },
    { icon: Smartphone, label: "Orange Money" },
    { icon: Smartphone, label: "M-Pesa" },
    { icon: CreditCard, label: "Visa · Mastercard" },
    { icon: Store, label: "Revendeurs agréés" },
  ];
  const impact = [
    { image: "/img/centrale-matebe.jpg", icon: Zap, title: "Énergie durable", text: "Des infrastructures et un suivi qui rendent l’accès à l’énergie plus lisible." },
    { image: "/img/gorille-trekking.jpg", icon: Leaf, title: "Conservation active", text: "Une vision qui reconnaît les paysages et le vivant du Virunga." },
    { image: "/img/hero-goma-lac-kivu-1280.jpg", icon: Cpu, title: "Comptage intelligent", text: "Crédit, consommation et état du compteur dans un espace sécurisé." },
  ];
  const gallery = [
    { image: "/img/hydro-matebe-aerien.jpg", badge: "Production", title: "Matebe, l'énergie qui coule de source" },
    { image: "/img/electrification-rurale.jpg", badge: "Électrification", title: "Au plus près des villages" },
    { image: "/img/pylones-champs.jpg", badge: "Réseau", title: "L'énergie qui circule" },
    { image: "/img/virunga-volcan.jpg", badge: "Territoire", title: "Le Virunga dans toute sa beauté" },
    { image: "/img/matebe-barrage.jpg", badge: "Production", title: "Le barrage de Matebe" },
  ];
  const navLinks = [
    ["#accueil", "Accueil"],
    ["#fonctionnement", "Fonctionnement"],
    ["#impact", "Impact Social"],
    ...(hasNews ? [["#actualites", "Actualités"]] : []),
  ];
  const eyebrow = "text-xs font-bold uppercase tracking-[.18em] text-brand-blue-ink";
  const heading = "mt-4 text-3xl font-black tracking-[-.04em] sm:text-4xl lg:text-5xl";
  return (
    <div className="min-h-screen overflow-x-clip bg-background text-foreground">
      <header className="sticky top-0 z-50 border-b border-border bg-background/90 backdrop-blur-md">
        <div className="mx-auto flex h-20 max-w-7xl items-center justify-between gap-3 px-4 sm:px-5 lg:px-8">
          <Brand />
          <nav className="hidden gap-7 text-sm font-semibold text-muted-foreground lg:flex">
            {navLinks.map(([href, label]) => (
              <a key={href} href={href} className="inline-flex min-h-6 items-center transition-colors hover:text-foreground">{t(label)}</a>
            ))}
            <a href="/revendeur" className="inline-flex min-h-6 items-center text-brand-blue-ink">{t("Espace revendeur")}</a>
          </nav>
          <div className="flex items-center gap-2">
            <LanguageSwitch />
            <ThemeToggle />
            <Button onClick={login} className="vse-auth-cta hidden h-10 shrink-0 rounded-xl px-5 font-semibold text-white lg:inline-flex">
              {t("Espace Abonné")}<ArrowRight className="ml-2 h-4 w-4" />
            </Button>
            <Button size="icon" variant="ghost" className="shrink-0 lg:hidden" aria-label={t("Ouvrir le menu")} onClick={() => setMenu(!menu)}>
              {menu ? <X /> : <Menu />}
            </Button>
          </div>
        </div>
        {menu && (
          <div className="border-t border-border bg-card px-5 py-5 lg:hidden">
            <div className="flex flex-col gap-4 text-sm font-semibold">
              {navLinks.map(([href, label]) => (
                <a key={href} onClick={() => setMenu(false)} href={href} className="inline-flex min-h-6 items-center">{t(label)}</a>
              ))}
              <a href="/revendeur" className="inline-flex min-h-6 items-center text-brand-blue-ink">{t("Espace revendeur")}</a>
              <Button onClick={() => { setMenu(false); login(); }} className="vse-auth-cta h-11 rounded-xl text-white">{t("Espace Abonné")}</Button>
            </div>
          </div>
        )}
      </header>

      <main id="accueil">
        {/* Accroche : photos réelles du réseau en fond, produit en avant-plan */}
        <section
          className="relative isolate overflow-hidden bg-[#060c1a] text-white"
          aria-roledescription="carrousel"
          onMouseEnter={() => setPaused(true)}
          onMouseLeave={() => setPaused(false)}
        >
          {slides.map((slide, position) => (
            <img
              key={slide[0]}
              src={slide[0]}
              srcSet={`${slide[0].replace(/\.jpg$/, "-1280.jpg")} 1280w, ${slide[0]} 2400w`}
              sizes="100vw"
              alt={position === index ? t(slide[2]) : ""}
              aria-hidden={position !== index}
              loading={position === 0 ? "eager" : "lazy"}
              decoding="async"
              className={`absolute inset-0 -z-20 h-full w-full object-cover transition-all duration-[1400ms] ease-out ${position === index ? "scale-100 opacity-100" : "scale-105 opacity-0"}`}
            />
          ))}
          {/* Voile foncé seulement sous le texte : la photo reste claire à droite. */}
          <div aria-hidden className="vse-hero-veil absolute inset-0 -z-10" />
          <div aria-hidden className="vse-auth-glow vse-auth-glow--blue -left-24 top-10 -z-10 h-96 w-96" />

          <div className="mx-auto grid max-w-7xl items-center gap-14 px-4 pb-16 pt-14 sm:px-5 lg:grid-cols-[1.15fr_.85fr] lg:px-8 lg:pb-24 lg:pt-24">
            <div className="vse-auth-in">
              <p className="inline-flex w-fit items-center gap-2 rounded-full border border-white/20 bg-white/10 px-3 py-1 text-[11px] font-bold uppercase tracking-[.18em] text-sky-100 backdrop-blur">
                <span className="vse-auth-pulse h-1.5 w-1.5 rounded-full bg-emerald-400" />
                {t("Énergie locale, impact durable")}
              </p>
              <h1 className="vse-auth-title mt-6 max-w-2xl text-5xl font-black leading-[.98] tracking-[-.05em] sm:text-6xl lg:text-7xl">
                {t("L’énergie qui éclaire le quotidien.")}
              </h1>
              <p className="mt-6 max-w-xl text-base leading-7 text-white/75 sm:text-lg sm:leading-8">
                {t("Virunga Smart Energy gère votre compteur prépayé intelligent : consommation en direct, recharge par mobile money, carte ou chez un revendeur agréé, alertes et conseils pour Goma et Rutshuru.")}
              </p>
              <div className="mt-9 flex flex-wrap gap-3">
                <Button onClick={login} className="h-12 rounded-xl bg-white px-6 text-base font-bold text-[#0b1630] shadow-lg shadow-sky-900/30 hover:bg-sky-50">
                  {t("Accéder à mon compteur")}<ArrowRight className="ml-2 h-4 w-4" />
                </Button>
                <a href="/revendeur" className="inline-flex h-12 items-center rounded-xl border border-white/25 bg-white/5 px-6 text-base font-semibold text-white backdrop-blur transition-colors hover:bg-white/15">
                  <Store className="mr-2 h-4 w-4" />{t("Devenir revendeur")}
                </a>
              </div>
              <ul className="mt-9 flex flex-wrap gap-x-6 gap-y-3 text-sm text-white/75">
                {[
                  [Smartphone, "Mobile money ou carte"],
                  [ShieldCheck, "Code secret personnel"],
                  [Zap, "Crédit livré en moins d'une minute"],
                ].map(([Icon, label]) => {
                  const I = Icon as typeof Zap;
                  return (
                    <li key={label as string} className="flex items-center gap-2">
                      <I className="h-4 w-4 text-sky-300" />{t(label as string)}
                    </li>
                  );
                })}
              </ul>
            </div>
            {/* Accueil public : aucun chiffre ni nom d'abonné, seulement les portes d'entrée. */}
            <div className="vse-auth-glass relative mx-auto hidden w-full max-w-[360px] rounded-3xl p-6 text-white sm:block">
              <p className="text-[11px] font-semibold uppercase tracking-[.16em] text-white/60">{t("Bienvenue")}</p>
              <p className="mt-2 text-xl font-bold leading-snug">{t("Choisissez votre espace")}</p>
              <ul className="mt-5 space-y-3 text-sm">
                {[
                  [GaugeIcon, "Abonné : votre compteur, après connexion avec votre nom et votre code secret"],
                  [Store, "Revendeur agréé : vente de crédit à vos clients"],
                  [BellRing, "Visiteur : découvrez le service et les actualités du réseau"],
                ].map(([Icon, label]) => {
                  const I = Icon as typeof Zap;
                  return (
                    <li key={label as string} className="flex items-start gap-3">
                      <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-white/10 text-sky-200"><I aria-hidden className="h-4 w-4" /></span>
                      <span className="leading-6 text-white/80">{t(label as string)}</span>
                    </li>
                  );
                })}
              </ul>
              <Button onClick={login} className="mt-6 h-11 w-full rounded-xl bg-white font-bold text-[#0b1630] hover:bg-sky-50">
                <LockKeyhole aria-hidden className="mr-2 h-4 w-4" />{t("Se connecter à mon compteur")}
              </Button>
            </div>
          </div>

          {/* Repères réels de l'acteur qui inspire le projet — chiffres sourcés, aucun inventé. */}
          <div className="border-t border-white/10 bg-black/25 backdrop-blur-md">
            <div className="mx-auto grid max-w-7xl gap-6 px-4 py-6 sm:px-5 lg:grid-cols-[1fr_auto] lg:items-center lg:px-8">
              <div>
                <dl className="grid grid-cols-3 gap-4 sm:max-w-xl">
                  {[["42 400", "foyers raccordés"], ["4", "centrales hydroélectriques"], ["13,1 MW", "à Matebe (Rutshuru)"]].map(([value, label]) => (
                    <div key={label}>
                      <dt className="sr-only">{t(label)}</dt>
                      <dd className="text-2xl font-black tabular-nums sm:text-3xl">{value}</dd>
                      <dd className="mt-0.5 text-xs text-white/60">{t(label)}</dd>
                    </div>
                  ))}
                </dl>
                <p className="mt-3 text-[11px] text-white/45">
                  {t("Chiffres de Virunga Energies, fin 2025 — source :")}{" "}
                  <a href="https://energies.virunga.org" target="_blank" rel="noreferrer" className="underline underline-offset-2 hover:text-white">energies.virunga.org</a>
                </p>
              </div>
              <div className="flex min-w-0 max-w-full items-center justify-end gap-4">
                <div className="min-w-0 flex-1 text-right">
                  <p key={`tag-${index}`} className="carousel-caption text-[10px] font-bold tracking-[.16em] text-sky-200">{t(current[1])}</p>
                  <p key={`cap-${index}`} className="carousel-caption max-w-xs truncate text-sm font-semibold text-white/85">{t(current[2])}</p>
                </div>
                <div className="flex shrink-0 items-center gap-1">
                  {slides.map((slide, position) => (
                    <button
                      key={slide[0]}
                      type="button"
                      aria-label={`${t("Afficher le visuel")} ${position + 1}`}
                      aria-current={position === index}
                      onClick={() => setIndex(position)}
                      className="px-1 py-3"
                    >
                      <span className={`block h-1.5 rounded-full transition-all duration-500 ${position === index ? "w-8 bg-white" : "w-3 bg-white/35 hover:bg-white/70"}`} />
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Moyens de paiement */}
        <section aria-label={t("Moyens de paiement")} className="border-b border-border bg-card">
          <div className="mx-auto flex max-w-7xl flex-col gap-4 px-4 py-6 sm:px-5 lg:flex-row lg:items-center lg:justify-between lg:px-8">
            <p className="text-sm font-semibold text-muted-foreground">{t("Rechargez comme vous payez déjà")}</p>
            <ul className="flex flex-wrap gap-2.5">
              {payments.map(({ icon: Icon, label }) => (
                <li key={label} className="inline-flex items-center gap-2 rounded-full border border-border bg-background px-4 py-2 text-sm font-semibold">
                  <Icon className="h-4 w-4 text-brand-blue-ink" />{t(label)}
                </li>
              ))}
            </ul>
          </div>
        </section>

        {/* Fonctionnement */}
        <section id="fonctionnement" className="mx-auto max-w-7xl scroll-mt-24 px-4 py-20 sm:px-5 lg:px-8 lg:py-28">
          <div className="max-w-2xl">
            <p className={eyebrow}>{t("Fonctionnement")}</p>
            <h2 className={heading}>{t("Trois étapes, et votre compteur tient dans votre poche.")}</h2>
          </div>
          <ol className="mt-14 grid gap-5 md:grid-cols-3">
            {steps.map(({ icon: Icon, title, text }, position) => (
              <li key={title} className="vse-card group relative overflow-hidden rounded-3xl border border-border bg-card p-7 shadow-sm transition-shadow hover:shadow-lg">
                <span aria-hidden className="absolute -right-3 -top-6 text-[7rem] font-black leading-none tracking-tighter text-foreground/[.05]">0{position + 1}</span>
                <span className="flex h-12 w-12 items-center justify-center rounded-2xl bg-gradient-to-br from-[#2f6fc0] to-[#163a6b] text-white shadow-lg shadow-sky-900/20">
                  <Icon className="h-5 w-5" />
                </span>
                <p className="mt-6 text-xs font-bold tracking-[.16em] text-muted-foreground">{t("ÉTAPE {n}", { n: position + 1 })}</p>
                <h3 className="mt-2 text-xl font-bold tracking-tight">{t(title)}</h3>
                <p className="mt-3 text-sm leading-6 text-muted-foreground">{t(text)}</p>
              </li>
            ))}
          </ol>
        </section>

        {/* L'espace abonné : fonctions ; les données ne se voient qu'après connexion */}
        <section className="border-y border-border bg-card">
          <div className="mx-auto max-w-7xl px-4 py-20 sm:px-5 lg:px-8 lg:py-28">
            <div className="flex flex-col justify-between gap-6 lg:flex-row lg:items-end">
              <div className="max-w-2xl">
                <p className={eyebrow}>{t("Espace abonné")}</p>
                <h2 className={heading}>{t("Tout votre compteur, sur un seul écran.")}</h2>
              </div>
              <p className="max-w-md text-sm leading-6 text-muted-foreground">{t("Solde, autonomie, état du courant et recharge en un geste, dans un espace réservé à chaque abonné.")}</p>
            </div>
            <div className="mt-12 flex flex-col items-start justify-between gap-6 rounded-3xl border border-border bg-background p-8 sm:flex-row sm:items-center">
              <div className="flex items-start gap-4">
                <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-brand-blue-wash text-brand-blue-ink ring-1 ring-brand-blue-ink/15"><LockKeyhole aria-hidden className="h-5 w-5" /></span>
                <div>
                  <p className="text-lg font-bold text-foreground">{t("Vos informations restent privées")}</p>
                  <p className="mt-1 max-w-xl text-sm leading-6 text-muted-foreground">{t("Le solde, la consommation et l'état de votre compteur ne s'affichent qu'après connexion avec votre nom, votre prénom et votre code secret.")}</p>
                </div>
              </div>
              <Button onClick={login} className="h-11 shrink-0 rounded-xl px-6 font-semibold">
                {t("Accéder à mon compteur")}<ArrowRight aria-hidden className="ml-2 h-4 w-4" />
              </Button>
            </div>
            <div className="mt-14 grid gap-x-10 gap-y-10 sm:grid-cols-2 lg:grid-cols-3">
              {features.map(({ icon: Icon, title, text }) => (
                <div key={title} className="flex gap-4">
                  <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-brand-blue-wash text-brand-blue-ink ring-1 ring-brand-blue-ink/15">
                    <Icon className="h-5 w-5" />
                  </span>
                  <div>
                    <h3 className="font-bold tracking-tight">{t(title)}</h3>
                    <p className="mt-1.5 text-sm leading-6 text-muted-foreground">{t(text)}</p>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Impact social */}
        <section id="impact" className="mx-auto max-w-7xl scroll-mt-24 px-4 py-20 sm:px-5 lg:px-8 lg:py-28">
          <div className="flex flex-col justify-between gap-5 md:flex-row md:items-end">
            <div className="max-w-2xl">
              <p className={eyebrow}>{t("Impact Social")}</p>
              <h2 className={heading}>{t("Une énergie conçue avec le territoire.")}</h2>
            </div>
            <p className="max-w-md text-sm leading-6 text-muted-foreground">{t("Qualité de service, proximité terrain, conservation et outils numériques simples à utiliser.")}</p>
          </div>
          <div className="mt-12 grid gap-5 md:grid-cols-3">
            {impact.map(({ image, icon: Icon, title, text }) => (
              <article key={title} className="group relative isolate flex min-h-[420px] flex-col justify-end overflow-hidden rounded-3xl bg-slate-900 p-7 text-white shadow-lg">
                <img src={image} alt="" className="absolute inset-0 -z-20 h-full w-full object-cover transition-transform duration-700 group-hover:scale-105" />
                <div aria-hidden className="absolute inset-0 -z-10 bg-gradient-to-t from-[#060c1a] via-[#060c1a]/55 to-transparent" />
                <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-white/15 ring-1 ring-white/25 backdrop-blur"><Icon className="h-5 w-5" /></span>
                <h3 className="mt-5 text-2xl font-bold tracking-tight">{t(title)}</h3>
                <p className="mt-2 text-sm leading-6 text-white/75">{t(text)}</p>
              </article>
            ))}
          </div>
        </section>

        {/* En images : mosaïque */}
        <section id="engagements" className="border-t border-border bg-card">
          <div className="mx-auto max-w-7xl px-4 py-20 sm:px-5 lg:px-8 lg:py-28">
            <p className={eyebrow}>{t("En images")}</p>
            <h2 className={heading}>{t("Le Virunga de l'énergie, comme si vous y étiez.")}</h2>
            <div className="mt-12 grid auto-rows-[190px] grid-cols-2 gap-4 lg:auto-rows-[250px] lg:grid-cols-4">
              {gallery.map(({ image, badge, title }, position) => (
                <figure key={image} className={`group relative overflow-hidden rounded-3xl bg-muted ${position === 0 ? "col-span-2 row-span-2" : ""}`}>
                  <img src={image} alt={t(title)} className="h-full w-full object-cover transition-transform duration-700 group-hover:scale-105" />
                  <figcaption className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/80 to-transparent p-5 pt-14 text-white">
                    <p className="text-[10px] font-bold uppercase tracking-[.16em] text-sky-200">{t(badge)}</p>
                    <p className={`mt-1 font-bold tracking-tight ${position === 0 ? "text-2xl" : "text-base"}`}>{t(title)}</p>
                  </figcaption>
                </figure>
              ))}
            </div>
          </div>
        </section>

        {/* Revendeurs */}
        <section className="mx-auto max-w-7xl px-4 py-20 sm:px-5 lg:px-8">
          <div className="relative isolate overflow-hidden rounded-[2rem] bg-[#0b1630] px-6 py-14 text-white shadow-2xl sm:px-12 lg:px-16">
            <img src="/img/pylones-champs.jpg" alt="" className="absolute inset-0 -z-20 h-full w-full object-cover opacity-35" />
            <div aria-hidden className="absolute inset-0 -z-10 bg-gradient-to-r from-[#0b1630] via-[#0b1630]/85 to-[#0b1630]/30" />
            <div className="max-w-2xl">
              <p className="text-xs font-bold uppercase tracking-[.18em] text-amber-300">{t("Réseau de revendeurs agréés")}</p>
              <h2 className="mt-4 text-3xl font-black tracking-[-.04em] sm:text-4xl">{t("Vous tenez une boutique ? Devenez revendeur agréé.")}</h2>
              <p className="mt-4 text-base leading-7 text-white/75">{t("Vendez du crédit d'électricité à vos clients : le token signé arrive sur leur WhatsApp en quelques secondes et vos ventes sont suivies en direct.")}</p>
              <a href="/revendeur" className="mt-8 inline-flex h-12 items-center rounded-xl bg-amber-400 px-6 font-bold text-[#0b1630] transition-colors hover:bg-amber-300">
                {t("Devenir revendeur")}<ArrowRight className="ml-2 h-4 w-4" />
              </a>
            </div>
          </div>
        </section>

        {hasNews && (
          <section id="actualites" className="mx-auto max-w-7xl scroll-mt-24 px-4 pb-20 sm:px-5 lg:px-8 lg:pb-28">
            <p className={eyebrow}>{t("Actualités")}</p>
            <h2 className={heading}>{t("Sur le terrain, au plus près des usages.")}</h2>
            <div className="mt-12 grid gap-5 sm:grid-cols-2 xl:grid-cols-3">
              {news.map(article => (
                <article key={article.id} className="vse-card flex min-h-full flex-col overflow-hidden rounded-3xl border border-border bg-card shadow-sm">
                  <div className="h-48 bg-muted">
                    {article.image_url ? (
                      <img src={article.image_url} alt="" className="h-full w-full object-cover" />
                    ) : (
                      <div className="flex h-full items-center justify-center bg-gradient-to-br from-[#2f6fc0] to-[#0b1630] p-6 text-center text-xs font-bold tracking-[.14em] text-white">
                        VIRUNGA SMART ENERGY<br />{article.territory}
                      </div>
                    )}
                  </div>
                  <div className="flex flex-1 flex-col p-6">
                    <p className="text-[10px] font-bold uppercase tracking-[.14em] text-brand-blue-ink">{article.category} · {article.territory}</p>
                    <h3 className="mt-3 text-xl font-bold">{article.title}</h3>
                    <p className="mt-3 flex-1 text-sm leading-6 text-muted-foreground">{article.summary}</p>
                    {article.source_url && (
                      <a className="mt-5 text-sm font-semibold text-brand-blue-ink underline underline-offset-4" href={article.source_url} target="_blank" rel="noreferrer">{t("Lire la source")}</a>
                    )}
                  </div>
                </article>
              ))}
            </div>
          </section>
        )}
      </main>

      <footer className="bg-[#060c1a] text-slate-400">
        <div className="mx-auto grid max-w-7xl gap-10 px-4 py-14 sm:px-5 md:grid-cols-2 lg:grid-cols-[1.4fr_1fr_1fr_1fr] lg:px-8">
          <div>
            <Brand dark />
            <p className="mt-4 max-w-xs text-sm leading-6">{t("Compteur prépayé intelligent : suivi en direct, recharge à distance et alertes, pour les foyers du Nord-Kivu.")}</p>
          </div>
          <div>
            <p className="text-xs font-bold uppercase tracking-[.16em] text-white">{t("Plateforme")}</p>
            <ul className="mt-4 space-y-2.5 text-sm">
              <li><a href="#fonctionnement" className="hover:text-white">{t("Fonctionnement")}</a></li>
              <li><a href="#impact" className="hover:text-white">{t("Impact Social")}</a></li>
              <li><a href="/revendeur" className="hover:text-white">{t("Espace revendeur")}</a></li>
            </ul>
          </div>
          <div>
            <p className="text-xs font-bold uppercase tracking-[.16em] text-white">{t("Paiements")}</p>
            <ul className="mt-4 space-y-2.5 text-sm">
              <li>Airtel Money · Orange Money</li>
              <li>M-Pesa</li>
              <li>Visa · Mastercard</li>
            </ul>
          </div>
          <div>
            <p className="text-xs font-bold uppercase tracking-[.16em] text-white">{t("Territoire")}</p>
            <p className="mt-4 flex items-start gap-2 text-sm leading-6"><MapPin className="mt-1 h-4 w-4 shrink-0 text-sky-300" />Goma · Rutshuru<br />Nord-Kivu, RDC</p>
          </div>
        </div>
        <div className="border-t border-white/10">
          <div className="mx-auto flex max-w-7xl flex-col gap-2 px-4 py-6 text-xs leading-5 sm:px-5 md:flex-row md:justify-between lg:px-8">
            <p>© 2026 Virunga Smart Energy · {t("Projet académique, sans affiliation officielle avec Virunga Energies.")}</p>
            <div className="max-w-md space-y-1 md:text-right">
              <p>{t("Les visuels locaux sont des illustrations éditoriales et ne constituent pas des preuves photographiques documentaires.")}</p>
              {/* Exigé par les licences CC BY / CC BY-SA (détail : /img/CREDITS.md). */}
              <p>
                {t("Crédits photo")} : Ericnkurunziza (
                <a className="underline hover:text-white" href="https://creativecommons.org/licenses/by-sa/4.0/" target="_blank" rel="noreferrer">CC BY-SA 4.0</a>
                ), Michael Walsh (
                <a className="underline hover:text-white" href="https://creativecommons.org/licenses/by/3.0/" target="_blank" rel="noreferrer">CC BY 3.0</a>
                ), Wikimedia Commons.
              </p>
            </div>
          </div>
        </div>
      </footer>
    </div>
  );
}

// Tranches de la journée = série ordonnée : un seul bleu, du plus foncé (nuit)
// au plus clair (soirée). Couleurs définies en clair et en sombre dans index.css.
const SEQ_COLORS = [
  "var(--viz-seq-1)",
  "var(--viz-seq-2)",
  "var(--viz-seq-3)",
  "var(--viz-seq-4)",
];
type DonutSegment = { label: string; value: number; color: string };
function Donut({
  segments,
  size = 176,
  thickness = 26,
  unit = "kWh",
  ariaLabel,
  active,
  onActive,
}: {
  segments: DonutSegment[];
  size?: number;
  thickness?: number;
  unit?: string;
  ariaLabel: string;
  active: number | null;
  onActive: (index: number | null) => void;
}) {
  const total = segments.reduce((sum, segment) => sum + segment.value, 0);
  // Parts animées d'une mesure à l'autre ; les textes gardent les valeurs exactes.
  const drawn = useTweened(segments.map(segment => segment.value));
  const drawnTotal = drawn.reduce((sum, value) => sum + value, 0);
  const radius = (size - thickness) / 2;
  const circumference = 2 * Math.PI * radius;
  const visible = segments.filter(segment => segment.value > 0).length;
  // Écart de 2 px entre deux parts (surface visible), sauf part unique.
  const gap = visible > 1 ? 2 : 0;
  const current = active !== null ? segments[active] : null;
  let accumulated = 0;
  return (
    <svg
      width={size}
      height={size}
      viewBox={`0 0 ${size} ${size}`}
      role="img"
      aria-label={`${ariaLabel} : ${segments
        .map(s => `${s.label} ${format(s.value)} ${unit}`)
        .join(", ")}`}
      className="shrink-0 overflow-visible"
      onMouseLeave={() => onActive(null)}
    >
      <circle
        cx={size / 2}
        cy={size / 2}
        r={radius}
        fill="none"
        className="stroke-muted"
        strokeWidth={thickness}
      />
      {drawnTotal > 0 &&
        segments.map((segment, index) => {
          const fraction = (drawn[index] ?? segment.value) / drawnTotal;
          const length = Math.max(0, fraction * circumference - gap);
          const offset = accumulated * circumference;
          accumulated += fraction;
          if ((drawn[index] ?? segment.value) <= 0) return null;
          const dimmed = active !== null && active !== index;
          return (
            <circle
              key={segment.label}
              cx={size / 2}
              cy={size / 2}
              r={radius}
              fill="none"
              stroke={segment.color}
              strokeWidth={active === index ? thickness + 6 : thickness}
              strokeDasharray={`${length} ${circumference}`}
              strokeDashoffset={-offset}
              transform={`rotate(-90 ${size / 2} ${size / 2})`}
              style={{
                opacity: dimmed ? 0.35 : 1,
                transition: "opacity .15s, stroke-width .15s",
                cursor: "pointer",
              }}
              onMouseEnter={() => onActive(index)}
              onClick={() => onActive(active === index ? null : index)}
            >
              <title>{`${segment.label} : ${format(segment.value)} ${unit} (${total > 0 ? Math.round((segment.value / total) * 100) : 0} %)`}</title>
            </circle>
          );
        })}
      <text
        x="50%"
        y="46%"
        dominantBaseline="central"
        textAnchor="middle"
        className="fill-foreground text-[17px] font-semibold tabular-nums"
      >
        {format(current ? current.value : total)} {unit}
      </text>
      <text
        x="50%"
        y="60%"
        dominantBaseline="central"
        textAnchor="middle"
        className="fill-muted-foreground text-[11px]"
      >
        {current
          ? `${current.label} · ${total > 0 ? Math.round((current.value / total) * 100) : 0} %`
          : t("Total")}
      </text>
    </svg>
  );
}
function DonutLegend({
  segments,
  total,
  unit = "kWh",
  active,
  onActive,
}: {
  segments: DonutSegment[];
  total: number;
  unit?: string;
  active: number | null;
  onActive: (index: number | null) => void;
}) {
  return (
    <ul className="w-full max-w-sm space-y-1">
      {segments.map((segment, index) => {
        const percent =
          total > 0 ? Math.round((segment.value / total) * 100) : 0;
        return (
          <li key={segment.label}>
            <button
              type="button"
              aria-pressed={active === index}
              onClick={() => onActive(active === index ? null : index)}
              onMouseEnter={() => onActive(index)}
              onMouseLeave={() => onActive(null)}
              onFocus={() => onActive(index)}
              onBlur={() => onActive(null)}
              className={`w-full rounded-lg px-2 py-1.5 text-left text-xs transition-colors ${active === index ? "bg-muted" : "hover:bg-muted/60"}`}
            >
              <span className="flex items-center justify-between gap-3">
                <span className="flex min-w-0 items-center gap-2 font-medium text-foreground">
                  <span
                    aria-hidden
                    className="h-2.5 w-2.5 shrink-0 rounded-sm"
                    style={{ background: segment.color }}
                  />
                  {segment.label}
                </span>
                <span className="shrink-0 tabular-nums text-muted-foreground">
                  {format(segment.value)} {unit}
                  <span className="ml-1.5 inline-block w-9 text-right font-semibold text-foreground">
                    {percent} %
                  </span>
                </span>
              </span>
              <span className="mt-1 block h-1 overflow-hidden rounded-full bg-muted">
                <span
                  className="block h-full rounded-full"
                  style={{ width: `${percent}%`, background: segment.color }}
                />
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
function DonutCard({
  eyebrow,
  title,
  segments,
  unit,
  demo,
  empty,
  footnote,
}: {
  eyebrow: string;
  title: string;
  segments: DonutSegment[];
  unit?: string;
  demo: boolean;
  empty: string;
  footnote?: string;
}) {
  const [active, setActive] = useState<number | null>(null);
  const total = segments.reduce((sum, entry) => sum + entry.value, 0);
  return (
    <div className="vse-card rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5">
      <div className="flex items-start justify-between gap-3">
        <div>
          <p className="text-[10px] font-semibold uppercase tracking-[.16em] text-muted-foreground">
            {eyebrow}
          </p>
          <h2 className="mt-1 text-lg font-semibold">{title}</h2>
        </div>
        {demo && (
          <StatusBadge tone="warning" className="shrink-0">{t("Données démo")}</StatusBadge>
        )}
      </div>
      {total > 0 ? (
        <div className="mt-5 flex flex-col items-center gap-5 2xl:flex-row 2xl:justify-around">
          <Donut
            segments={segments}
            unit={unit}
            ariaLabel={title}
            active={active}
            onActive={setActive}
          />
          <DonutLegend
            segments={segments}
            total={total}
            unit={unit}
            active={active}
            onActive={setActive}
          />
        </div>
      ) : (
        <p className="mt-8 text-sm leading-6 text-muted-foreground">{empty}</p>
      )}
      {footnote && total > 0 && (
        <p className="mt-4 text-[11px] leading-4 text-muted-foreground">{footnote}</p>
      )}
    </div>
  );
}
function ConsumptionBreakdown({ data }: { data: DjangoSnapshot }) {
  const daily = (data.consumption_daily ?? []).map((entry, index) => ({
    label: entry.label,
    value: Number(entry.kwh) || 0,
    color: SEQ_COLORS[Math.min(index, SEQ_COLORS.length - 1)],
  }));
  // Origine des recharges : kWh crédités par paiement en ligne ou par un revendeur.
  const bySource = (source: string) =>
    (data.recharges ?? [])
      .filter(r => r.source === source)
      .reduce((sum, r) => sum + (Number(r.energy_kwh) || 0), 0);
  const origins = [
    { label: t("Paiement en ligne"), value: bySource("APP_PAIEMENT"), color: "var(--viz-1)" },
    { label: t("Revendeur agréé"), value: bySource("SAISIE_MANUELLE"), color: "var(--viz-2)" },
  ];
  const demo = data.mode === "DEMO";
  return (
    <section className="grid gap-4 lg:grid-cols-2">
      <DonutCard
        eyebrow={t("Répartition / 24 h")}
        title={t("Consommation journalière")}
        segments={daily}
        demo={demo}
        empty={t("En attente de données de consommation sur 24 h…")}
        footnote={t("Nuit 0 h–6 h · Matin 6 h–12 h · Après-midi 12 h–18 h · Soirée 18 h–24 h. Survolez une part pour le détail.")}
      />
      <DonutCard
        eyebrow={t("10 dernières recharges")}
        title={t("Origine de vos recharges")}
        segments={origins}
        demo={demo}
        empty={t("Aucune recharge enregistrée pour l'instant.")}
        footnote={t("kWh crédités au compteur, selon le canal d'achat.")}
      />
    </section>
  );
}
type ConsumptionPoint = {
  label: string;
  kwh: number;
  recharge?: string;
  date?: string;
  /** Heure sans aucun relevé (avant le premier ou après le dernier) : pas de courbe. */
  no_data?: boolean;
  /** Relevés manquants : énergie mesurée entre deux relevés, répartie sur la période. */
  estimated?: boolean;
};
function niceCeil(value: number): number {
  if (value <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(value)));
  const d = value / p;
  const n = d <= 1 ? 1 : d <= 2 ? 2 : d <= 5 ? 5 : 10;
  return n * p;
}
/**
 * Bandeau « Mon compteur » : solde, autonomie, état du courant et de la liaison, et les
 * deux gestes les plus fréquents (recharger, couper / rétablir). C'est l'information
 * n° 1 d'un compteur prépayé : elle ouvre le tableau de bord.
 */
function MeterStatusHero({
  label = "Mon compteur",
  className = "",
  balanceKwh,
  balanceCdf,
  balanceUsd,
  creditPercent,
  daysLeft,
  avgDaily,
  relayOn,
  online,
  lastSeen,
  signal,
  low,
  onRecharge,
  onRelay,
  relayReason = null,
  relayPending = false,
  relayDesiredOn,
}: {
  label?: string;
  className?: string;
  balanceKwh: number;
  balanceCdf: number;
  balanceUsd: number;
  creditPercent: number;
  daysLeft: number | null;
  avgDaily: number;
  relayOn: boolean;
  online: boolean;
  lastSeen: string;
  signal: number;
  low: boolean;
  onRecharge: () => void;
  onRelay: () => void;
  /** Raison d'une coupure voulue (serveur) ; null = courant voulu. */
  relayReason?: "SOLDE_EPUISE" | "ISOLEMENT_ABONNE" | null;
  /** Demande en cours d'envoi au serveur : pas de double clic. */
  relayPending?: boolean;
  /** État voulu (une commande acceptée mais pas encore exécutée compte déjà). */
  relayDesiredOn?: boolean;
}) {
  // Sens de la prochaine demande : tiré de l'état VOULU. Une coupure qui attend le compteur
  // (hors ligne) peut donc être annulée par « Rétablir » : le serveur la remplace.
  const wantOn = relayDesiredOn ?? relayOn;
  // Rétablir est impossible tant que le crédit est épuisé : seul « Recharger » a un sens.
  const restoreBlocked = relayReason === "SOLDE_EPUISE" || (!wantOn && balanceKwh <= 0);
  const percent = Math.max(0, Math.min(100, creditPercent));
  const barTone = percent <= 15 || low ? "bg-amber-400" : "bg-sky-300";
  // Autonomie : au rythme instantané si du courant passe, sinon à la moyenne de la semaine.
  const autonomy =
    daysLeft !== null && Number.isFinite(daysLeft)
      ? daysLeft
      : avgDaily > 0
        ? balanceKwh / avgDaily
        : null;
  const autonomyText =
    autonomy === null
      ? t("Autonomie indisponible (pas encore de consommation mesurée)")
      : autonomy < 1
        ? t("≈ {h} h d'autonomie", { h: format(autonomy * 24, 0) })
        : t("≈ {d} jours d'autonomie", { d: format(autonomy, autonomy < 10 ? 1 : 0) });
  return (
    <section
      aria-label={t(label)}
      className={`relative isolate overflow-hidden rounded-2xl bg-[#0b1630] text-white shadow-lg ${className}`}
    >
      <div aria-hidden className="absolute inset-0 -z-10 bg-[radial-gradient(90%_120%_at_0%_0%,rgba(47,111,192,.55),transparent_60%),radial-gradient(60%_90%_at_100%_100%,rgba(217,154,43,.18),transparent_70%)]" />
      <div className="grid gap-6 p-5 sm:p-6 lg:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)_auto] lg:items-center lg:gap-8">
        {/* Solde */}
        <div className="min-w-0">
          <p className="text-[11px] font-semibold uppercase tracking-[.18em] text-sky-200/80">{t("Solde disponible")}</p>
          <p className="mt-1 flex items-baseline gap-2">
            <span className="text-4xl font-black tracking-[-.03em] tabular-nums sm:text-5xl">{format(balanceKwh)}</span>
            <span className="text-lg font-semibold text-white/70">kWh</span>
          </p>
          <p className="mt-1 text-sm text-white/65 tabular-nums">
            ≈ {Math.round(balanceCdf).toLocaleString(intlLocale())} FC · {format(balanceUsd)} US$
          </p>
          <div className="mt-4 max-w-md">
            <div className="flex items-center justify-between text-[11px] text-white/70">
              <span>{t("Niveau de crédit")}</span>
              <span className="font-semibold tabular-nums text-white">{percent} %</span>
            </div>
            <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-white/10" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent} aria-label={t("Niveau de crédit")}>
              <div className={`h-full rounded-full ${barTone} transition-[width] duration-700`} style={{ width: `${percent}%` }} />
            </div>
            <p className="mt-2 text-xs text-white/70">{autonomyText}</p>
          </div>
        </div>

        {/* État */}
        <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-1 lg:gap-2.5">
          <div className="rounded-xl bg-white/[.06] px-3.5 py-2.5 ring-1 ring-white/10">
            <dt className="text-[10px] font-semibold uppercase tracking-[.16em] text-white/55">{t("Courant")}</dt>
            <dd className="mt-0.5 flex items-center gap-2 text-sm font-semibold">
              <span className={`h-2 w-2 rounded-full ${relayOn ? "bg-emerald-400" : "bg-red-400"}`} />
              {relayOn ? t("Fourni") : t("Coupé")}
            </dd>
          </div>
          <div className="rounded-xl bg-white/[.06] px-3.5 py-2.5 ring-1 ring-white/10">
            <dt className="text-[10px] font-semibold uppercase tracking-[.16em] text-white/55">{t("Compteur")}</dt>
            <dd className="mt-0.5 flex items-center gap-2 text-sm font-semibold">
              <span className={`h-2 w-2 rounded-full ${online ? "bg-emerald-400" : "bg-slate-400"}`} />
              {online ? t("En ligne") : t("Hors ligne")}
              <span className="truncate text-xs font-normal text-white/55">· {lastSeen}</span>
            </dd>
          </div>
          <div className="rounded-xl bg-white/[.06] px-3.5 py-2.5 ring-1 ring-white/10">
            <dt className="text-[10px] font-semibold uppercase tracking-[.16em] text-white/55">{t("Signal GSM")}</dt>
            <dd className="mt-0.5 flex items-center gap-2 text-sm font-semibold tabular-nums">
              <Signal className="h-4 w-4 text-sky-300" />
              {signal} %
            </dd>
          </div>
        </dl>

        {/* Gestes */}
        <div className="flex flex-col gap-2 sm:flex-row lg:flex-col">
          <Button type="button" onClick={onRecharge}
            className="h-11 rounded-xl bg-white px-5 font-bold text-[#0b1630] hover:bg-sky-50">
            <Zap className="mr-2 h-4 w-4" />
            {t("Recharger")}
          </Button>
          <Button type="button" variant="outline" onClick={onRelay}
            disabled={relayPending || restoreBlocked}
            className="h-11 rounded-xl border-white/25 bg-white/5 px-5 font-semibold text-white hover:bg-white/15 hover:text-white disabled:opacity-60">
            <Power className="mr-2 h-4 w-4" />
            {relayPending
              ? t("Commande en cours…")
              : wantOn
                ? t("Couper le courant")
                : t("Rétablir le courant")}
          </Button>
        </div>
      </div>
      {!relayOn && (
        <p role="status" className="border-t border-white/10 bg-red-500/10 px-5 py-2.5 text-xs text-red-100 sm:px-6">
          {restoreBlocked
            ? t("Courant coupé : le crédit est épuisé. Rechargez pour le rétablir automatiquement.")
            : relayReason === "ISOLEMENT_ABONNE"
              ? t("Courant coupé à votre demande : la consommation est nulle et votre solde est préservé.")
              : t("Rétablissement en cours : le compteur rétablira le courant à sa prochaine communication.")}
        </p>
      )}
      {relayOn && relayReason && (
        <p role="status" className="border-t border-white/10 bg-amber-500/10 px-5 py-2.5 text-xs text-amber-100 sm:px-6">
          {t("Coupure en cours : le compteur coupera le courant à sa prochaine communication.")}
        </p>
      )}
    </section>
  );
}

function Sparkline({
  values: target,
  stroke,
  fill,
}: {
  values: number[];
  stroke: string;
  fill: string;
}) {
  const values = useTweened(target);
  const w = 96,
    h = 30,
    pad = 2;
  const max = Math.max(...values, 0.001);
  const points = values.map((value, index) => {
    const x = pad + (index / Math.max(values.length - 1, 1)) * (w - pad * 2);
    const y = h - pad - (value / max) * (h - pad * 2);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });
  const area = `M ${pad} ${h - pad} L ${points.join(" L ")} L ${w - pad} ${h - pad} Z`;
  return (
    <svg
      viewBox={`0 0 ${w} ${h}`}
      className="h-8 w-full opacity-90"
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <path d={area} fill={fill} />
      <polyline
        points={points.join(" ")}
        fill="none"
        stroke={stroke}
        strokeWidth="1.7"
        strokeLinejoin="round"
        strokeLinecap="round"
      />
    </svg>
  );
}
// Courbe lissée à tangentes horizontales : pas de dépassement entre deux points.
function smoothPath(points: [number, number][]): string {
  if (points.length === 0) return "";
  let d = `M ${points[0][0].toFixed(1)} ${points[0][1].toFixed(1)}`;
  for (let i = 1; i < points.length; i++) {
    const [px, py] = points[i - 1];
    const [cx, cy] = points[i];
    const mx = ((px + cx) / 2).toFixed(1);
    d += ` C ${mx} ${py.toFixed(1)}, ${mx} ${cy.toFixed(1)}, ${cx.toFixed(1)} ${cy.toFixed(1)}`;
  }
  return d;
}
// Infobulle SVG partagée par les graphiques (fond sombre, deux lignes).
function ChartTooltip({
  x,
  y,
  title,
  value,
  bounds,
}: {
  x: number;
  y: number;
  title: string;
  value: string;
  bounds: [number, number];
}) {
  const width = Math.max(title.length * 5.6, value.length * 6.6) + 20;
  const left = Math.min(Math.max(x - width / 2, bounds[0]), bounds[1] - width);
  const top = Math.max(y - 46, 2);
  return (
    <g pointerEvents="none">
      <rect
        x={left}
        y={top}
        width={width}
        height="36"
        rx="8"
        fill="#0f172a"
        opacity="0.94"
      />
      <text
        x={left + 10}
        y={top + 14}
        className="fill-slate-300 text-[9px] font-mono"
      >
        {title}
      </text>
      <text
        x={left + 10}
        y={top + 28}
        className="fill-white text-[11px] font-mono font-semibold"
      >
        {value}
      </text>
    </g>
  );
}
function LiveChart({ series }: { series: ConsumptionPoint[] }) {
  // Le graphique est monté deux fois dans la page : les identifiants SVG
  // doivent être uniques, sinon les deux courbes partagent le même dégradé.
  const uid = useId().replace(/:/g, "");
  const [hover, setHover] = useState<number | null>(null);
  const w = 720,
    h = 250,
    padL = 42,
    padR = 16,
    padT = 28,
    padB = 30;
  const iw = w - padL - padR,
    ih = h - padT - padB;
  // Courbe animée d'une mesure à l'autre (l'heure en cours grandit en direct).
  const shownKwh = useTweened(series.map(point => Number(point.kwh) || 0));
  const kwhAt = (index: number) => shownKwh[index] ?? series[index].kwh;
  if (series.length === 0 || series.every(point => point.no_data))
    return (
      <p className="flex h-[200px] items-center justify-center rounded-xl bg-muted text-xs text-muted-foreground">{t("Aucune télémétrie reçue sur les dernières 24 h.")}</p>
    );
  const values = series.map(point => point.kwh);
  // Échelle « ronde » ; sans consommation, 0 à 1 kWh (et non six graduations « 0 »).
  const max = niceCeil(Math.max(...values, 0));
  const n = Math.max(series.length, 2);
  const x = (index: number) => padL + (index / (n - 1)) * iw;
  const y = (value: number) => padT + ih - (value / max) * ih;
  const baseline = (padT + ih).toFixed(1);
  // La courbe s'interrompt sur les heures sans relevé : un trou n'est pas un zéro.
  const runs: number[][] = [];
  series.forEach((point, index) => {
    if (point.no_data) return;
    const run = runs[runs.length - 1];
    if (run && run[run.length - 1] === index - 1) run.push(index);
    else runs.push([index]);
  });
  const paths = runs.map(run => {
    const line = smoothPath(run.map(index => [x(index), y(kwhAt(index))]));
    const area = `${line} L ${x(run[run.length - 1]).toFixed(1)} ${baseline} L ${x(run[0]).toFixed(1)} ${baseline} Z`;
    return { line, area, single: run.length === 1 ? run[0] : null };
  });
  // Décimales des graduations selon le pas (0,2 → 1 décimale ; 0,002 → 3).
  const step = max / 5;
  const tickDecimals = step >= 1 ? 0 : Math.min(3, Math.ceil(-Math.log10(step)));
  const gridLines = [0, 0.2, 0.4, 0.6, 0.8, 1].map(fraction => ({
    py: y(max * fraction),
    label: format(max * fraction, tickDecimals),
  }));
  const xStep = Math.max(1, Math.ceil(series.length / 7));
  const slotWidth = iw / (n - 1);
  const locate = (clientX: number, target: SVGSVGElement) => {
    const rect = target.getBoundingClientRect();
    if (!rect.width) return;
    const px = ((clientX - rect.left) / rect.width) * w;
    const index = Math.round(((px - padL) / iw) * (n - 1));
    setHover(Math.min(series.length - 1, Math.max(0, index)));
  };
  const active = hover !== null ? series[hover] : null;
  return (
    <svg
      viewBox={`0 0 ${w} ${h}`}
      className="w-full touch-pan-y"
      role="img"
      aria-label={t("Consommation en temps réel")}
      onMouseMove={event => locate(event.clientX, event.currentTarget)}
      onMouseLeave={() => setHover(null)}
      onTouchStart={event =>
        locate(event.touches[0].clientX, event.currentTarget)
      }
      onTouchMove={event =>
        locate(event.touches[0].clientX, event.currentTarget)
      }
    >
      <defs>
        <linearGradient id={`liveFill-${uid}`} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor="var(--brand-blue-ink)" stopOpacity="0.38" />
          <stop offset="60%" stopColor="var(--brand-blue-ink)" stopOpacity="0.1" />
          <stop offset="100%" stopColor="var(--brand-blue-ink)" stopOpacity="0" />
        </linearGradient>
        <linearGradient id={`liveStroke-${uid}`} x1="0" x2="1" y1="0" y2="0">
          <stop offset="0%" stopColor="var(--brand-blue-ink)" />
          <stop offset="55%" stopColor="var(--brand-blue-ink)" />
          <stop offset="100%" stopColor="var(--brand-blue-ink)" />
        </linearGradient>
      </defs>
      {gridLines.map(({ py, label }) => (
        <g key={`${label}-${py}`}>
          <line
            x1={padL}
            x2={w - padR}
            y1={py}
            y2={py}
            className="stroke-border"
            strokeWidth="1"
            strokeDasharray="3 5"
          />
          <text
            x={padL - 6}
            y={py + 3}
            textAnchor="end"
            className="fill-muted-foreground text-[10px] tabular-nums"
          >
            {label}
          </text>
        </g>
      ))}
      <text x={padL - 6} y={padT - 14} textAnchor="end" className="fill-muted-foreground text-[10px]">
        kWh
      </text>
      {series.map(
        (point, index) =>
          index % xStep === 0 && (
            <text
              key={`${point.label}-${index}`}
              x={x(index)}
              y={padT + ih + 16}
              textAnchor="middle"
              className="fill-muted-foreground text-[10px] tabular-nums"
            >
              {point.label}
            </text>
          )
      )}
      {/* Heures estimées (relevés manquants, énergie répartie) : bande discrète. */}
      {series.map(
        (point, index) =>
          point.estimated && (
            <rect
              key={`estimated-${index}`}
              x={Math.max(padL, x(index) - slotWidth / 2)}
              y={padT}
              width={slotWidth}
              height={ih}
              fill="var(--muted-foreground)"
              opacity="0.08"
            />
          )
      )}
      {paths.map((path, index) => (
        <g key={`run-${index}`}>
          <path d={path.area} fill={`url(#liveFill-${uid})`} />
          <path
            d={path.line}
            pathLength="1"
            className="chart-draw"
            fill="none"
            stroke={`url(#liveStroke-${uid})`}
            strokeWidth="2"
            strokeLinejoin="round"
            strokeLinecap="round"
          />
          {path.single !== null && (
            <circle cx={x(path.single)} cy={y(kwhAt(path.single))} r="3" fill="var(--brand-blue-ink)" />
          )}
        </g>
      ))}
      {series.map(
        (point, index) =>
          point.recharge && (
            <g key={`recharge-${index}`}>
              <circle
                cx={x(index)}
                cy={y(kwhAt(index))}
                r="8"
                fill="var(--viz-2)"
                opacity="0.22"
              />
              <circle
                cx={x(index)}
                cy={y(kwhAt(index))}
                r="4.5"
                fill="var(--viz-2)"
                stroke="var(--card)"
                strokeWidth="2"
              />
            </g>
          )
      )}
      {active && hover !== null && (
        <>
          <line
            x1={x(hover)}
            x2={x(hover)}
            y1={padT}
            y2={padT + ih}
            stroke="var(--brand-blue-ink)"
            strokeWidth="1"
            strokeDasharray="4 4"
            opacity="0.7"
          />
          <circle
            cx={x(hover)}
            cy={y(kwhAt(hover ?? 0))}
            r="5"
            fill="var(--card)"
            stroke="var(--brand-blue-ink)"
            strokeWidth="2"
          />
          <ChartTooltip
            x={x(hover)}
            y={y(kwhAt(hover ?? 0))}
            title={
              active.recharge
                ? `${active.label} · ${t("recharge")} ${active.recharge === "SAISIE_MANUELLE" ? t("revendeur") : t("en ligne")}`
                : active.label
            }
            value={
              active.no_data
                ? t("Aucune mesure")
                : active.estimated
                  ? `${format(active.kwh, 3)} kWh · ${t("estimé")}`
                  : `${format(active.kwh, 3)} kWh`
            }
            bounds={[padL, w - padR]}
          />
        </>
      )}
    </svg>
  );
}
// Barre arrondie seulement côté valeur (4 px), posée à plat sur l'axe.
function barPath(x: number, y: number, width: number, height: number) {
  const r = Math.min(4, width / 2, height);
  return `M${x},${y + height}V${y + r}Q${x},${y} ${x + r},${y}H${x + width - r}Q${x + width},${y} ${x + width},${y + r}V${y + height}Z`;
}
function WeeklyBars({ series }: { series: ConsumptionPoint[] }) {
  const [hover, setHover] = useState<number | null>(null);
  const w = 460,
    h = 200,
    padL = 34,
    padR = 8,
    padT = 24,
    padB = 26;
  const iw = w - padL - padR,
    ih = h - padT - padB;
  const values = series.map(point => Number(point.kwh) || 0);
  // Barres animées d'une mesure à l'autre (le jour en cours monte en direct).
  const drawn = useTweened(values);
  if (series.length === 0)
    return (
      <p className="flex h-[150px] items-center justify-center rounded-xl bg-muted text-xs text-muted-foreground">{t("Aucun relevé sur les 7 derniers jours.")}</p>
    );
  const max = niceCeil(Math.max(...values, 0.001));
  const average = values.reduce((sum, v) => sum + v, 0) / values.length;
  const slot = iw / series.length;
  // 2 px minimum de surface entre deux barres voisines.
  const barWidth = Math.max(3, Math.min(34, slot * 0.62, slot - 2));
  // Étiquettes de l'axe : au plus ~8 pour éviter les chevauchements.
  const labelEvery = Math.max(1, Math.ceil(series.length / 8));
  const yOf = (v: number) => padT + ih - (v / max) * ih;
  const active = hover !== null ? series[hover] : null;
  return (
    <svg
      viewBox={`0 0 ${w} ${h}`}
      className="mx-auto max-h-[300px] w-full"
      role="img"
      aria-label={`${t("Consommation par jour")} : ${series
        .map(p => `${p.label} ${format(p.kwh, 2)} kWh`)
        .join(", ")}`}
      onMouseLeave={() => setHover(null)}
    >
      {[0, 0.5, 1].map(fraction => {
        const py = yOf(max * fraction);
        return (
          <g key={fraction}>
            <line
              x1={padL}
              x2={w - padR}
              y1={py}
              y2={py}
              className="stroke-border"
              strokeWidth="1"
              strokeDasharray={fraction === 0 ? undefined : "3 5"}
            />
            <text
              x={padL - 6}
              y={py}
              dominantBaseline="central"
              textAnchor="end"
              className="fill-muted-foreground text-[9px] tabular-nums"
            >
              {format(max * fraction, max < 2 ? 1 : 0)}
            </text>
          </g>
        );
      })}
      <text x={padL - 6} y={padT - 12} textAnchor="end" className="fill-muted-foreground text-[9px]">
        kWh
      </text>
      {series.map((point, index) => {
        const value = drawn[index] ?? values[index];
        const cx = padL + index * slot + slot / 2;
        const barH = (value / max) * ih;
        const today = index === series.length - 1;
        const dimmed = hover !== null && hover !== index;
        return (
          <g
            key={`${point.label}-${index}`}
            onMouseEnter={() => setHover(index)}
            onTouchStart={() => setHover(index)}
          >
            {/* Zone de survol plus large que la barre */}
            <rect x={cx - slot / 2} y={padT} width={slot} height={ih} fill="transparent" />
            {barH > 0.5 && (
              <path
                className="chart-bar"
                style={{ animationDelay: `${index * 40}ms`, transition: "opacity .15s" }}
                d={barPath(cx - barWidth / 2, padT + ih - barH, barWidth, barH)}
                fill="var(--viz-1)"
                opacity={dimmed ? 0.3 : today ? 1 : 0.55}
              />
            )}
            {(index % labelEvery === 0 || today) && (
              <text
                x={cx}
                y={padT + ih + 16}
                textAnchor="middle"
                className={`tabular-nums text-[9px] ${today ? "fill-foreground font-bold" : "fill-muted-foreground"}`}
              >
                {/^[A-Za-zÀ-ÿ]/.test(point.label) ? point.label.slice(0, 3) : point.label.slice(0, 5)}
              </text>
            )}
          </g>
        );
      })}
      {average > 0 && (
        <g pointerEvents="none">
          <line
            x1={padL}
            x2={w - padR}
            y1={yOf(average)}
            y2={yOf(average)}
            stroke="var(--viz-2)"
            strokeWidth="1.5"
            strokeDasharray="5 4"
          />
          <text
            x={w - padR}
            y={yOf(average) - 4}
            textAnchor="end"
            className="fill-foreground text-[9px] font-semibold"
          >
            {t("moyenne")} {format(average, 2)} kWh
          </text>
        </g>
      )}
      {active && hover !== null && (
        <ChartTooltip
          x={padL + hover * slot + slot / 2}
          y={yOf(drawn[hover] ?? values[hover])}
          title={
            active.date
              ? `${active.label} ${new Date(`${active.date}T12:00:00`).toLocaleDateString(intlLocale(), { day: "2-digit", month: "2-digit" })}`
              : active.label
          }
          value={`${format(active.kwh, 2)} kWh`}
          bounds={[padL, w - padR]}
        />
      )}
    </svg>
  );
}
function Gauge({
  ratio,
  center,
  sub,
}: {
  ratio: number;
  center: string;
  sub: string;
}) {
  const size = 190,
    cx = size / 2,
    cy = size * 0.55,
    r = 74;
  const clamp = Math.min(1, Math.max(0.02, ratio));
  const length = Math.PI * r;
  const path = `M ${cx - r} ${cy} A ${r} ${r} 0 0 1 ${cx + r} ${cy}`;
  // Couleur d'état : bleu institutionnel, ocre sous 15 %, rouge brique sous 5 %.
  const stroke =
    ratio <= 0.05 ? "#b4473a" : ratio <= 0.15 ? "var(--viz-2)" : "var(--viz-1)";
  return (
    <svg
      viewBox={`0 0 ${size} ${size * 0.7}`}
      className="mx-auto w-[190px]"
      role="img"
      aria-label={t("Prévision et solde")}
    >
      <path
        d={path}
        fill="none"
        className="stroke-muted"
        strokeWidth="12"
        strokeLinecap="round"
      />
      <path
        d={path}
        fill="none"
        stroke={stroke}
        strokeWidth="12"
        strokeLinecap="round"
        strokeDasharray={`${clamp * length} ${length}`}
        style={{ transition: "stroke-dasharray 800ms ease" }}
      />
      <text
        x={cx}
        y={cy - 6}
        textAnchor="middle"
        className="fill-foreground text-2xl font-semibold tabular-nums"
      >
        {center}
      </text>
      <text
        x={cx}
        y={cy + 18}
        textAnchor="middle"
        className="fill-muted-foreground text-[11px]"
      >
        {sub}
      </text>
    </svg>
  );
}
// Niveau du crédit prépayé par rapport au dernier plein, avec les seuils d'alerte dégressifs.
function CreditLevel({
  credit,
  balance,
}: {
  credit: DjangoSnapshot["credit"];
  balance?: DjangoSnapshot["balance"];
}) {
  if (!credit || credit.percent === null) return null;
  const percent = Math.max(0, Math.min(100, credit.percent));
  const critical = percent <= 5;
  const warning = !critical && percent <= 15;
  // Couleur d'état portée par la barre et la pastille ; le texte reste neutre.
  const color = critical ? "#b4473a" : warning ? "var(--viz-2)" : "var(--viz-1)";
  const stateLabel = critical ? t("Critique") : warning ? t("Faible") : t("Normal");
  return (
    <div
      className="rounded-xl border border-border bg-muted/40 p-3 text-foreground"
      role="status"
      aria-label={t("Niveau de crédit")}
    >
      <div className="flex items-center justify-between gap-2">
        <p className="flex items-center gap-2 text-xs font-semibold">
          <span className="h-2 w-2 rounded-full" style={{ background: color }} />
          {t("Niveau de crédit")}
          <span className="font-normal text-muted-foreground">· {stateLabel}</span>
        </p>
        <p className="text-lg font-semibold tabular-nums">{format(percent, 1)} %</p>
      </div>
      {balance && (
        <div className="mt-1.5 flex flex-wrap items-baseline gap-x-2 gap-y-0.5">
          <span className="text-lg font-semibold tabular-nums">
            {format(balance.kwh, 2)}
          </span>
          <span className="text-xs font-semibold text-muted-foreground">kWh</span>
          <span className="text-[11px] tabular-nums text-muted-foreground">
            ≈ {format(balance.cdf, 0)} FC · {format(balance.usd, 2)} US$
          </span>
        </div>
      )}
      <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-border">
        <div
          className="h-full rounded-full transition-all duration-700"
          style={{ width: `${Math.max(percent, 1.5)}%`, background: color }}
        />
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        {credit.thresholds.map(threshold => {
          const reached = percent <= threshold;
          return (
            <span
              key={threshold}
              className={`rounded-md border px-1.5 py-0.5 text-[10px] font-medium tabular-nums ${reached ? "border-foreground/30 text-foreground" : "border-border text-muted-foreground"}`}
            >
              {threshold} %
            </span>
          );
        })}
      </div>
      <p className="mt-2 text-[11px] leading-4 opacity-90">
        {credit.threshold !== null
          ? t("Seuil {threshold} % franchi : alerte émise. Dernier plein : {kwh} kWh.", { threshold: credit.threshold, kwh: format(credit.reference_kwh, 2) })
          : t("Alertes prévues à {list} % du dernier plein ({kwh} kWh).", { list: credit.thresholds.join(", "), kwh: format(credit.reference_kwh, 2) })}
      </p>
    </div>
  );
}
const CHANNEL_LABELS: Record<NotificationChannel, string> = {
  email: "E-mail",
  sms: "SMS",
  whatsapp: "WhatsApp",
  telegram: "Telegram",
};
const CHANNEL_STATE: Record<ChannelState, { text: string; tone: string }> = {
  ready: { text: "Prêt", tone: "bg-brand-blue-ink/10 text-foreground" },
  no_contact: {
    text: "Coordonnée manquante",
    tone: "bg-muted text-muted-foreground",
  },
  not_configured: {
    text: "Non configuré côté serveur",
    tone: "bg-muted text-muted-foreground",
  },
};
function describeDelivery(result: string): string {
  if (result === "sent") return t("envoyé");
  if (result === "no_contact") return t("coordonnée manquante");
  if (result === "not_configured") return t("non configuré côté serveur");
  return result.replace(/^error: /, `${t("échec")} — `);
}
// Coordonnées de l'abonné et canaux par lesquels partent les alertes de crédit.
function NotificationsPanel({
  token,
  channels,
  onDone,
}: {
  token?: string | null;
  channels?: DjangoSnapshot["notifications"];
  onDone?: () => void;
}) {
  const [email, setEmail] = useState("");
  const [phone, setPhone] = useState("");
  const [busy, setBusy] = useState<"save" | "test" | null>(null);
  const [message, setMessage] = useState<{
    kind: "ok" | "error";
    text: string;
  } | null>(null);
  const [states, setStates] = useState(channels);
  const [telegramLink, setTelegramLink] = useState("");
  useEffect(() => setStates(channels), [channels]);
  useEffect(() => {
    if (!token) return;
    let active = true;
    getProfile(token)
      .then(profile => {
        if (!active) return;
        setEmail(profile.email ?? "");
        setPhone(profile.phone ?? "");
        setStates(profile.channels);
        setTelegramLink(profile.telegram?.linked ? "" : (profile.telegram?.link ?? ""));
      })
      .catch(() => {
        // Le formulaire reste utilisable : l'enregistrement signalera l'erreur.
      });
    return () => {
      active = false;
    };
  }, [token]);
  const emailError = email.trim() && !isValidEmail(email) ? t("Adresse e-mail invalide (ex. nom@exemple.com).") : "";
  // Le numéro WhatsApp reçoit les alertes de crédit : il est obligatoire (même règle que le serveur).
  const phoneError = !phone.trim()
    ? t("Le numéro WhatsApp est requis : il reçoit les alertes de crédit.")
    : !isValidWhatsappNumber(phone)
      ? t("Numéro invalide : 0993 456 789 ou +243 993 456 789.")
      : "";
  const [touched, setTouched] = useState(false);
  const save = async () => {
    if (!token) return;
    setTouched(true);
    if (emailError || phoneError) {
      setMessage({ kind: "error", text: t("Corrigez les champs signalés avant d'enregistrer.") });
      return;
    }
    setBusy("save");
    setMessage(null);
    try {
      const profile = await updateProfile(token, {
        email: email.trim(),
        phone: phone.trim(),
      });
      setStates(profile.channels);
      setMessage({ kind: "ok", text: t("Coordonnées enregistrées.") });
      onDone?.();
    } catch (cause) {
      setMessage({
        kind: "error",
        text:
          cause instanceof Error ? cause.message : t("Enregistrement impossible."),
      });
    } finally {
      setBusy(null);
    }
  };
  const test = async () => {
    if (!token) return;
    setBusy("test");
    setMessage(null);
    try {
      const { results } = await sendTestNotification(token);
      const summary = (Object.keys(CHANNEL_LABELS) as NotificationChannel[])
        .map(
          channel =>
            `${CHANNEL_LABELS[channel]} : ${describeDelivery(results[channel] ?? "not_configured")}`
        )
        .join(" · ");
      const sent = Object.values(results).some(result => result === "sent");
      setMessage({ kind: sent ? "ok" : "error", text: summary });
    } catch (cause) {
      setMessage({
        kind: "error",
        text: cause instanceof Error ? cause.message : t("Essai impossible."),
      });
    } finally {
      setBusy(null);
    }
  };
  const icons = { email: Mail, sms: Smartphone, whatsapp: MessageCircle, telegram: Send };
  return (
    <div className="vse-card rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5">
      <h2 className="flex items-center gap-2 text-lg font-semibold">
        <BellRing className="h-5 w-5 text-brand-blue-ink" />{t("Alertes de crédit")}</h2>
      <p className="mt-1 text-xs text-muted-foreground">{t("Vous êtes prévenu quand votre crédit descend à 15 %, puis à 10 %, 5 %, 3 % et 1 % du dernier plein.")}</p>
      <div className="mt-3 grid grid-cols-2 gap-2 lg:grid-cols-4">
        {(Object.keys(CHANNEL_LABELS) as NotificationChannel[]).map(channel => {
          const Icon = icons[channel];
          const state = CHANNEL_STATE[states?.[channel] ?? "not_configured"];
          return (
            <div
              key={channel}
              className="rounded-xl border border-border p-3"
            >
              <p className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
                <Icon className="h-3.5 w-3.5 text-brand-blue-ink" />
                {CHANNEL_LABELS[channel]}
              </p>
              <span
                className={`mt-2 inline-block rounded-full px-2 py-0.5 text-[10px] font-bold ${state.tone}`}
              >
                {t(state.text)}
              </span>
              {channel === "telegram" && telegramLink && (
                <a
                  href={telegramLink}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="mt-2 flex items-center gap-1 text-[11px] font-semibold text-brand-blue-ink underline-offset-2 hover:underline"
                >
                  <Send aria-hidden className="h-3 w-3" />
                  {t("Relier Telegram (gratuit)")}
                </a>
              )}
            </div>
          );
        })}
      </div>
      <div className="mt-3 grid gap-3 sm:grid-cols-2">
        <div>
          <Label htmlFor="contact-email" className="text-xs">
            {t("Adresse e-mail")}
          </Label>
          <Input
            id="contact-email"
            type="email"
            value={email}
            onChange={event => setEmail(event.target.value)}
            onBlur={() => setTouched(true)}
            placeholder="vous@gmail.com"
            autoComplete="email"
            aria-invalid={touched && Boolean(emailError)}
            aria-describedby={touched && emailError ? "contact-email-error" : undefined}
            className="mt-1 h-10"
          />
          {touched && emailError && (
            <p id="contact-email-error" className="mt-1 text-[11px] text-destructive">{emailError}</p>
          )}
        </div>
        <div>
          <Label htmlFor="contact-phone" className="text-xs">{t("Téléphone (SMS et WhatsApp)")}</Label>
          <Input
            id="contact-phone"
            inputMode="tel"
            value={phone}
            onChange={event => setPhone(event.target.value)}
            onBlur={() => setTouched(true)}
            placeholder="0993 456 789"
            autoComplete="tel"
            aria-invalid={touched && Boolean(phoneError)}
            aria-describedby={touched && phoneError ? "contact-phone-error" : undefined}
            className="mt-1 h-10"
          />
          {touched && phoneError && (
            <p id="contact-phone-error" className="mt-1 text-[11px] text-destructive">{phoneError}</p>
          )}
        </div>
      </div>
      <div className="mt-3 flex flex-wrap gap-2">
        <Button
          type="button"
          disabled={!token || busy !== null}
          onClick={save}
          className="h-10 bg-brand-blue hover:brightness-95"
        >
          {busy === "save" ? t("Enregistrement…") : t("Enregistrer")}
        </Button>
        <Button
          type="button"
          variant="outline"
          disabled={!token || busy !== null}
          onClick={test}
          className="h-10 border-border"
        >
          {busy === "test" ? t("Envoi…") : t("Envoyer un message d'essai")}
        </Button>
      </div>
      {message && (
        <p
          role={message.kind === "error" ? "alert" : "status"}
          className={`mt-3 rounded-lg border p-2 text-xs leading-5 ${message.kind === "ok" ? "border-brand-blue-ink/40 bg-card text-foreground" : "border-destructive/40 bg-destructive/5 text-destructive"}`}
        >
          {message.text}
        </p>
      )}
    </div>
  );
}

const ALERT_STYLE: Record<string, string> = {
  CRITICAL: "border-border border-l-4 border-l-red-500 bg-card",
  CRITIQUE: "border-border border-l-4 border-l-red-500 bg-card",
  WARNING: "border-border border-l-4 border-l-amber-500 bg-card",
  INFO: "border-border border-l-4 border-l-slate-500 bg-card",
  SUCCESS: "border-border border-l-4 border-l-brand-blue-ink bg-card",
};
function AssistantPanel({ token }: { token?: string | null }) {
  const [messages, setMessages] = useState<
    { role: "user" | "assistant"; text: string }[]
  >([]);
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const messagesRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (messagesRef.current) {
      messagesRef.current.scrollTop = messagesRef.current.scrollHeight;
    }
  }, [messages, loading]);
  const send = async (text: string) => {
    const trimmed = text.trim();
    if (!trimmed || loading) return;
    setMessages(prev => [...prev, { role: "user", text: trimmed }]);
    setQuestion("");
    setLoading(true);
    setError("");
    try {
      const result = await askDjangoAssistant(trimmed, token);
      setMessages(prev => [
        ...prev,
        { role: "assistant", text: result.answer },
      ]);
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : t("L'assistant est momentanément indisponible.")
      );
      setMessages(prev => [
        ...prev,
        {
          role: "assistant",
          text: "Votre agent IA est momentanément indisponible. Réessayez dans un instant.",
        },
      ]);
    } finally {
      setLoading(false);
    }
  };
  const suggestions = [
    "Quel est mon solde restant ?",
    "Combien de temps avant l'épuisement du crédit ?",
    "Comment économiser mon énergie ?",
    "Quel appareil consomme le plus ?",
    "Je veux utiliser 10 kWh aujourd'hui",
    "Comment gérer ma consommation ?",
    "Voir mes anomalies",
    "Comment recharger mon compteur ?",
  ];
  return (
    <div className="vse-card rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5">
      <div className="flex items-center justify-between">
        <h2 className="flex items-center gap-2 text-lg font-semibold">
          <Bot className="h-5 w-5 text-brand-blue-ink" />{t("Agent IA")}</h2>
        <StatusBadge tone="info">Contextuel</StatusBadge>
      </div>
      <p className="mt-1 text-xs text-muted-foreground">{t("Posez une question sur votre compteur, solde, consommation ou anomalies.")}</p>
      <div
        ref={messagesRef}
        className={`mt-3 flex-col gap-2 overflow-y-auto rounded-xl border border-border bg-muted p-3 ${messages.length ? "flex max-h-56" : "hidden"}`}
      >
        {messages.length === 0 && (
          <div className="flex flex-1 flex-wrap items-center justify-center gap-2">
            {suggestions.map(s => (
              <button
                key={s}
                disabled={loading}
                onClick={() => send(s)}
                className="rounded-full border border-border bg-card px-3 py-1.5 text-xs text-muted-foreground hover:bg-muted"
              >
                {s}
              </button>
            ))}
          </div>
        )}
        {messages.map((m, i) => (
          <div
            key={i}
            className={`flex shrink-0 ${m.role === "user" ? "justify-end" : "justify-start"}`}
          >
            <div
              className={`max-w-[85%] rounded-lg px-3 py-2 ${m.role === "user" ? "bg-brand-blue text-white" : "bg-card border border-border text-foreground"}`}
            >
              {m.role === "assistant" ? (
                <div className="prose pred-sm max-w-none">
                  <Streamdown>{m.text}</Streamdown>
                </div>
              ) : (
                <p className="whitespace-pre-wrap text-sm">{m.text}</p>
              )}
            </div>
          </div>
        ))}
        {loading && (
          <div className="flex justify-start">
            <div className="rounded-lg border border-border bg-card px-3 py-2 text-sm text-muted-foreground">
              <Loader2 className="mr-1 inline h-3.5 w-3.5 animate-spin" />{t("Réflexion…")}</div>
          </div>
        )}
      </div>
      {error && <p role="alert" className="mt-2 text-xs text-destructive">{error}</p>}
      <form
        className="mt-3 flex gap-2"
        onSubmit={e => {
          e.preventDefault();
          send(question);
        }}
      >
        <Input
          value={question}
          onChange={e => setQuestion(e.target.value)}
          placeholder={t("Écrivez votre question…")}
          aria-label={t("Votre question à l'agent IA")}
          className="h-11 sm:h-10"
        />
        <Button
          type="submit"
          disabled={!question.trim() || loading}
          className="h-10 bg-brand-blue hover:brightness-95"
        >
          <Send className="h-4 w-4" />
          <span className="sr-only">{t("Envoyer la question")}</span>
        </Button>
      </form>
    </div>
  );
}
function TransactionsPanel({
  data,
  token,
}: {
  data: DjangoSnapshot;
  token?: string | null;
}) {
  const [downloading, setDownloading] = useState<string | null>(null);
  const download = async (id: string) => {
    if (!token) return;
    setDownloading(id);
    try {
      const blob = await downloadReceiptPdf(token, id);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `recu-${id}.pdf`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (cause) {
      alert(
        cause instanceof Error ? cause.message : "Téléchargement impossible."
      );
    } finally {
      setDownloading(null);
    }
  };
  const recharges = data.recharges ?? [];
  return (
    <div className="vse-card rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5">
      <div className="flex items-center justify-between">
        <h2 className="flex items-center gap-2 text-lg font-semibold">
          <History className="h-5 w-5 text-brand-blue-ink" /> {t("Transactions / Recharges")}
        </h2>
        <span className="text-xs text-muted-foreground">
          {t("{n} opérations", { n: recharges.length })}
        </span>
      </div>
      <div className="mt-3 space-y-2">
        {recharges.length === 0 && (
          <p className="rounded-lg bg-muted p-3 text-xs text-muted-foreground">{t("Aucune recharge enregistrée.")}</p>
        )}
        {recharges.map(recharge => (
          <div
            key={recharge.id}
            className="flex items-center justify-between gap-3 rounded-xl border border-border p-3"
          >
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span
                  className={`rounded px-1.5 py-0.5 text-[9px] font-bold ${recharge.source === "SAISIE_MANUELLE" ? "bg-amber-500/10 text-foreground" : "bg-brand-blue-ink/10 text-foreground"}`}
                >
                  {recharge.source === "SAISIE_MANUELLE"
                    ? "REVENDEUR"
                    : "PAIEMENT EN LIGNE"}
                </span>
                <span className="text-xs text-muted-foreground">
                  {recharge.applied_at
                    ? new Date(recharge.applied_at).toLocaleDateString(intlLocale())
                    : ""}
                </span>
              </div>
              <p className="mt-1 font-mono text-sm font-semibold text-foreground">
                +{format(recharge.energy_kwh)} kWh
                {recharge.amount != null && recharge.currency
                  ? ` · ${new Intl.NumberFormat(intlLocale(), { maximumFractionDigits: recharge.currency === "USD" ? 2 : 0 }).format(recharge.amount)} ${recharge.currency === "USD" ? "US$" : "FC"}`
                  : ""}
              </p>
            </div>
            <button
              onClick={() => download(recharge.id)}
              disabled={downloading === recharge.id}
              className="flex shrink-0 items-center gap-1 rounded-lg border border-border px-2.5 py-1.5 text-xs font-medium text-muted-foreground hover:bg-muted"
            >
              <Download className="h-3.5 w-3.5" />{" "}
              {downloading === recharge.id ? "…" : t("Reçu PDF")}
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
function BudgetPanel({
  data,
  token,
  onDone,
}: {
  data: DjangoSnapshot;
  token?: string | null;
  onDone: () => void;
}) {
  const limit = data.budget?.limit_kwh || 0;
  const used = data.budget?.used_kwh || 0;
  const percent =
    limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : 0;
  const over = limit > 0 && used > limit;
  const [value, setValue] = useState(String(limit || ""));
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(
    null
  );
  const save = async () => {
    if (!token) return;
    // Virgule décimale acceptée ; 3 décimales au plus, comme le serveur.
    const parsed = Math.round(Number(value.trim().replace(",", ".")) * 1000) / 1000;
    if (!Number.isFinite(parsed) || parsed <= 0) {
      setMsg({ kind: "error", text: t("Indiquez un plafond supérieur à 0 kWh.") });
      return;
    }
    if (parsed > 100000) {
      setMsg({ kind: "error", text: t("Plafond trop élevé : 100 000 kWh au maximum.") });
      return;
    }
    setBusy(true);
    setMsg(null);
    try {
      const result = await updateBudget(token, parsed);
      setMsg({
        kind: "ok",
        text: t("Plafond défini à {kwh} kWh.", { kwh: format(result.limit_kwh) }),
      });
      onDone();
    } catch (cause) {
      setMsg({
        kind: "error",
        text:
          cause instanceof Error ? cause.message : t("Mise à jour impossible."),
      });
    } finally {
      setBusy(false);
    }
  };
  const remove = async () => {
    if (!token) return;
    setBusy(true);
    setMsg(null);
    try {
      await deleteBudget(token);
      setValue("");
      setMsg({ kind: "ok", text: t("Plafond retiré : aucune limite de consommation.") });
      onDone();
    } catch (cause) {
      setMsg({ kind: "error", text: cause instanceof Error ? cause.message : t("Mise à jour impossible.") });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="vse-card rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5">
      <div className="flex items-center justify-between">
        <h2 className="flex items-center gap-2 text-lg font-semibold">
          <ShieldCheck className="h-5 w-5 text-brand-blue-ink" />{t("Mode budget")}</h2>
        {over && (
          <span className="rounded-full border border-amber-500/40 bg-card px-2.5 py-1 text-[10px] font-bold text-foreground">
            {t("DÉPASSÉ")}
          </span>
        )}
      </div>
      <div className="mt-3">
        <div className="flex justify-between text-xs text-muted-foreground">
          <span>{t("{kwh} kWh utilisés", { kwh: format(used) })}</span>
          <span>{limit > 0 ? t("{percent} % du plafond", { percent }) : t("aucun plafond")}</span>
        </div>
        <div className="mt-1 h-2.5 w-full overflow-hidden rounded-full bg-muted">
          <div
            className={`h-full rounded-full transition-all ${over ? "bg-amber-500" : percent >= 80 ? "bg-amber-500" : "bg-brand-blue"}`}
            style={{ width: `${percent}%` }}
          />
        </div>
        {over ? (
          <p className="mt-2 text-xs text-foreground">{t("Vous avez dépassé votre plafond de consommation.")}</p>
        ) : percent >= 80 ? (
          <p className="mt-2 text-xs text-foreground">{t("Attention, vous approchez de votre plafond.")}</p>
        ) : (
          <p className="mt-2 text-xs text-muted-foreground">{t("Vous serez alerté en cas de dépassement.")}</p>
        )}
      </div>
      <div className="mt-3 flex gap-2">
        <Input
          value={value}
          onChange={e => setValue(e.target.value)}
          type="number"
          min="1"
          placeholder={t("Plafond (kWh)")}
          aria-label={t("Plafond (kWh)")}
          inputMode="decimal"
          aria-invalid={msg?.kind === "error"}
          className="h-10"
        />
        <Button
          type="button"
          disabled={busy}
          onClick={save}
          className="h-10 bg-brand-blue hover:brightness-95"
        >{t("Définir")}</Button>
        {limit > 0 && (
          <Button type="button" variant="outline" disabled={busy} onClick={remove} className="h-10">
            {t("Retirer")}
          </Button>
        )}
      </div>
      {msg && (
        <p
          role={msg.kind === "error" ? "alert" : "status"}
          className={`mt-2 text-xs ${msg.kind === "error" ? "text-destructive" : "text-foreground"}`}
        >
          {msg.text}
        </p>
      )}
    </div>
  );
}
function Dashboard({
  subscriber,
  exit,
  preview = false,
}: {
  subscriber: Subscriber;
  exit: () => void;
  preview?: boolean;
}) {
  const { data, isLoading, error, refresh, updatedAt } = useDjangoDashboard(
    subscriber.accessToken,
    preview
  );
  const [confirm, setConfirm] = useState(false);
  const [commandError, setCommandError] = useState("");
  const [submittingCommand, setSubmittingCommand] = useState(false);
  const [optimisticCommand, setOptimisticCommand] = useState<
    "ON" | "OFF" | null
  >(null);
  // Clé d'idempotence de la demande en cours : un réessai après une erreur réseau garde la
  // même clé, donc le serveur ne crée jamais deux commandes pour un seul clic.
  const relayKey = useRef<string | null>(null);
  const [search, setSearch] = useState("");
  const [activeView, setActiveView] = useState<NavId>("dashboard");
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [period, setPeriod] = useState<PeriodKey>("24h");
  const [customFrom, setCustomFrom] = useState("");
  const [customTo, setCustomTo] = useState("");
  const [showAllAlerts, setShowAllAlerts] = useState(false);
  const [ackBusy, setAckBusy] = useState<number | null>(null);
  const [alertError, setAlertError] = useState("");
  useEffect(() => {
    // Demande optimiste oubliée dès que le serveur la reflète (ou qu'il n'y a plus de commande).
    if (!data?.relay_command || data.meter.relay_desired === (optimisticCommand === "ON")) {
      setOptimisticCommand(null);
    }
  }, [data?.relay_command, data?.meter.relay_desired, optimisticCommand]);
  // Appareils connectés et série de consommation de la période choisie.
  // Déclarés avant le retour anticipé : l'ordre des hooks reste stable.
  const devicesQuery = useDjangoDevices(subscriber.accessToken, preview);
  // Relue à chaque mise à jour du tableau de bord : l'historique suit les mesures en direct.
  // 24 h : à chaque mesure. Périodes longues : au plus une fois par minute (30 jours de mesures
  // coûtent ≈ 0,9 s à agréger, et une mesure de 5 s n'y change presque rien).
  const consumptionRefreshKey = updatedAt
    ? period === "24h"
      ? updatedAt.getTime()
      : Math.floor(updatedAt.getTime() / 60_000)
    : null;
  const consumptionQuery = useDjangoConsumption(
    subscriber.accessToken,
    period,
    customFrom,
    customTo,
    preview,
    consumptionRefreshKey
  );
  const { theme, toggle: toggleTheme } = useTheme();
  // Ancre demandée depuis une sous-rubrique de la barre latérale : on fait
  // défiler la page jusqu'à la section visée, après le rendu.
  const [anchorRequest, setAnchorRequest] = useState<{
    id: string;
    nonce: number;
  } | null>(null);
  useEffect(() => {
    if (!anchorRequest) return;
    const handle = window.requestAnimationFrame(() => {
      document
        .getElementById(anchorRequest.id)
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    return () => window.cancelAnimationFrame(handle);
  }, [anchorRequest]);
  if (isLoading || !data) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-background p-6 text-center text-sm text-muted-foreground">
        {error ? (
          <div role="alert" className="max-w-sm">
            <AlertTriangle className="mx-auto mb-3 text-amber-500" />
            <p className="font-semibold text-foreground">{t("Tableau de bord indisponible")}</p>
            <p className="mt-1">{error.message}</p>
            <div className="mt-5 flex flex-wrap justify-center gap-2">
              <Button onClick={refresh}>{t("Réessayer")}</Button>
              <Button variant="outline" onClick={exit}>{t("Retour à l’accueil")}</Button>
            </div>
          </div>
        ) : (
          <div role="status" className="flex flex-col items-center gap-3">
            <Loader2 className="h-6 w-6 animate-spin text-brand-blue-ink" />
            {t("Chargement de votre tableau de bord…")}
          </div>
        )}
      </div>
    );
  }
  // État RÉEL (mesuré par le compteur) pour l'affichage ; état VOULU pour décider du sens
  // de la prochaine demande (une coupure acceptée mais pas encore exécutée compte déjà).
  const relayOn = data.meter.relay_status;
  // Juste après une demande, avant le rafraîchissement : l'état demandé fait foi.
  const relayDesiredOn = optimisticCommand
    ? optimisticCommand === "ON"
    : (data.meter.relay_desired ?? relayOn);
  const relayReason = data.meter.relay_reason ?? null;
  const pending =
    Boolean(optimisticCommand) || isActiveRelayStatus(data.relay_command?.status);
  // Crédit épuisé : le serveur refuse le rétablissement (409), seule la recharge le rétablit.
  const restoreBlocked =
    !relayDesiredOn && (relayReason === "SOLDE_EPUISE" || (data.balance.kwh ?? 0) <= 0);
  // Une commande qui attend le compteur (hors ligne, par exemple) ne bloque pas la demande
  // inverse : le serveur la remplace (SUPERSEDED). Seul l'envoi en cours empêche un double clic.
  const openRelayConfirm = () => {
    if (submittingCommand || restoreBlocked) return;
    relayKey.current = null; // nouvelle demande : nouvelle clé d'idempotence
    setCommandError("");
    setConfirm(true);
  };
  // Dernière commande terminée sans effet : l'abonné doit le savoir (et pouvoir réessayer).
  const lastCommand = data.last_relay_command;
  const lastCommandProblem =
    !pending && lastCommand && (lastCommand.status === "FAILED" || lastCommand.status === "EXPIRED")
      ? lastCommand
      : null;
  const demoTag = data.mode === "DEMO";
  const telemetry = data.telemetry;
  const spark = (arr: { kwh: number }[] | null | undefined) =>
    (arr ?? []).map(item => Number(item.kwh || 0));
  const daily = (data.consumption_daily ?? []).reduce(
    (sum, item) => sum + Number(item.kwh || 0),
    0
  );
  const weekly = (data.consumption_weekly ?? []).reduce(
    (sum, item) => sum + Number(item.kwh || 0),
    0
  );
  const daysLeft = data.estimate_hours / 24;
  const avgDaily = weekly / 7;
  // La jauge suit le niveau de crédit réel (part du dernier plein) quand l'API le fournit.
  const balanceRatio =
    typeof data.credit?.percent === "number"
      ? Math.min(1, data.credit.percent / 100)
      : Math.min(
          1,
          (data.balance.kwh ?? 0) / Math.max(data.budget.limit_kwh ?? 1, 1)
        );
  const online = data.meter.device_status === "ONLINE";
  const signal = data.meter.signal_strength ?? 0;
  const powerKw = Number(telemetry.power) / 1000;
  // Tarif réel renvoyé par l'API ; à défaut, déduit du solde (même taux kWh → FC).
  const cdfPerKwh =
    data.tariff?.cdf_per_kwh ??
    (data.balance.kwh > 0 ? data.balance.cdf / data.balance.kwh : 0);
  const lastSeen = (() => {
    if (!data.last_telemetry_at) return "inconnue";
    const seconds = Math.max(
      0,
      Math.round(
        (Date.now() - new Date(data.last_telemetry_at).getTime()) / 1000
      )
    );
    if (seconds < 60) return `il y a ${seconds} s`;
    if (seconds < 3600) return `il y a ${Math.round(seconds / 60)} min`;
    if (seconds < 86400) return `il y a ${Math.round(seconds / 3600)} h`;
    return `le ${new Date(data.last_telemetry_at).toLocaleDateString(intlLocale())}`;
  })();
  const submitRelay = async () => {
    setCommandError("");
    if (!subscriber.accessToken) {
      setCommandError(
        "La prévisualisation ne permet pas d’envoyer une commande relais."
      );
      return;
    }
    setSubmittingCommand(true);
    relayKey.current ??= newIdempotencyKey();
    try {
      const command = await requestRelayCommand(
        subscriber.accessToken,
        relayDesiredOn ? "OFF" : "ON",
        relayKey.current
      );
      relayKey.current = null; // demande aboutie : la prochaine aura sa propre clé
      setOptimisticCommand(command.desired_state);
      setConfirm(false);
    } catch (cause) {
      setCommandError(
        cause instanceof Error ? cause.message : "Commande relais impossible."
      );
    } finally {
      setSubmittingCommand(false);
    }
  };
  const kpis = [
    {
      label: "Énergie consommée",
      value: format(daily),
      unit: "kWh",
      sub: "Aujourd'hui",
      icon: Bolt,
      spark: spark(data.consumption_daily),
    },
    {
      label: "Puissance actuelle",
      value: format(powerKw),
      unit: "kW",
      sub: "En temps réel",
      icon: Activity,
      spark: spark(data.consumption),
    },
    {
      label: "Tension",
      value: format(telemetry.voltage),
      unit: "V",
      sub:
        telemetry.voltage > 253
          ? "Surtension"
          : telemetry.voltage > 0 && telemetry.voltage < 207
            ? "Sous-tension"
            : "Dans la plage normale",
      icon: GaugeIcon,
      spark: null,
    },
    {
      label: "Courant",
      value: format(telemetry.current),
      unit: "A",
      sub: "Mesure instantanée",
      icon: Zap,
      spark: null,
    },
    {
      label: "Coût du jour",
      value: Math.round(daily * cdfPerKwh).toLocaleString(intlLocale()),
      unit: "FC",
      sub: "Estimé selon votre tarif",
      icon: CircleDollarSign,
      spark: spark(data.consumption_weekly),
    },
  ];
  const alerts = data.alerts ?? [];
  const peakHour = (data.consumption ?? []).reduce<{
    label: string;
    kwh: number;
  } | null>(
    // Une heure estimée (énergie répartie sur un trou) n'est pas un pic mesuré.
    (max, c) => (!c.estimated && Number(c.kwh) > (max?.kwh ?? 0) ? c : max),
    null
  );
  const balanceIsLow = (data.balance.kwh ?? 0) < 5;
  // Navigation : chaque entrée affiche sa page dans le contenu principal.
  const goTop = () => window.scrollTo({ top: 0, behavior: "smooth" });
  // `target` : section précise visée depuis une sous-rubrique de la sidebar.
  const setView = (id: NavId, target?: string) => {
    setActiveView(id);
    if (target) setAnchorRequest({ id: target, nonce: Date.now() });
    else goTop();
  };
  const openPanel = (id: string) => {
    const target = PANEL_TO_NAV[id];
    if (target) setActiveView(target);
    window.requestAnimationFrame(goTop);
  };
  // Un bloc n'est rendu que sur la page qui le déclare ; les autres sont masqués.
  const viewCls = (block: string) =>
    NAV_BY_ID[activeView].blocks.includes(block) ? "" : "hidden";
  const acknowledge = async (alertId: number) => {
    if (!subscriber.accessToken) return;
    setAckBusy(alertId);
    setAlertError("");
    try {
      await acknowledgeAlert(subscriber.accessToken, alertId);
      refresh?.();
    } catch (cause) {
      setAlertError(
        cause instanceof Error ? cause.message : "Acquittement impossible."
      );
    } finally {
      setAckBusy(null);
    }
  };
  // Rapport téléchargeable : les mêmes relevés que ceux affichés (7 jours et 24 h).
  const downloadReport = () => {
    const rows: string[][] = [
      ["date", "jour", "consommation_kwh"],
      ...(data.consumption_weekly ?? []).map(day => [
        day.date ?? "",
        day.label,
        String(day.kwh),
      ]),
      [],
      ["date", "heure", "consommation_kwh", "recharge", "qualite"],
      ...(data.consumption ?? []).map(point => [
        point.date ?? "",
        point.label,
        point.no_data ? "" : String(point.kwh),
        point.recharge ?? "",
        point.no_data ? "aucune mesure" : point.estimated ? "estimee" : "mesuree",
      ]),
    ];
    const csv = rows
      .map(row => row.map(cell => `"${cell.replace(/"/g, '""')}"`).join(";"))
      .join("\r\n");
    const url = URL.createObjectURL(
      new Blob(["\ufeff" + csv], { type: "text/csv;charset=utf-8" })
    );
    const link = document.createElement("a");
    link.href = url;
    link.download = `rapport-consommation-${data.meter.id}.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  };
  const searchResults = (() => {
    const q = search.trim().toLowerCase();
    if (!q)
      return [] as {
        type: string;
        title: string;
        sub: string;
        target: string;
      }[];
    const out: { type: string; title: string; sub: string; target: string }[] =
      [];
    for (const r of data.recharges ?? []) {
      const srcLabel =
        r.source === "SAISIE_MANUELLE" ? t("Revendeur") : t("Paiement en ligne");
      const date = r.applied_at
        ? new Date(r.applied_at).toLocaleDateString(intlLocale())
        : "";
      const hay =
        `${srcLabel} ${r.status ?? ""} ${r.energy_kwh} ${date} recharge facture token`.toLowerCase();
      if (hay.includes(q))
        out.push({
          type: "Recharge",
          title: `+${format(r.energy_kwh)} kWh (${srcLabel})`,
          sub: `${date} · ${r.status ?? "appliqué"}`,
          target: "panel-transactions",
        });
    }
    for (const a of data.alerts ?? []) {
      const kind = alertTitle(a.kind);
      const hay = `${kind} ${a.message ?? ""}`.toLowerCase();
      if (hay.includes(q))
        out.push({
          type: "Alerte",
          title: kind,
          sub: a.message ?? "",
          target: "panel-alertes",
        });
    }
    return out.slice(0, 8);
  })();
  return (
    <div className="min-h-screen bg-background text-foreground">
      {/* Navigation : barre laterale (bureau) et tiroir (mobile / tablette) */}
      <AppShellNav
        active={activeView}
        onSelect={setView}
        drawerOpen={drawerOpen}
        onCloseDrawer={() => setDrawerOpen(false)}
        footer={
          <div className="min-w-0">
            <p className="truncate font-mono text-[11px] font-semibold text-slate-200">
              {data.meter.id}
            </p>
            <p className="mt-1 text-[11px] leading-4 text-muted-foreground">{t("Compteur prépayé intelligent · Nord-Kivu.")}</p>
          </div>
        }
      />
      {/* Main */}
      <div className="lg:pl-64">
        {/* En-tete : application, page courante, recherche, notifications, profil */}
        <AppHeader
          pageLabel={t(NAV_BY_ID[activeView].label)}
          pageHint={t(NAV_BY_ID[activeView].hint)}
          online={online}
          lastSeen={lastSeen}
          alerts={alerts}
          search={search}
          onSearchChange={setSearch}
          searchResults={searchResults}
          onSelectResult={openPanel}
          userName={`${subscriber.firstName} ${subscriber.lastName}`.trim()}
          meterId={data.meter.id}
          theme={theme}
          onToggleTheme={toggleTheme}
          onLogout={exit}
          onOpenMenu={() => setDrawerOpen(true)}
          onOpenAlerts={() => setView("alertes")}
          onOpenSettings={() => setView("parametres")}
        />
        <main
          id="dashboard-main"
          className="mx-auto max-w-[1500px] space-y-4 px-4 py-6 sm:px-5 lg:px-8"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
            <p>
              {demoTag ? t("Données de démonstration") : t("Données réelles")}
              {updatedAt && (
                <>
                  {" · "}
                  {t("mis à jour à {time}", { time: updatedAt.toLocaleTimeString(intlLocale(), { hour: "2-digit", minute: "2-digit", second: "2-digit" }) })}
                </>
              )}
            </p>
            <p className="flex items-center gap-1.5">
              <ShieldCheck className="h-3.5 w-3.5 text-brand-blue-ink" />
              <span className="font-mono">{t("Flux signé / HMAC")}</span>
            </p>
          </div>
          {/* Serveur injoignable après un premier chargement : on le dit, au lieu d'afficher
              des chiffres figés comme s'ils étaient à jour. Nouvel essai automatique. */}
          {error && (
            <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/50 bg-amber-500/10 p-3 text-xs text-foreground">
              <p className="flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
                {t("Connexion au serveur interrompue : dernières données reçues affichées. Nouvel essai automatique…")}
              </p>
              <Button size="sm" variant="outline" className="h-9" onClick={refresh}>{t("Réessayer")}</Button>
            </div>
          )}
          {/* Avis de l'exploitant (coupure programmée, maintenance) validés par l'administrateur */}
          {(data.broadcasts?.length ?? 0) > 0 && (
            <div className={`space-y-2 ${viewCls("broadcasts")}`} aria-live="polite">
              {data.broadcasts!.map(item => (
                <div
                  key={item.id}
                  className="flex gap-3 rounded-xl border border-border border-l-4 bg-card p-4 shadow-sm"
                  style={{ borderLeftColor: item.kind === "COUPURE" ? "var(--viz-2)" : "var(--viz-1)" }}
                >
                  <Megaphone className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
                  <div className="min-w-0">
                    <p className="text-sm font-semibold">{item.title}</p>
                    <p className="mt-1 whitespace-pre-line text-xs leading-5 text-muted-foreground">{item.body}</p>
                    {item.starts_at && (
                      <p className="mt-1.5 text-[11px] font-medium text-foreground">
                        {new Date(item.starts_at).toLocaleString(intlLocale(), { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" })}
                        {item.ends_at && ` → ${new Date(item.ends_at).toLocaleString(intlLocale(), { hour: "2-digit", minute: "2-digit" })}`}
                      </p>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
          {/* Mon compteur : l'essentiel d'un compteur prépayé, en un coup d'œil */}
          <MeterStatusHero
            className={viewCls("kpis")}
            balanceKwh={data.balance.kwh ?? 0}
            balanceCdf={data.balance.cdf ?? 0}
            balanceUsd={data.balance.usd ?? 0}
            creditPercent={Math.round(balanceRatio * 100)}
            daysLeft={relayOn && Number(telemetry.power) > 0 ? daysLeft : null}
            avgDaily={avgDaily}
            relayOn={relayOn}
            online={online}
            lastSeen={lastSeen}
            signal={signal}
            low={balanceIsLow}
            onRecharge={() => setView("recharges")}
            onRelay={openRelayConfirm}
            relayReason={relayReason}
            relayPending={submittingCommand}
            relayDesiredOn={relayDesiredOn}
          />
          {/* Indicateurs clés */}
          <div
            id="blk-kpis"
            className={`grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-3 xl:grid-cols-5 ${viewCls("kpis")}`}
          >
            {kpis.map(kpi => {
              const Icon = kpi.icon;
              return (
                <KpiCard
                  key={kpi.label}
                  label={t(kpi.label)}
                  value={kpi.value}
                  unit={kpi.unit}
                  sub={t(kpi.sub)}
                  icon={<Icon className="h-3.5 w-3.5" />}
                  sparkline={
                    kpi.spark ? (
                      <Sparkline
                        values={kpi.spark}
                        stroke="var(--brand-blue-ink)"
                        fill="var(--brand-blue-wash)"
                      />
                    ) : undefined
                  }
                />
              );
            })}
          </div>
          {/* Rangée principale : courbe temps réel, état du compteur, alertes */}
          <div
            className={`grid gap-4 ${
              viewCls("live") === ""
                ? "xl:grid-cols-3"
                : viewCls("meter") === "" && viewCls("alerts") === ""
                  ? "md:grid-cols-2"
                  : ""
            }`}
          >
            {/* Live chart */}
            <div
              id="panel-live"
              className={`vse-card rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5 xl:col-span-2 ${viewCls("live")}`}
            >
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="text-[10px] font-semibold uppercase tracking-[.16em] text-muted-foreground">{t("Dernières 24 h · par heure")}</p>
                  <h2 className="mt-1 flex items-center gap-2 text-lg font-semibold">
                    {t("Consommation en temps réel")}{" "}
                    <StatusBadge tone="success">{t("En direct")}</StatusBadge>
                  </h2>
                </div>
                <div className="flex flex-wrap justify-end gap-2 text-[11px] font-medium text-muted-foreground">
                  <span className="flex items-center gap-1">
                    <span className="h-0.5 w-3 rounded-full bg-brand-blue-ink" />{" "}
                    {t("Énergie (kWh / heure)")}
                  </span>
                  <span className="flex items-center gap-1">
                    <span className="h-2 w-2 rounded-full" style={{ background: "var(--viz-2)" }} />{" "}
                    {t("Recharge")}
                  </span>
                  {data.consumption.some(point => point.estimated) && (
                    <span className="flex items-center gap-1" title={t("Relevés manquants : énergie mesurée répartie sur la période")}>
                      <span className="h-2.5 w-3 rounded-sm bg-muted-foreground/20" /> {t("Estimé")}
                    </span>
                  )}
                </div>
              </div>
              <div className="mt-4">
                <LiveChart series={data.consumption} />
              </div>
            </div>
            {/* Right column: états + alertes */}
            <div className="space-y-4">
              <div
                id="panel-compteur"
                className={`vse-card rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5 ${viewCls("meter")}`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-lg font-semibold">{t("État du compteur")}</h2>
                  <StatusBadge tone={online ? "success" : "neutral"}>
                    {online ? t("En ligne") : t("Hors ligne")}
                  </StatusBadge>
                </div>
                <div className="mt-4 flex items-center gap-4">
                  <div className="relative flex h-20 w-20 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-slate-800 to-slate-900 text-white">
                    <Power className="h-8 w-8" />
                    <span className="absolute bottom-1.5 right-1.5 h-2.5 w-2.5 rounded-full bg-brand-blue" />
                  </div>
                  <div className="min-w-0">
                    <p className="text-xs text-muted-foreground">{t("ID Compteur")}</p>
                    <p className="font-mono text-sm font-semibold">
                      {data.meter.id}
                    </p>
                    <p className="mt-1 text-xs text-muted-foreground">
                      {t("Mode :")}{" "}
                      <span className="font-medium text-foreground">{t("Prépayé")}</span>
                    </p>
                    <p className="mt-0.5 flex items-center gap-1 text-xs text-muted-foreground">
                      <Clock3 className="h-3 w-3" /> {t("Dernière communication")}{" "}
                      {lastSeen}
                    </p>
                  </div>
                </div>
                <div className="mt-4 grid grid-cols-2 gap-2 text-xs text-muted-foreground">
                  <span className="flex items-center gap-1.5">
                    <Wifi className="h-3.5 w-3.5 text-brand-blue-ink" /> Signal{" "}
                    {signal}%
                  </span>
                  <span className="flex items-center gap-1.5">
                    <Cpu className="h-3.5 w-3.5 text-muted-foreground" />{" "}
                    {data.meter.firmware_version}
                  </span>
                </div>
                {/* Relay control (kept for the project contract) */}
                <div className="mt-4 rounded-xl border border-border bg-muted p-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="text-[10px] font-bold uppercase tracking-wide text-muted-foreground">
                        {t("Relais / Alimentation")}
                      </p>
                      <p className="mt-0.5 flex items-center gap-1.5 text-sm font-semibold text-foreground">
                        <span
                          aria-hidden
                          className={`h-1.5 w-1.5 shrink-0 rounded-full ${relayOn ? "bg-brand-blue" : "bg-amber-500"}`}
                        />
                        {pending
                          ? t("COMMANDE EN ATTENTE")
                          : relayOn
                            ? t("Alimentation active")
                            : t("Alimentation coupée")}
                      </p>
                      {data.relay_command && isActiveRelayStatus(data.relay_command.status) && (
                        <p className="mt-0.5 text-[11px] text-muted-foreground">
                          {t("Statut")} : {t(RELAY_STATUS_LABEL[data.relay_command.status])}
                          {data.relay_command.status === "SENT" && data.relay_command.delivery_count
                            ? ` (${data.relay_command.delivery_count}×)`
                            : ""}
                        </p>
                      )}
                    </div>
                    <Button
                      disabled={submittingCommand || restoreBlocked}
                      onClick={openRelayConfirm}
                      className="h-9 bg-amber-500 text-brand-navy hover:brightness-90"
                      variant="secondary"
                    >
                      {relayDesiredOn ? t("Demander l’isolement") : t("Rétablir le courant")}
                    </Button>
                  </div>
                  {restoreBlocked && (
                    <p role="status" className="mt-2 rounded-md border border-amber-500/40 bg-card p-2 text-xs text-foreground">
                      {t("Courant coupé : le crédit est épuisé. Rechargez pour le rétablir automatiquement.")}
                    </p>
                  )}
                  {commandError && !confirm && (
                    <p className="mt-2 rounded-md border border-amber-500/40 bg-card p-2 text-xs text-foreground">
                      {commandError}
                    </p>
                  )}
                  {lastCommandProblem && (
                    <p role="status" className="mt-2 rounded-md border border-red-500/40 bg-card p-2 text-xs text-foreground">
                      {lastCommandProblem.status === "EXPIRED"
                        ? t("Votre dernière demande a expiré : le compteur ne l'a pas reçue à temps. Vous pouvez la renouveler.")
                        : t("Votre dernière demande n'a pas été exécutée par le compteur. Vérifiez le relais ou réessayez.")}
                    </p>
                  )}
                  <RelayCommandHistory
                    accessToken={subscriber.accessToken}
                    version={`${lastCommand?.id ?? ""}:${lastCommand?.status ?? ""}`}
                  />
                </div>
              </div>
              <div
                id="panel-alertes"
                className={`vse-card rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5 ${viewCls("alerts")}`}
              >
                <div className="flex items-center justify-between">
                  <h2 className="text-lg font-semibold">{t("Alertes récentes")}</h2>
                  {alerts.length > 3 && (
                    <button
                      type="button"
                      aria-expanded={showAllAlerts}
                      onClick={() => setShowAllAlerts(value => !value)}
                      className="-my-2 inline-flex min-h-10 items-center px-1 text-xs font-medium text-foreground hover:underline lg:min-h-0"
                    >
                      {showAllAlerts
                        ? t("Réduire")
                        : `${t("Voir tout")} (${alerts.length})`}
                    </button>
                  )}
                </div>
                <div className="mt-3">
                  <CreditLevel credit={data.credit} balance={data.balance} />
                </div>
                <div className="mt-3 space-y-2" aria-live="polite">
                  {alerts.length === 0 && (
                    <p className="rounded-lg bg-muted p-3 text-xs text-muted-foreground">{t("Aucune alerte récente.")}</p>
                  )}
                  {(showAllAlerts ? alerts : alerts.slice(0, 3)).map(
                    (alert, index) => (
                      <div
                        key={alert.id ?? `${alert.kind}-${index}`}
                        className={`flex items-start justify-between gap-2 rounded-lg border p-3 ${ALERT_STYLE[alert.severity] ?? ALERT_STYLE.INFO}`}
                      >
                        <div className="flex items-start gap-2">
                          {alert.severity === "INFO" ? (
                            <Info className="mt-0.5 h-4 w-4 shrink-0" />
                          ) : (
                            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                          )}
                          <div>
                            <p className="text-xs font-semibold">
                              {alertTitle(alert.kind)}
                            </p>
                            <p className="mt-0.5 text-[11px] leading-4 opacity-90">
                              {alert.message}
                            </p>
                          </div>
                        </div>
                        <div className="flex shrink-0 flex-col items-end gap-1">
                          <span className="text-[10px] opacity-70">
                            {alert.created_at
                              ? new Date(alert.created_at).toLocaleTimeString(
                                  intlLocale(),
                                  { hour: "2-digit", minute: "2-digit" }
                                )
                              : ""}
                          </span>
                          {alert.id !== undefined && subscriber.accessToken && (
                            <button
                              disabled={ackBusy === alert.id}
                              onClick={() => acknowledge(alert.id as number)}
                              type="button"
                              className="inline-flex min-h-10 items-center rounded-md border border-current/30 px-3 py-1 text-xs font-semibold hover:bg-card/60 disabled:opacity-60 lg:min-h-7 lg:px-2 lg:text-[10px]"
                            >
                              {ackBusy === alert.id ? t("Enregistrement…") : t("Marquer lue")}
                            </button>
                          )}
                        </div>
                      </div>
                    )
                  )}
                  {alertError && (
                    <p className="text-xs text-foreground">{alertError}</p>
                  )}
                </div>
              </div>
            </div>
          </div>
          {/* Répartition, historique et prévision */}
          <div
            className={`grid gap-4 ${viewCls("consommation") === "" ? "xl:grid-cols-3" : ""}`}
          >
            <div
              id="panel-consommation"
              className={`xl:col-span-2 ${viewCls("consommation")}`}
            >
              <ConsumptionBreakdown data={data} />
            </div>
            <div className="space-y-4">
              <div
                id="panel-rapport"
                className={`vse-card rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5 ${viewCls("historique")}`}
              >
                <p className="text-[10px] font-semibold uppercase tracking-[.16em] text-muted-foreground">{t("Historique")}</p>
                <h2 className="mt-1 text-lg font-semibold">{t("Relevés jour par jour")}</h2>
                <div className="mt-4">
                  <WeeklyBars series={data.consumption_weekly ?? []} />
                </div>
                <button
                  onClick={downloadReport}
                  className="mt-2 flex min-h-6 items-center gap-1 text-xs font-semibold text-foreground underline underline-offset-4"
                >
                  <Download className="h-3.5 w-3.5" />{t("Télécharger le rapport (CSV)")}</button>
              </div>
              <div
                id="blk-prevision"
                className={`vse-card rounded-xl border border-border bg-card p-5 text-center shadow-sm ${viewCls("prevision")}`}
              >
                <p className="text-[10px] font-semibold uppercase tracking-[.16em] text-muted-foreground">{t("Prévision")}</p>
                <h2 className="mt-1 text-lg font-semibold">{t("Prévision & Solde")}</h2>
                <div className="mt-3">
                  <Gauge
                    ratio={balanceRatio}
                    center={`~${format(daysLeft, 1)} j`}
                    sub="avant l'épuisement du solde"
                  />
                </div>
                <p className="mt-2 text-xs text-muted-foreground">
                  {t("Consommation moyenne")}{" "}
                  <span className="font-semibold tabular-nums text-foreground">
                    {format(avgDaily, 1)} {t("kWh/jour")}
                  </span>
                </p>
              </div>
            </div>
          </div>
          {/* Rechargement, transactions, budget et agent IA */}
          <div
            className={`grid gap-4 ${viewCls("recharges") === "" ? "xl:grid-cols-2" : ""}`}
          >
            <div id="panel-recharges" className={viewCls("recharges")}>
              <RechargePanel
                token={subscriber.accessToken}
                onDone={refresh}
                cdfPerUsd={data.cdf_per_usd}
                cdfPerKwh={data.tariff?.cdf_per_kwh}
              />
            </div>
            <div id="panel-transactions" className={viewCls("transactions")}>
              <TransactionsPanel data={data} token={subscriber.accessToken} />
            </div>
            <div id="panel-budget" className={viewCls("budget")}>
              <BudgetPanel
                data={data}
                token={subscriber.accessToken}
                onDone={refresh}
              />
            </div>
            <div id="panel-assistant" className={viewCls("assistant")}>
              <AssistantPanel token={subscriber.accessToken} />
            </div>
            <div
              id="panel-notifications"
              className={`xl:col-span-2 ${viewCls("notifications")}`}
            >
              <NotificationsPanel
                token={subscriber.accessToken}
                channels={data.notifications}
                onDone={refresh}
              />
            </div>
          </div>
          {/* Programme d'énergie : l'abonné fixe lui-même le kWh qu'il veut utiliser */}
          <div className={`mt-4 ${viewCls("programme")}`}>
            <EnergyPlanPanel
              token={subscriber.accessToken}
              onDone={refresh}
            />
          </div>
          {/* Courbe de la période choisie */}
          <div className={`mt-4 ${viewCls("charts")}`}>
            <SectionCard
              id="panel-charts"
              eyebrow="Analyse par période"
              icon={<BarChart3 className="h-4 w-4" />}
              title={t("Courbe de consommation")}
              hint="Choisissez une période : la courbe et le total sont recalculés à partir des relevés du compteur."
              actions={
                <span className="text-xs text-muted-foreground">
                  Total{" "}
                  <span className="font-semibold tabular-nums text-foreground">
                    {format(consumptionQuery.data?.total_kwh ?? 0)} kWh
                  </span>
                </span>
              }
              bodyClassName="space-y-4"
            >
              <PeriodTabs
                value={period}
                onChange={setPeriod}
                from={customFrom}
                to={customTo}
                onRangeChange={(nextFrom: string, nextTo: string) => {
                  setCustomFrom(nextFrom);
                  setCustomTo(nextTo);
                }}
              />
              {period === "custom" && (!customFrom || !customTo) && (
                <p className="text-xs text-muted-foreground">{t("Renseignez les deux dates pour afficher la période personnalisée.")}</p>
              )}
              {consumptionQuery.isLoading && (
                <div className="flex items-center justify-center gap-2 py-10 text-xs text-muted-foreground">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />{t("Chargement de la période…")}</div>
              )}
              {!consumptionQuery.isLoading &&
                consumptionQuery.error &&
                (consumptionQuery.data?.points?.length ?? 0) === 0 && (
                  <EmptyState
                    title={t("Période indisponible")}
                    description={consumptionQuery.error.message}
                    compact
                  />
                )}
              {!consumptionQuery.isLoading &&
                (consumptionQuery.data?.points?.length ?? 0) > 0 &&
                (consumptionQuery.data?.total_kwh ?? 0) === 0 && (
                  <EmptyState
                    title={t("Aucune consommation enregistrée sur cette période")}
                    description={t("Le compteur n'a transmis aucun relevé exploitable pour ces dates. La courbe s'affichera dès la première télémétrie.")}
                    compact
                  />
                )}
              {!consumptionQuery.isLoading &&
                (consumptionQuery.data?.total_kwh ?? 0) > 0 &&
                (consumptionQuery.data?.granularity === "hour" ? (
                  <LiveChart series={consumptionQuery.data?.points ?? []} />
                ) : (
                  <WeeklyBars series={consumptionQuery.data?.points ?? []} />
                ))}
            </SectionCard>
          </div>
          {/* Appareils connectés */}
          <div id="blk-devices" className={`mt-4 ${viewCls("devices")}`}>
            <DevicesPanel
              snapshot={devicesQuery.data}
              isLoading={devicesQuery.isLoading}
              error={devicesQuery.error}
            />
          </div>
          {/* Pied de page : conseils et statut du système */}
          <div
            id="blk-footer"
            className={viewCls("footer")}
          >
            <div className="vse-card rounded-xl border border-border bg-card p-4 shadow-sm sm:p-5">
              <h3 className="text-sm font-semibold text-muted-foreground">{t("Conseils pour économiser")}</h3>
              <div className="mt-3 space-y-2 text-xs leading-5 text-muted-foreground">
                <p className="flex items-start gap-2">
                  <Leaf className="mt-0.5 h-3.5 w-3.5 shrink-0 text-brand-blue-ink" />
                  {t("Votre pic de consommation quotidien apparaît vers")}{" "}
                  <b>{peakHour?.label ?? "—"}</b> (
                  {peakHour ? `${format(peakHour.kwh, 2)} kWh` : t("pas encore de données")}).
                </p>
                <p className="flex items-start gap-2">
                  <TrendingUp className="mt-0.5 h-3.5 w-3.5 shrink-0 text-brand-blue-ink" />
                  {t("Consommation moyenne :")} <b>{format(avgDaily, 1)} {t("kWh/jour")}</b>.
                </p>
                {balanceIsLow && (
                  <p className="flex items-start gap-2">
                    <Bolt className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-500" />
                    {t("Solde faible ({kwh} kWh) : pensez à recharger.", { kwh: format(data.balance.kwh, 1) })}
                  </p>
                )}
                <p className="flex items-start gap-2">
                  <Bolt className="mt-0.5 h-3.5 w-3.5 shrink-0 text-brand-blue-ink" />
                  {relayOn
                    ? t("Le relais est actif : votre compteur fonctionne normalement.")
                    : t("Le relais est coupé : rétablissez le solde pour reprendre la fourniture.")}
                </p>
              </div>
            </div>
          </div>
          <p className="mt-6 pb-4 text-center text-xs text-muted-foreground">{t("© 2026 Virunga Smart Energy · Compteur intelligent v{version}", { version: __APP_VERSION__ })}</p>
        </main>
      </div>
      {/* Confirmation dialog for the relay command */}
      <Dialog open={confirm} onOpenChange={setConfirm}>
        <DialogContent className="rounded-xl border-border p-0 sm:max-w-md">
          <div className="p-6">
            <DialogHeader>
              <DialogTitle className="text-xl font-bold">{t("Confirmer la demande relais")}</DialogTitle>
              <DialogDescription>
                {relayDesiredOn
                  ? t("Le compteur coupera le courant à sa prochaine communication (quelques secondes s'il est en ligne). Votre solde est préservé.")
                  : t("Le compteur rétablira le courant à sa prochaine communication (quelques secondes s'il est en ligne).")}
              </DialogDescription>
            </DialogHeader>
            {!online && (
              <p role="status" className="mt-4 rounded-md border border-amber-500/40 bg-amber-500/10 p-2 text-xs text-foreground">
                {t("Le compteur est hors ligne : la demande lui sera transmise à son retour, ou expirera après 24 h.")}
              </p>
            )}
            {commandError && (
              <p role="alert" className="mt-4 rounded-md border border-red-500/40 bg-red-500/10 p-2 text-xs text-foreground">
                {commandError}
              </p>
            )}
            <DialogFooter className="mt-6">
              <Button
                disabled={submittingCommand}
                onClick={submitRelay}
                variant="secondary"
                className={
                  relayDesiredOn
                    ? "bg-amber-500 text-brand-navy hover:brightness-90"
                    : "bg-brand-blue text-white hover:brightness-95"
                }
              >
                {relayDesiredOn
                  ? t("Confirmer l’isolement")
                  : t("Confirmer le rétablissement")}
              </Button>
            </DialogFooter>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
export default function Home() {
  // Consomme la langue active : changer de langue rafraîchit tout l'écran.
  useLocale();
  const previewMode = import.meta.env.DEV
    ? new URLSearchParams(window.location.search).get("ui")
    : null;
  const previewDashboard = previewMode === "dashboard";
  const [open, setOpen] = useState(previewMode === "login");
  const [subscriber, setSubscriber] = useState<Subscriber | null>(
    previewDashboard
      ? {
          firstName: "Amani",
          lastName: "Kambale",
          meterCode: "12345678901234567890",
        }
      : null
  );
  const authenticate = async (input: SubscriberLogin) => {
    const session = await loginSubscriber(input);
    setSubscriber({
      firstName: session.subscriber.firstName,
      lastName: session.subscriber.lastName,
      meterCode: session.subscriber.meterCode,
      accessToken: session.accessToken,
    });
  };
  // Inscription : le serveur renvoie immédiatement la session, donc l'abonné entre
  // dans son tableau de bord sans repasser par la connexion.
  const registerAccount = async (input: SubscriberRegistration) => {
    const session = await registerSubscriber(input);
    setSubscriber({
      firstName: session.subscriber.firstName,
      lastName: session.subscriber.lastName,
      meterCode: input.meterCode,
      accessToken: session.accessToken,
    });
  };
  // L'accueil est public : personne n'entre dans un espace abonné sans le demander. Le bouton
  // « Espace Abonné » reprend la session gardée (« Rester connecté », cookie HTTP-only
  // vse_refresh) ; sans session valable, il ouvre la connexion (nom, prénom, code secret).
  const openSubscriberSpace = async () => {
    if (!previewMode && hasSessionHint("subscriber")) {
      try {
        const session = await refreshSubscriberSession();
        setSubscriber({
          firstName: session.subscriber.firstName,
          lastName: session.subscriber.lastName,
          meterCode: session.subscriber.meterCode,
          accessToken: session.accessToken,
        });
        return;
      } catch {
        // Session expirée ou révoquée : connexion demandée.
      }
    }
    setOpen(true);
  };
  const leave = () => {
    // Efface aussi le cookie de session côté serveur, sinon la reconnexion
    // automatique rouvrirait l'espace abonné après « Se déconnecter ».
    void logoutSubscriber();
    clearSubscriberSession();
    setSubscriber(null);
  };
  return (
    <>
      {subscriber ? (
        <Dashboard
          subscriber={subscriber}
          preview={previewDashboard}
          exit={leave}
        />
      ) : (
        <PublicView login={() => void openSubscriberSpace()} />
      )}
      <SubscriberAuthDialog
        open={open}
        setOpen={setOpen}
        submit={authenticate}
        register={registerAccount}
        brand={<Brand dark />}
      />
    </>
  );
}
