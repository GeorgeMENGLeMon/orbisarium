import { useRef } from 'react'
import { useI18n } from '../../i18n/I18n'
import { getSignal } from '../../data/readFixtureAdapter'
import { GROUNDED_STREAM_EVENTS } from '../../data/groundedStream'
import { useAppState } from '../../state/AppState'
import { AnnotationToolbar } from './AnnotationToolbar'
import { ReaderContextRail } from './ReaderContextRail'

export function Reader({ contextWidth = 280, contextVisible = true }: { contextWidth?: number; contextVisible?: boolean }) {
  const { t } = useI18n()
  const { state } = useAppState()
  const event = GROUNDED_STREAM_EVENTS.find(item => item.id === state.selectedEventId)
  const bodyRef = useRef<HTMLDivElement>(null!)
  if (!event) return null
  const signal = getSignal('grounded', event.id)

  return (
    <main className="flex h-full min-w-0 flex-1 gap-6 overflow-hidden bg-white p-8">
      <article key={event.id} className={`gi-reader-enter min-w-0 max-w-[680px] flex-1 overflow-y-auto pr-2 ${contextVisible ? '' : 'mx-auto'}`}>
        <div className="gi-mono mb-3 text-[11px] leading-[1.4] text-[var(--gi-text-secondary)]">{t('Stream')} / {event.entityName}</div>
        <h1 className="mb-3 text-[28px] font-bold leading-[1.2] tracking-[-.02em]">{event.content.title}</h1>
        <div className="mb-6 text-[11px] leading-[1.4] text-[var(--gi-text-secondary)]">{t('Observed {date} · Publication date {publicationDate}', { date: signal?.observedAt?.value ?? t('unknown'), publicationDate: signal?.publishedAt?.value ?? t('unknown') })}</div>
        <div className="mb-6 h-px bg-[var(--gi-border-default)]" />
        <div ref={bodyRef} className="relative">
          <AnnotationToolbar containerRef={bodyRef} />
          <div className="space-y-4">
            {event.content.body.map((section, index) => section.type === 'heading' ? (
              <h2 key={index} className="pt-2 text-[20px] font-semibold leading-[1.3]">{section.text}</h2>
            ) : section.type === 'subheading' ? (
              <h3 key={index} className="pt-1 text-[15px] font-semibold leading-[1.3]">{section.text}</h3>
            ) : (
              <p key={index} className="text-[15px] font-normal leading-[1.65]" lang={index === 0 ? 'en' : undefined} data-source-excerpt={index === 0 || undefined}>{index === 0 ? section.text : t(section.text)}</p>
            ))}
          </div>
        </div>
      </article>
      {contextVisible && <ReaderContextRail width={contextWidth} />}
    </main>
  )
}
