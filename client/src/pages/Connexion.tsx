import { useEffect, useState, type FormEvent } from "react";
import { Link, useLocation } from "wouter";
import { AlertTriangle, ArrowLeft, Eye, EyeOff, Loader2, LockKeyhole } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { t } from "@/i18n";
import { useLocale } from "@/i18n/I18nContext";
import { loginAdmin } from "@/lib/djangoEnergy";

/** Page privée : demande aux moteurs de recherche de ne pas l'indexer ni suivre ses liens. */
export function useNoIndex() {
  useEffect(() => {
    const meta = document.createElement("meta");
    meta.name = "robots";
    meta.content = "noindex, nofollow";
    document.head.appendChild(meta);
    return () => meta.remove();
  }, []);
}

/**
 * `/connexion?espace=personnel` : connexion du personnel, ouverte depuis le lien discret
 * « Espace personnel » du pied de page.
 *
 * Le SERVEUR décide où aller après la connexion (personnel : administration de
 * l'application ; autre compte : tableau de bord). L'adresse du back-office Django
 * (ADMIN_URL_PATH) n'apparaît ni ici, ni dans le JavaScript, ni dans la réponse de l'API.
 * Les abonnés et les revendeurs gardent leur propre connexion (nom, prénom, code secret).
 */
export default function Connexion() {
  useLocale();
  useNoIndex();
  const [, navigate] = useLocation();
  const params = new URLSearchParams(window.location.search);
  const requested = params.get("suivant") ?? "";
  const idle = params.get("motif") === "inactif";
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [visible, setVisible] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = await loginAdmin(username.trim(), password, requested);
      // Navigation dans la page : le jeton d'accès, gardé en mémoire, reste disponible.
      navigate(result.redirect || "/", { replace: true });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : t("Connexion impossible."));
      setPassword("");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="vse-page-in flex min-h-screen items-center justify-center bg-muted/40 p-6">
      <Card className="w-full max-w-md border-0 shadow-sm">
        <CardContent className="p-8">
          <LockKeyhole aria-hidden className="mx-auto mb-4 h-6 w-6 text-brand-blue" />
          <h1 className="text-center text-2xl font-semibold">{t("Espace personnel")}</h1>
          <p className="mt-2 text-center text-sm leading-6 text-muted-foreground">
            {t("Connexion réservée au personnel de la plateforme.")}
          </p>
          {idle && (
            <p role="status" className="mt-4 flex items-start gap-2 rounded-xl border border-border bg-card p-3 text-xs">
              <AlertTriangle aria-hidden className="h-4 w-4 shrink-0 text-warning-ink" />
              {t("Session fermée après 30 minutes d'inactivité. Reconnectez-vous.")}
            </p>
          )}
          <form onSubmit={submit} className="mt-6 space-y-4">
            <div>
              <Label htmlFor="staff-username">{t("Identifiant")}</Label>
              <Input
                id="staff-username"
                name="username"
                className="mt-2 h-11"
                autoComplete="username"
                autoCapitalize="off"
                spellCheck={false}
                value={username}
                onChange={event => setUsername(event.target.value)}
                required
              />
            </div>
            <div>
              <Label htmlFor="staff-password">{t("Mot de passe")}</Label>
              <div className="relative mt-2">
                <Input
                  id="staff-password"
                  name="password"
                  type={visible ? "text" : "password"}
                  className="h-11 pr-12"
                  autoComplete="current-password"
                  value={password}
                  onChange={event => setPassword(event.target.value)}
                  required
                />
                <button
                  type="button"
                  onClick={() => setVisible(current => !current)}
                  aria-label={visible ? t("Masquer le mot de passe") : t("Afficher le mot de passe")}
                  aria-pressed={visible}
                  className="absolute inset-y-0 right-0 flex w-12 items-center justify-center rounded-r-md text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-brand-blue"
                >
                  {visible ? <EyeOff aria-hidden className="h-5 w-5" /> : <Eye aria-hidden className="h-5 w-5" />}
                </button>
              </div>
            </div>
            {error && (
              <p role="alert" className="rounded-xl border border-destructive/40 bg-destructive/5 p-2 text-xs text-destructive">
                {error}
              </p>
            )}
            <Button type="submit" disabled={busy} aria-busy={busy} className="h-11 w-full">
              {busy && <Loader2 aria-hidden className="mr-2 h-4 w-4 animate-spin" />}
              {busy ? t("Connexion…") : t("Se connecter")}
            </Button>
          </form>
          <div className="mt-6 space-y-1 border-t border-border pt-4 text-center text-sm">
            <a href="/?connexion=abonne" className="block py-2 font-semibold text-brand-blue-ink hover:underline">
              {t("Vous êtes abonné ? Accéder à mon compteur")}
            </a>
            <Link href="/" className="inline-flex items-center gap-2 py-2 text-muted-foreground hover:text-foreground hover:underline">
              <ArrowLeft aria-hidden className="h-4 w-4" />
              {t("Retour à l'accueil")}
            </Link>
          </div>
        </CardContent>
      </Card>
    </main>
  );
}
