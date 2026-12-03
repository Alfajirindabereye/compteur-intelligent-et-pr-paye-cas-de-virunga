import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import {
  DEFAULT_LOCALE,
  isLocale,
  LOCALE_STORAGE_KEY,
  setModuleLocale,
  translate,
  type Locale,
} from "./index";

type I18nValue = {
  locale: Locale;
  setLocale: (locale: Locale) => void;
  /** Traduit un texte source français vers la langue active. */
  t: (source: string, vars?: Record<string, string | number>) => string;
};

// Valeur par défaut = français : un composant utilisé hors du fournisseur
// (tests unitaires, aperçus) affiche donc le texte source, sans régression.
const FALLBACK: I18nValue = {
  locale: DEFAULT_LOCALE,
  setLocale: () => {},
  t: (source, vars) => translate(source, DEFAULT_LOCALE, vars),
};

const I18nContext = createContext<I18nValue>(FALLBACK);

function readStoredLocale(): Locale {
  try {
    const stored = window.localStorage.getItem(LOCALE_STORAGE_KEY);
    if (isLocale(stored)) return stored;
  } catch {
    /* accès au stockage refusé : on reste sur le français */
  }
  return DEFAULT_LOCALE;
}

export function I18nProvider({
  children,
  locale: forced,
}: {
  children: ReactNode;
  /** Langue imposée (tests) ; sinon celle mémorisée, par défaut le français. */
  locale?: Locale;
}) {
  const [locale, setLocaleState] = useState<Locale>(forced ?? readStoredLocale);

  // La langue active est publiée dans le module dès le rendu : `t()` renvoie
  // toujours la bonne langue, y compris pour les composants sans crochet.
  setModuleLocale(locale);

  const setLocale = useCallback((next: Locale) => {
    setModuleLocale(next);
    setLocaleState(next);
    try {
      window.localStorage.setItem(LOCALE_STORAGE_KEY, next);
    } catch {
      /* stockage indisponible : le changement reste actif pour la session */
    }
  }, []);

  useEffect(() => {
    document.documentElement.lang = locale;
  }, [locale]);

  const value = useMemo<I18nValue>(
    () => ({
      locale,
      setLocale,
      t: (source, vars) => translate(source, locale, vars),
    }),
    [locale, setLocale]
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nValue {
  return useContext(I18nContext);
}

/** Raccourci courant : la fonction de traduction seule. */
export function useT(): I18nValue["t"] {
  return useContext(I18nContext).t;
}

export function useLocale(): {
  locale: Locale;
  setLocale: I18nValue["setLocale"];
} {
  const { locale, setLocale } = useContext(I18nContext);
  return { locale, setLocale };
}
