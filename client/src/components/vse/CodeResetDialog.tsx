import { useEffect, useId, useState, type FormEvent } from "react";
import { CheckCircle2, KeyRound, Loader2, Mail } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { FormField, SecretCodeInput, describedBy } from "@/components/vse/AuthFields";
import { t } from "@/i18n";
import { requestCodeReset, resetSecretCode } from "@/lib/djangoEnergy";
import {
  formatMeterCode,
  isValidMeterCode,
  isValidSecretCode,
  normalizeMeterCode,
} from "@/lib/meterValidation";

/**
 * « Code oublié » de l'abonné, en deux temps :
 * 1. sans lien (`token` absent) : le code compteur, puis un message neutre. Le lien part
 *    seulement vers l'e-mail ou le Telegram déjà enregistrés ; sinon, agent ou revendeur ;
 * 2. avec le lien reçu (`?code-oublie=…`) : choix du nouveau code (usage unique, 30 min).
 */
export function CodeResetDialog({
  open,
  setOpen,
  token,
  onDone,
}: {
  open: boolean;
  setOpen: (value: boolean) => void;
  token?: string | null;
  onDone?: () => void;
}) {
  const uid = useId().replace(/:/g, "");
  const [meterCode, setMeterCode] = useState("");
  const [secret, setSecret] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [result, setResult] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    setError("");
    setResult("");
    setSecret("");
    setConfirm("");
  }, [open, token]);

  const askLink = async (event: FormEvent) => {
    event.preventDefault();
    if (!isValidMeterCode(meterCode)) {
      setError(t("Le code compteur doit contenir exactement 20 chiffres."));
      return;
    }
    setBusy(true);
    setError("");
    try {
      setResult(await requestCodeReset(normalizeMeterCode(meterCode)));
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : t("Demande impossible pour le moment."));
    } finally {
      setBusy(false);
    }
  };

  const chooseCode = async (event: FormEvent) => {
    event.preventDefault();
    if (!isValidSecretCode(secret)) {
      setError(t("8 caractères : lettres, chiffres et au moins un signe (ex. @ # !)."));
      return;
    }
    if (secret !== confirm) {
      setError(t("Les deux codes ne sont pas identiques."));
      return;
    }
    setBusy(true);
    setError("");
    try {
      setResult(await resetSecretCode(token ?? "", secret));
      onDone?.();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : t("Ce lien n'est plus valable. Demandez-en un nouveau."));
    } finally {
      setBusy(false);
    }
  };

  const fieldId = `${uid}-meter`;
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogContent className="max-w-md rounded-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <KeyRound aria-hidden className="h-5 w-5 text-brand-blue" />
            {token ? t("Choisir un nouveau code") : t("Code oublié")}
          </DialogTitle>
          <DialogDescription>
            {token
              ? t("Ce lien ne sert qu'une fois et reste valable 30 minutes.")
              : t("Nous envoyons un lien à l'adresse e-mail ou au compte Telegram liés à votre compteur.")}
          </DialogDescription>
        </DialogHeader>

        {result ? (
          <div role="status" className="flex items-start gap-3 rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-100">
            {token ? <CheckCircle2 aria-hidden className="mt-0.5 h-5 w-5 shrink-0" /> : <Mail aria-hidden className="mt-0.5 h-5 w-5 shrink-0" />}
            <p>{t(result)}</p>
          </div>
        ) : token ? (
          <form noValidate onSubmit={chooseCode} className="space-y-4">
            <SecretCodeInput
              id={`${uid}-new`}
              label={t("Nouveau code secret")}
              value={secret}
              onChange={setSecret}
              mode="create"
              onSuggest={code => {
                setSecret(code);
                setConfirm(code);
              }}
            />
            <SecretCodeInput id={`${uid}-confirm`} label={t("Confirmer le code")} value={confirm} onChange={setConfirm} mode="confirm" />
            {error && <p role="alert" className="text-sm text-danger-ink">{t(error)}</p>}
            <Button type="submit" disabled={busy} aria-busy={busy} className="min-h-12 w-full rounded-xl">
              {busy && <Loader2 aria-hidden className="mr-2 h-5 w-5 animate-spin" />}
              {t("Enregistrer le nouveau code")}
            </Button>
          </form>
        ) : (
          <form noValidate onSubmit={askLink} className="space-y-4">
            <FormField id={fieldId} label={t("Code du compteur (20 chiffres)")} error={error ? t(error) : undefined}>
              <Input
                id={fieldId}
                inputMode="numeric"
                autoComplete="off"
                value={formatMeterCode(meterCode)}
                onChange={event => setMeterCode(normalizeMeterCode(event.target.value))}
                aria-invalid={Boolean(error)}
                aria-describedby={describedBy(fieldId, error)}
                className="h-12 font-mono"
                placeholder="0000 0000 0000 0000 0000"
              />
            </FormField>
            <Button type="submit" disabled={busy} aria-busy={busy} className="min-h-12 w-full rounded-xl">
              {busy && <Loader2 aria-hidden className="mr-2 h-5 w-5 animate-spin" />}
              {t("Recevoir un lien")}
            </Button>
            <p className="text-xs leading-5 text-muted-foreground">
              {t("Pas d'e-mail ni de Telegram enregistré ? Contactez un agent ou votre revendeur.")}
            </p>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
