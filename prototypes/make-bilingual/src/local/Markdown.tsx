import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { useI18n } from '../i18n/I18n'

export function SourceMarkdown({ text }: { text: string }) {
  const { t } = useI18n()
  return <div className="gi-local-markdown"><ReactMarkdown remarkPlugins={[remarkGfm]} skipHtml components={{
    a: ({ href, children }) => href && /^https?:\/\//i.test(href) ? <a href={href} target="_blank" rel="noreferrer">{children}</a> : <span>{children}</span>,
    img: ({ src, alt }) => src && /^https?:\/\//i.test(src) ? <a href={src} target="_blank" rel="noreferrer">{alt || t('Image')}</a> : <span>{alt}</span>,
  }}>{text}</ReactMarkdown></div>
}
