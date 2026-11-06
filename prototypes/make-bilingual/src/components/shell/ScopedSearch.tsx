import { Search, X } from 'lucide-react'
import { useI18n } from '../../i18n/I18n'
import { useEffect, useRef, useState } from 'react'

interface ScopedSearchProps {
  query: string
  onQueryChange: (query: string) => void
  placeholder: string
  label: string
}

export function ScopedSearch({ query, onQueryChange, placeholder, label }: ScopedSearchProps) {
  const { t } = useI18n()
  const [open, setOpen] = useState(Boolean(query))
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement
      const editable = target.matches('input, textarea, [contenteditable="true"]')
      if (event.key === '/' && !editable && !event.metaKey && !event.ctrlKey && !event.altKey) {
        event.preventDefault()
        setOpen(true)
        requestAnimationFrame(() => inputRef.current?.focus())
      }
      if (event.key === 'Escape' && open) {
        if (query) onQueryChange('')
        else setOpen(false)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, query, onQueryChange])

  if (!open) {
    return <button type="button" className="gi-control flex h-8 w-8 items-center justify-center" onClick={() => { setOpen(true); requestAnimationFrame(() => inputRef.current?.focus()) }} aria-label={t(label)}><Search size={15} /></button>
  }

  return (
    <label className="gi-search flex h-8 min-w-0 flex-1 items-center gap-2 px-2">
      <Search size={14} className="shrink-0 text-[var(--gi-text-muted)]" />
      <input ref={inputRef} autoFocus value={query} onChange={event => onQueryChange(event.target.value)} placeholder={t(placeholder)} aria-label={t(label)} className="min-w-0 flex-1 border-0 bg-transparent text-[13px] outline-none" />
      <button type="button" className="gi-control flex h-6 w-6 shrink-0 items-center justify-center" onClick={() => query ? onQueryChange('') : setOpen(false)} aria-label={t(query ? 'Clear search' : 'Close search')}><X size={13} /></button>
    </label>
  )
}
