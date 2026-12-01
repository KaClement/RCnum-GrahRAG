import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { initialLang, LangContextObject, STORAGE_KEY, translate, type Key, type Lang } from "./i18n";

export default function LangProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(initialLang);
  const setLang = useCallback((next: Lang) => {
    localStorage.setItem(STORAGE_KEY, next);
    setLangState(next);
  }, []);
  useEffect(() => {
    document.documentElement.lang = lang;
    document.querySelector('meta[name="description"]')?.setAttribute("content", translate(lang, "meta.description"));
  }, [lang]);
  const value = useMemo(() => ({ lang, setLang, t: (key: Key, vars?: Record<string, string | number>) => translate(lang, key, vars) }), [lang, setLang]);
  return <LangContextObject.Provider value={value}>{children}</LangContextObject.Provider>;
}

