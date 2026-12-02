import { useRef } from 'react'
import { ExternalLink } from 'lucide-react'
import Markdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { useI18n } from '../../i18n/I18n'
import { getSignal } from '../../data/readFixtureAdapter'
import { GROUNDED_STREAM_EVENTS } from '../../data/groundedStream'
import { useAppState } from '../../state/AppState'
import { useReaderPosition, useReadingContinuity } from '../../state/readingContinuity'
import { AnnotationToolbar } from './AnnotationToolbar'
import { ReaderContextRail } from './ReaderContextRail'
import type { ArrivalSample } from '../stream/arrivalDemo'

const excerptElements: Components = {
  h1: ({ children }) => <h2>{children}</h2>,
  img: ({ alt }) => <span>{alt}</span>,
  a: ({ children, href }) => <a href={href} target="_blank" rel="noreferrer">{children}</a>,
  table: ({ children }) => <div className="gi-replay-table"><table>{children}</table></div>,
}

function ReaderExcerpt({ text, title }: { text: string; title: string }) {
  const leadingTitle = /^# [^\r\n]+(?:\r?\n|$)/.exec(text)
  const displayed = leadingTitle?.[0].slice(2).trim().normalize('NFC') === title.trim().normalize('NFC')
    ? text.slice(leadingTitle[0].length).trimStart()
    : text
  return <Markdown skipHtml remarkPlugins={[remarkGfm]} components={excerptElements}>{displayed}</Markdown>
}

export function Reader({ contextWidth = 280, contextVisible = true, demoItem, adaptive = false }: { contextWidth?: number; contextVisible?: boolean; demoItem?: ArrivalSample; adaptive?: boolean }) {
  const { t } = useI18n()
  const { state } = useAppState()
  const event = GROUNDED_STREAM_EVENTS.find(item => item.id === state.selectedEventId)
  const signal = !demoItem && event ? getSignal('grounded', event.id) : null
  const reading = useReadingContinuity()
  // A source version and its displayed representation are not necessarily the same.
  const positionKey = !reading ? undefined : demoItem
    ? JSON.stringify([demoItem.fixtureSignalId ?? demoItem.url, demoItem.documentVersionId ?? null, 'replay', demoItem.excerpt])
    : event ? JSON.stringify([event.id, signal?.documentVersionId ?? null, 'stream', event.content.body]) : undefined
  const positionRef = useReaderPosition(positionKey)
  const readingProps = reading ? { ref: positionRef, tabIndex: 0, 'aria-label': t('Reader'), 'data-arrival-reader': true } : {}
  const block = (id: string) => reading ? id : undefined
  const bodyRef = useRef<HTMLDivElement>(null!)
  if (demoItem) return (
    <main className="flex h-full min-w-0 flex-1 gap-6 overflow-hidden bg-white p-8">
      <article key={positionKey ?? demoItem.id} {...readingProps} className={`gi-reader-enter min-w-0 max-w-[680px] flex-1 overflow-y-auto pr-2 ${contextVisible ? '' : 'mx-auto'}`}>
        <div data-reader-block={block('breadcrumb')} className="gi-mono mb-3 text-[11px] text-[var(--gi-text-secondary)]">{t('Stream')} / {demoItem.source.name}</div>
        <h1 data-reader-block={block('title')} className="mb-3 text-[28px] font-bold leading-[1.2]">{demoItem.title}</h1>
        <div data-reader-block={block('metadata')} className="mb-6 space-y-1 border-b border-[var(--gi-border-default)] pb-4 text-[11px] text-[var(--gi-text-secondary)]">
          <p>{t('Public-source replay')} · {t('Not verified')} · {t('Not analyzed')}</p>
          <p>{t('Observed {date} · Publication date {publicationDate}', {
            date: demoItem.observedAt ?? t('unknown'), publicationDate: demoItem.publishedAt ?? t('unknown'),
          })}</p>
        </div>
        {demoItem.excerpt && (adaptive
          ? <div className="gi-replay-prose" data-reader-block={block('excerpt')} lang="en" data-arrival-excerpt><ReaderExcerpt text={demoItem.excerpt} title={demoItem.title} /></div>
          : <p data-reader-block={block('excerpt')} className="text-[15px] leading-[1.65]" lang="en" data-arrival-excerpt>{demoItem.excerpt}</p>)}
        <a className="gi-control mt-3 inline-flex items-center gap-1 px-2 py-1 text-[12px]" href={demoItem.url} target="_blank" rel="noreferrer">
          {t('Open original source')} <ExternalLink size={13} aria-hidden="true" />
        </a>
      </article>
      {contextVisible && <aside className="gi-context-rail h-full shrink-0 overflow-y-auto py-1 pl-6" style={{ width: contextWidth }}>
        <h2 className="mb-6 text-[15px] font-semibold">{t('Context')}</h2>
        <h3 className="mb-1 text-[13px] font-semibold">{t('Source')}</h3>
        <p className="mb-6 text-[11px] text-[var(--gi-text-secondary)]">{demoItem.source.name} · {t('Public-source replay')}</p>
        <h3 className="mb-1 text-[13px] font-semibold">{t('Evidence')}</h3>
        <p className="text-[11px] text-[var(--gi-text-secondary)]">{t('No claim bound yet')}</p>
      </aside>}
    </main>
  )
  if (!event) return null

  return (
    <main className="flex h-full min-w-0 flex-1 gap-6 overflow-hidden bg-white p-8">
      <article key={positionKey ?? event.id} {...readingProps} className={`gi-reader-enter min-w-0 max-w-[680px] flex-1 overflow-y-auto pr-2 ${contextVisible ? '' : 'mx-auto'}`}>
        <div data-reader-block={block('breadcrumb')} className="gi-mono mb-3 text-[11px] leading-[1.4] text-[var(--gi-text-secondary)]">{t('Stream')} / {event.entityName}</div>
        <h1 data-reader-block={block('title')} className="mb-3 text-[28px] font-bold leading-[1.2] tracking-[-.02em]">{event.content.title}</h1>
        <div data-reader-block={block('metadata')} className="mb-6 text-[11px] leading-[1.4] text-[var(--gi-text-secondary)]">
          {t('Observed {date} · Publication date {publicationDate}', { date: signal?.observedAt?.value ?? t('unknown'), publicationDate: signal?.publishedAt?.value ?? t('unknown') })}
          {adaptive && event.sourceUrl && <a className="mt-2 flex w-fit items-center gap-1" href={event.sourceUrl} target="_blank" rel="noreferrer">
            {t('Open original source')} <ExternalLink size={12} aria-hidden="true" />
          </a>}
        </div>
        <div className="mb-6 h-px bg-[var(--gi-border-default)]" />
        <div ref={bodyRef} className="relative">
          <AnnotationToolbar containerRef={bodyRef} />
          <div className="space-y-4">
            {event.content.body.map((section, index) => adaptive && index === 0 ? (
              <div key={index} className="gi-replay-prose" data-reader-block={block('body-0')} lang="en" data-source-excerpt><ReaderExcerpt text={section.text} title={event.content.title} /></div>
            ) : section.type === 'heading' ? (
              <h2 key={index} data-reader-block={block(`body-${index}`)} className="pt-2 text-[20px] font-semibold leading-[1.3]">{section.text}</h2>
            ) : section.type === 'subheading' ? (
              <h3 key={index} data-reader-block={block(`body-${index}`)} className="pt-1 text-[15px] font-semibold leading-[1.3]">{section.text}</h3>
            ) : (
              <p key={index} data-reader-block={block(`body-${index}`)} className="text-[15px] font-normal leading-[1.65]" lang={index === 0 ? 'en' : undefined} data-source-excerpt={index === 0 || undefined}>{index === 0 ? section.text : t(section.text)}</p>
            ))}
          </div>
        </div>
      </article>
      {contextVisible && <ReaderContextRail width={contextWidth} />}
    </main>
  )
}
