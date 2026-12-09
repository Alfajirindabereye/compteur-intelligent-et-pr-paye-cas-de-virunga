import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { AlertCircle, Home } from "lucide-react";
import { useLocation } from "wouter";
import { t } from "@/i18n";
import { useLocale } from "@/i18n/I18nContext";

export default function NotFound() {
  useLocale();
  const [, setLocation] = useLocation();

  const handleGoHome = () => {
    setLocation("/");
  };

  return (
    <main className="flex min-h-screen w-full items-center justify-center bg-background p-4">
      <Card className="w-full max-w-lg shadow-sm">
        <CardContent className="py-8 text-center">
          <AlertCircle aria-hidden className="mx-auto mb-6 h-12 w-12 text-muted-foreground" />
          <p className="text-sm font-semibold text-muted-foreground">404</p>
          <h1 className="mt-2 text-2xl font-semibold text-foreground">{t("Page introuvable")}</h1>
          <p className="mt-4 text-sm leading-6 text-muted-foreground">
            {t("Cette page n'existe pas.")}
            <br />
            {t("Elle a peut-être été déplacée ou supprimée.")}
          </p>
          <div id="not-found-button-group" className="mt-8 flex justify-center">
            <Button onClick={handleGoHome} className="px-6">
              <Home aria-hidden />
              {t("Retour à l’accueil")}
            </Button>
          </div>
        </CardContent>
      </Card>
    </main>
  );
}
