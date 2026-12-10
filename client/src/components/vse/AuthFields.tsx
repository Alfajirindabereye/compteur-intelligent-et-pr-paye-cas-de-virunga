import { useState, type ReactNode } from "react";
import { Check, Circle, Eye, EyeOff, Sparkles, XCircle } from "lucide-react";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { t } from "@/i18n";
import { SECRET_CODE_LENGTH, secretCodeRules, suggestSecretCode } from "@/lib/meterValidation";

/**
 * Briques de formulaire partagées par la connexion abonné et l'espace revendeur :
 * libellé visible, mention « facultatif », aide ou erreur reliée au champ
 * (aria-describedby), et saisie du code secret avec ses règles en direct.
 */
export function FormField({
  id,
  label,
  hint,
  error,
  optional,
  children,
  className,
}: {
  id: string;
  label: string;
  hint?: string;
  error?: string;
  optional?: boolean;
  children: ReactNode;
  className?: string;
}) {
  return (
    <div className={className}>
      <Label htmlFor={id} className="flex items-baseline gap-2 text-sm font-semibold">
        {label}
        {optional && (
          <span className="text-xs font-normal text-muted-foreground">({t("facultatif")})</span>
        )}
      </Label>
      <div className="mt-2">{children}</div>
      {error ? (
        <p id={`${id}-error`} role="alert" className="mt-2 flex items-start gap-2 text-xs text-danger-ink">
          <XCircle aria-hidden className="h-4 w-4" />
          {error}
        </p>
      ) : hint ? (
        <p id={`${id}-hint`} className="mt-2 text-xs leading-5 text-muted-foreground">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

export function describedBy(id: string, error?: string, hint?: string) {
  return error ? `${id}-error` : hint ? `${id}-hint` : undefined;
}

export function SecretCodeInput({
  id,
  label,
  value,
  onChange,
  error,
  hint,
  mode,
  names = [],
  onSuggest,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  error?: string;
  hint?: string;
  /** « create » affiche les règles en direct et le bouton de suggestion. */
  mode: "login" | "create" | "confirm";
  names?: string[];
  onSuggest?: (code: string) => void;
}) {
  const [visible, setVisible] = useState(false);
  const rules = mode === "create" ? secretCodeRules(value, names) : [];
  const helpId = describedBy(id, error, hint);
  return (
    <FormField id={id} label={label} error={error} hint={hint}>
      <div className="relative">
        <Input
          id={id}
          name={id}
          type={visible ? "text" : "password"}
          autoComplete={mode === "login" ? "current-password" : "new-password"}
          autoCapitalize="off"
          autoCorrect="off"
          spellCheck={false}
          maxLength={mode === "login" ? 64 : SECRET_CODE_LENGTH}
          value={value}
          onChange={event => onChange(event.target.value.replace(/\s/g, ""))}
          aria-invalid={Boolean(error)}
          aria-describedby={[helpId, rules.length ? `${id}-rules` : undefined].filter(Boolean).join(" ") || undefined}
          className="h-12 pr-12 font-mono text-lg tracking-[.3em] placeholder:font-sans placeholder:text-sm placeholder:tracking-normal"
          placeholder={t("8 caractères")}
        />
        <button
          type="button"
          onClick={() => setVisible(current => !current)}
          aria-label={visible ? t("Masquer le code") : t("Afficher le code")}
          title={visible ? t("Masquer le code") : t("Afficher le code")}
          aria-pressed={visible}
          className="absolute inset-y-0 right-0 flex w-12 items-center justify-center rounded-r-md text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-brand-blue"
        >
          {visible ? <EyeOff aria-hidden className="h-5 w-5" /> : <Eye aria-hidden className="h-5 w-5" />}
        </button>
      </div>
      {mode === "create" && (
        <div className="mt-2 rounded-xl border border-border bg-muted/40 p-4">
          <ul id={`${id}-rules`} className="grid grid-cols-1 gap-2 text-xs sm:grid-cols-2" aria-label={t("Règles du code secret")}>
            {rules.map(rule => (
              <li key={rule.key} className={`flex items-center gap-2 ${rule.ok ? "text-emerald-700 dark:text-emerald-400" : "text-muted-foreground"}`}>
                {rule.ok ? <Check aria-hidden className="h-4 w-4 shrink-0" /> : <Circle aria-hidden className="h-4 w-4 shrink-0" />}
                {t(rule.label)}
              </li>
            ))}
          </ul>
          {onSuggest && (
            <button
              type="button"
              onClick={() => {
                const code = suggestSecretCode();
                setVisible(true);
                onSuggest(code);
              }}
              className="mt-2 inline-flex min-h-9 items-center gap-2 rounded-xl px-2 text-xs font-semibold text-brand-blue-ink hover:bg-brand-blue/10 focus-visible:outline-2 focus-visible:outline-brand-blue"
            >
              <Sparkles aria-hidden className="h-4 w-4" />
              {t("Proposer un code solide")}
            </button>
          )}
        </div>
      )}
    </FormField>
  );
}

export function RememberCheckbox({
  id,
  checked,
  onChange,
}: {
  id: string;
  checked: boolean;
  onChange: (value: boolean) => void;
}) {
  return (
    <label htmlFor={id} className="flex cursor-pointer items-start gap-2 rounded-xl border border-border p-4 text-sm hover:bg-muted/40">
      <input
        id={id}
        type="checkbox"
        checked={checked}
        onChange={event => onChange(event.target.checked)}
        className="mt-1 h-5 w-5 shrink-0 accent-brand-blue"
      />
      <span>
        <span className="font-semibold">{t("Se souvenir de moi")}</span>
        <span className="block text-xs leading-5 text-muted-foreground">
          {t("30 jours sans ressaisir le code sur cet appareil. Laissez décoché sur un appareil partagé.")}
        </span>
      </span>
    </label>
  );
}

export function StepIndicator({ steps, current }: { steps: string[]; current: number }) {
  return (
    <ol className="flex items-center gap-2" aria-label={t("Étapes")}>
      {steps.map((label, index) => {
        const done = index < current;
        const active = index === current;
        return (
          <li key={label} className="flex min-w-0 flex-1 flex-col gap-2" aria-current={active ? "step" : undefined}>
            <span
              className={`h-1.5 rounded-full transition-colors ${
                done ? "bg-emerald-500" : active ? "bg-brand-blue" : "bg-muted"
              }`}
            />
            <span className={`truncate text-xs font-semibold ${active ? "text-foreground" : "text-muted-foreground"}`}>
              {index + 1}. {label}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

/** Lieux proposés à la saisie (le champ reste libre). */
export const PLACE_SUGGESTIONS = [
  "Goma",
  "Nyiragongo",
  "Rutshuru",
  "Kiwanja",
  "Matebe",
  "Rubare",
  "Kibumba",
  "Sake",
  "Masisi",
  "Butembo",
  "Beni",
];
