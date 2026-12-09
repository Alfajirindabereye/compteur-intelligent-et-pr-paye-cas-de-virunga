import React, { useEffect, useRef, useState, type FormEvent } from "react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  getAdminOverview,
  getAdminToken,
  hasSessionHint,
  issueManualToken,
  logoutAdmin,
  refreshAdminSession,
  type AdminOverview,
} from "@/lib/djangoEnergy";
import { Link, useLocation } from "wouter";
import { useNoIndex } from "@/pages/Connexion";
import { AlertTriangle, ArrowLeft, BellRing, Cpu, Gauge, LogOut, RadioTower, ShieldAlert } from "lucide-react";
import { t } from "@/i18n";
import { AdminAI } from "@/components/vse/AdminAI";
import { AdminBroadcasts } from "@/components/vse/AdminBroadcasts";
import { AdminNotifications } from "@/components/vse/AdminNotifications";
import { AdminResellers } from "@/components/vse/AdminResellers";
import { useLocale } from "@/i18n/I18nContext";
import { groupKeypadCode } from "@/lib/keypadCode";

/** Déconnexion automatique après 30 minutes sans activité (souris, clavier, toucher). */
export const ADMIN_IDLE_MS = 30 * 60 * 1000;

function TokenIssuer({ token }: { token: string }) {
  const [meterId, setMeterId] = useState("");
  const [energy, setEnergy] = useState("10");
  const [busy, setBusy] = useState(false);
  const [issued, setIssued] = useState("");
  const [error, setError] = useState("");

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    const parsed = Number(energy);
    if (!meterId.trim() || !Number.isFinite(parsed) || parsed <= 0) {
      setError(t("Indiquez un compteur et une énergie positive."));
      return;
    }
    setBusy(true);
    setError("");
    setIssued("");
    try {
      const result = await issueManualToken(token, meterId.trim(), parsed);
      setIssued(result.token);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("Émission impossible."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card className="border-0 shadow-sm">
      <CardHeader>
        <CardTitle>{t("Émettre un token de recharge (revendeur)")}</CardTitle>
      </CardHeader>
      <CardContent>
        <form
          onSubmit={submit}
          className="grid gap-4 sm:grid-cols-[1fr_140px_auto] sm:items-end"
        >
          <div>
            <Label htmlFor="issue-meter">{t("Identifiant du compteur")}</Label>
            <Input
              id="issue-meter"
              className="mt-2 h-10 font-mono"
              placeholder="VSF-DEMO-ALF-001"
              value={meterId}
              onChange={event => setMeterId(event.target.value)}
            />
          </div>
          <div>
            <Label htmlFor="issue-energy">{t("Énergie (kWh)")}</Label>
            <Input
              id="issue-energy"
              type="number"
              min="0.001"
              step="any"
              className="mt-2 h-10"
              value={energy}
              onChange={event => setEnergy(event.target.value)}
            />
          </div>
          <Button type="submit" disabled={busy} className="h-10">
            {busy ? t("Émission…") : t("Émettre")}
          </Button>
        </form>
        {error && <p role="alert" className="mt-4 text-xs text-destructive">{error}</p>}
        {issued && (
          <div className="mt-4 rounded-xl border border-brand-blue-ink/40 bg-card p-4">
            <p className="text-xs font-semibold text-foreground">{t("Code à transmettre à l’abonné, à taper au clavier du compteur (une seule fois) :")}</p>
            <p className="mt-2 break-all font-mono text-sm font-semibold tracking-wider text-foreground">
              {groupKeypadCode(issued)}
            </p>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export default function Admin() {
  // Consomme la langue active : changer de langue rafraîchit l'écran.
  useLocale();
  useNoIndex();
  const [, navigate] = useLocation();
  const [token, setToken] = useState<string | null>(() => getAdminToken());
  const [overview, setOverview] = useState<AdminOverview | null>(null);
  const [error, setError] = useState("");
  const idleTimer = useRef<number | undefined>(undefined);

  // Route protégée : sans session, retour à la connexion, qui ramènera ensuite ici.
  const goToLogin = (reason?: "inactif") => {
    const back = encodeURIComponent(window.location.pathname);
    navigate(`/connexion?espace=personnel&suivant=${back}${reason ? `&motif=${reason}` : ""}`, { replace: true });
  };

  // Page rechargée : le jeton (en mémoire) est perdu ; le cookie HTTP-only de session en
  // redonne un. Sans session valable : connexion.
  useEffect(() => {
    if (token) return;
    let active = true;
    (hasSessionHint("admin") ? refreshAdminSession() : Promise.reject(new Error("Aucune session")))
      .then(next => {
        if (active) setToken(next);
      })
      .catch(() => {
        if (active) goToLogin();
      });
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const logout = (reason?: "inactif") => {
    setToken(null);
    setOverview(null);
    void logoutAdmin().finally(() => goToLogin(reason));
  };

  // Session inactive : on ferme l'accès administrateur au bout de ADMIN_IDLE_MS.
  useEffect(() => {
    if (!token) return;
    const arm = () => {
      window.clearTimeout(idleTimer.current);
      idleTimer.current = window.setTimeout(() => logout("inactif"), ADMIN_IDLE_MS);
    };
    const events = ["pointerdown", "keydown", "wheel", "touchstart"] as const;
    events.forEach(name => window.addEventListener(name, arm, { passive: true }));
    arm();
    return () => {
      window.clearTimeout(idleTimer.current);
      events.forEach(name => window.removeEventListener(name, arm));
    };
  }, [token]);

  useEffect(() => {
    if (!token) return;
    let active = true;
    const load = () =>
      getAdminOverview(token)
        .then(next => {
          if (!active) return;
          setOverview(next);
          setError("");
        })
        .catch(cause => {
          if (!active) return;
          setError(
            cause instanceof Error ? cause.message : t("Supervision indisponible.")
          );
        });
    load();
    const timer = window.setInterval(load, 15000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [token]);

  if (!token)
    return (
      <div role="status" className="flex min-h-screen items-center justify-center bg-muted/40 p-6 text-sm text-muted-foreground">
        {t("Vérification de la session…")}
      </div>
    );
  if (!overview)
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-4 bg-muted/40 p-6 text-center text-sm text-muted-foreground">
        {error ? (
          <>
            <p>{error}</p>
            <Button variant="outline" onClick={() => logout()}>
              {t("Se reconnecter")}
            </Button>
          </>
        ) : (
          t("Chargement de la supervision…")
        )}
      </div>
    );

  const stats = [
    {
      label: "Compteurs suivis",
      value: overview.totalMeters,
      icon: Cpu,
      tone: "text-foreground",
    },
    {
      label: "Compteurs en ligne",
      value: overview.onlineMeters,
      icon: RadioTower,
      tone: "text-foreground",
    },
    {
      label: "Soldes bas",
      value: overview.lowBalanceMeters,
      icon: Gauge,
      tone: "text-foreground",
    },
    {
      label: "Alertes ouvertes",
      value: overview.openAlerts,
      icon: BellRing,
      tone: "text-foreground",
    },
    {
      label: "Tentatives de fraude (30 j)",
      value: overview.fraudAttempts30d ?? 0,
      icon: ShieldAlert,
      tone: "text-foreground",
    },
  ];

  return (
    <div className="min-h-screen bg-muted/40">
      <header className="bg-[#0f172a] text-white">
        <div className="container flex items-center justify-between gap-4 py-4">
          <div>
            <p className="text-xs uppercase tracking-[0.2em] text-white/70">{t("Virunga Smart Energy")}</p>
            <h1 className="mt-1 text-lg font-semibold">
              {t("Supervision administrateur")}
            </h1>
          </div>
          <div className="flex items-center gap-4">
            <Link
              href="/"
              className="flex items-center gap-2 text-sm text-white hover:text-white"
            >
              <ArrowLeft aria-hidden className="h-4 w-4" />{t("Espace abonné")}</Link>
            <button
              onClick={() => logout()}
              className="flex items-center gap-2 text-sm text-white hover:text-white"
            >
              <LogOut aria-hidden className="h-4 w-4" />{t("Se déconnecter")}</button>
          </div>
        </div>
      </header>
      <main className="vse-page-in container space-y-6 py-8">
        {error && (
          <p role="alert" className="flex items-start gap-2 rounded-xl border border-amber-500/40 bg-card p-4 text-xs text-foreground">
            <AlertTriangle aria-hidden className="h-4 w-4 text-warning-ink" />
            {t("Dernière actualisation impossible :")} {error}
          </p>
        )}
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-5">
          {stats.map(stat => {
            const Icon = stat.icon;
            return (
              <Card key={stat.label} className="border-0 shadow-sm">
                <CardContent className="flex items-center gap-4 p-6">
                  <Icon aria-hidden className={`h-8 w-8 ${stat.tone}`} />
                  <div>
                    <div className="text-2xl font-semibold">{stat.value}</div>
                    <div className="text-sm text-muted-foreground">{stat.label}</div>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
        <Card className="border-0 shadow-sm">
          <CardHeader>
            <CardTitle>{t("État par secteur")}</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {overview.sectors.length === 0 && (
              <p className="text-sm text-muted-foreground">{t("Aucun secteur enregistré.")}</p>
            )}
            {overview.sectors.map(sector => (
              <div
                key={sector.name}
                className="flex flex-col justify-between gap-2 rounded-xl border border-border p-4 sm:flex-row sm:items-center"
              >
                <div>
                  <div className="font-semibold text-foreground">
                    {sector.name}
                  </div>
                  <div className="mt-1 text-sm text-muted-foreground">
                    {sector.territory} · {sector.total} compteur
                    {sector.total > 1 ? "s" : ""}
                  </div>
                </div>
                <div className="flex gap-2">
                  <Badge className="border-0 bg-brand-blue-ink/10 text-foreground">
                    {t("{n} en ligne", { n: sector.online })}
                  </Badge>
                  <Badge className="border-0 bg-muted text-muted-foreground">
                    {t("{n} hors ligne", { n: sector.offline })}
                  </Badge>
                </div>
              </div>
            ))}
          </CardContent>
        </Card>
        <AdminAI token={token} />
        <AdminBroadcasts token={token} />
        <AdminResellers token={token} />
        <AdminNotifications token={token} />
        <TokenIssuer token={token} />
        <p className="text-xs leading-5 text-muted-foreground">
          {t("Les visuels territoriaux de la plateforme sont des illustrations éditoriales générées pour présenter le contexte ; ils ne constituent pas des preuves photographiques documentaires.")}
        </p>
      </main>
    </div>
  );
}
