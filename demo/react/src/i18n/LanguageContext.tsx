import React, { createContext, useCallback, useContext, useEffect, useState } from 'react';
import { AppLanguage, TRANSLATIONS, TranslationKey } from './translations';

const STORAGE_KEY = 'virms_language';

interface LanguageContextValue {
  language: AppLanguage;
  setLanguage: (lang: AppLanguage) => void;
  t: (key: TranslationKey, fallback?: string) => string;
  trNav: (routeOrLabel: string) => string;
}

const defaultTranslate = (key: TranslationKey, fallback?: string): string =>
  TRANSLATIONS.en[key] ?? fallback ?? key;

const LanguageContext = createContext<LanguageContextValue>({
  language: 'en',
  setLanguage: () => {},
  t: defaultTranslate,
  trNav: (label: string) => label,
});

function readStoredLanguage(): AppLanguage {
  if (typeof window === 'undefined') return 'en';
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    return saved === 'ml' ? 'ml' : 'en';
  } catch {
    return 'en';
  }
}

export const LanguageProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [language, setLanguageState] = useState<AppLanguage>(readStoredLanguage);

  const setLanguage = useCallback((lang: AppLanguage) => {
    setLanguageState(lang);
    try {
      window.localStorage.setItem(STORAGE_KEY, lang);
    } catch {
      // Ignore storage errors in restricted environments.
    }
  }, []);

  useEffect(() => {
    if (typeof document !== 'undefined') {
      document.documentElement.lang = language === 'ml' ? 'ml' : 'en';
    }
  }, [language]);

  const t = useCallback(
    (key: TranslationKey, fallback?: string): string => {
      const dict = TRANSLATIONS[language];
      return dict[key] ?? TRANSLATIONS.en[key] ?? fallback ?? key;
    },
    [language]
  );

  const trNav = useCallback(
    (routeOrLabel: string): string => {
      const navKey = `nav.${routeOrLabel}` as TranslationKey;
      const dict = TRANSLATIONS[language];
      return dict[navKey] ?? routeOrLabel;
    },
    [language]
  );

  return (
    <LanguageContext.Provider value={{ language, setLanguage, t, trNav }}>
      {children}
    </LanguageContext.Provider>
  );
};

export function useLanguage() {
  return useContext(LanguageContext);
}
