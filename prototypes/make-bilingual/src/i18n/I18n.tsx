import { createContext, useContext, useEffect, useState, type ReactNode } from 'react'
import { initialLocale, persistLocale, translate, type Locale } from './locale'

type I18n = {
  locale: Locale
  toggle: () => void
  t: (message: string, values?: Record<string, string | number>) => string
}
const Context = createContext<I18n | null>(null)

function storage(): Storage | null {
  try { return window.localStorage }
  catch { return null }
}

export function I18nProvider({ children }: { children: ReactNode }) {
  const [locale, setLocale] = useState<Locale>(() => initialLocale(storage()))
  useEffect(() => {
    document.documentElement.lang = locale === 'zh' ? 'zh-CN' : 'en'
    persistLocale(locale, storage())
  }, [locale])
  return <Context.Provider value={{ locale, toggle: () => setLocale(value => value === 'en' ? 'zh' : 'en'), t: (message, values) => translate(locale, message, values) }}>{children}</Context.Provider>
}

export function useI18n() {
  const value = useContext(Context)
  if (!value) throw new Error('I18nProvider is missing')
  return value
}

export function LanguageSwitch() {
  const { locale, toggle } = useI18n()
  const label = locale === 'en' ? 'Switch interface to Chinese' : '切换界面为英文'
  return <button type="button" className="gi-control gi-language-switch" onClick={toggle} aria-label={label} title={label} aria-pressed={locale === 'zh'}>
    <span lang="en" data-active={locale === 'en'}>EN</span>
    <span lang="zh-CN" data-active={locale === 'zh'}>中</span>
  </button>
}
