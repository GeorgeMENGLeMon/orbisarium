import assert from 'node:assert/strict'
import { test } from 'node:test'
import messages from '../src/i18n/messages.json' with { type: 'json' }
import { initialLocale, persistLocale, translate, LOCALE_KEY } from '../src/i18n/locale.ts'

test('English is default, and invalid saved values do not become locales', () => {
  assert.equal(initialLocale(null), 'en')
  assert.equal(initialLocale({ getItem: () => 'fr' }), 'en')
  assert.equal(initialLocale({ getItem: () => 'zh' }), 'zh')
})

test('restricted browser storage does not break localization', () => {
  assert.equal(initialLocale({ getItem() { throw new Error('blocked') } }), 'en')
  assert.equal(persistLocale('zh', { setItem() { throw new Error('blocked') } }), false)
})

test('locale persistence writes only its own preference', () => {
  const calls: string[][] = []
  assert.equal(persistLocale('zh', { setItem: (key, value) => calls.push([key, value]) }), true)
  assert.deepEqual(calls, [[LOCALE_KEY, 'zh']])
})

test('translation changes interface labels, not unknown source or identity text', () => {
  assert.equal(translate('zh', 'Library'), '资料库')
  assert.equal(translate('en', 'Library'), 'Library')
  for (const original of ['Tri Dao', 'ReAct', 'https://example.org/paper?v=2', 'source_version_123', 'An unseen original quotation.']) {
    assert.equal(translate('zh', original), original)
    assert.equal(translate('en', original), original)
  }
})

test('interpolated counts and names retain their values in both languages', () => {
  assert.equal(translate('zh', '{count} saved annotations', { count: 3 }), '3 条批注')
  assert.equal(translate('en', '{count} saved annotations', { count: 3 }), '3 saved annotations')
  assert.equal(translate('zh', 'Open {name}', { name: 'ReAct' }), '打开 ReAct')
})

test('catalogue has nonempty translations and preserves all placeholders', () => {
  const slots = (s: string) => [...s.matchAll(/\{(\w+)\}/g)].map(x => x[1]).sort()
  for (const [key, value] of Object.entries(messages)) {
    assert.ok(value.trim(), key)
    assert.deepEqual(slots(value), slots(key), key)
  }
})
