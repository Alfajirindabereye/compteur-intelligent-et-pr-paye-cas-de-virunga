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
    <div className="min-h-screen w-full flex items-center justify-center bg-gradient-to-br from-slate-50 to-slate-100">
      <Card className="w-full max-w-lg mx-4 shadow-sm border-0 bg-white/80 backdrop-blur-sm">
        <CardContent className="pt-8 pb-8 text-center">
          <div className="flex justify-center mb-6">
            <div className="relative">
              <div className="absolute inset-0 bg-muted rounded-full animate-pulse" />
              <AlertCircle aria-hidden className="relative h-16 w-16" />
            </div>
          </div>

          <h1 className="text-2xl font-semibold text-slate-900 mb-2">404</h1>

          <h2 className="text-lg font-semibold text-slate-700 mb-4">
            {t("Page introuvable")}
          </h2>

          <p className="text-slate-600 mb-8 leading-relaxed">
            {t("Cette page n'existe pas.")}
            <br />
            {t("Elle a peut-être été déplacée ou supprimée.")}
          </p>

          <div
            id="not-found-button-group"
            className="flex flex-col sm:flex-row gap-2 justify-center"
          >
            <Button
              onClick={handleGoHome}
              className="bg-slate-600 hover:bg-slate-700 text-white px-6 py-2 rounded-xl transition-all duration-200 shadow-sm hover:shadow-sm"
            >
              <Home aria-hidden className="w-4 h-4 mr-2" />
              {t("Retour à l’accueil")}
            </Button>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
