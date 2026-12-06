import messages from './messages.json' with { type: 'json' }

export type Locale = 'en' | 'zh'
export const LOCALE_KEY = 'orbisarium.prototype.ui-locale.v1'

export function initialLocale(storage: Pick<Storage, 'getItem'> | null): Locale {
  try { return storage?.getItem(LOCALE_KEY) === 'zh' ? 'zh' : 'en' }
  catch { return 'en' }
}

export function persistLocale(locale: Locale, storage: Pick<Storage, 'setItem'> | null): boolean {
  try {
    if (!storage) return false
    storage.setItem(LOCALE_KEY, locale)
    return true
  } catch { return false }
}

export function translate(locale: Locale, message: string, values: Record<string, string | number> = {}): string {
  const result = locale === 'zh' ? (messages as Record<string, string>)[message] ?? message : message
  return result.replace(/\{(\w+)\}/g, (slot, key) => values[key] === undefined ? slot : String(values[key]))
}
