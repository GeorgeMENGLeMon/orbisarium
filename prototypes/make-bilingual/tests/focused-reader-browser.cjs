const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium, expect } = require('@playwright/test')

const base = new URL(process.argv[2] ?? 'http://127.0.0.1:5210/')
const output = process.argv[3]
if (base.hostname !== '127.0.0.1' || !output) throw new Error('Specify a loopback preview and artifact directory')
const adaptive = process.argv.includes('--adaptive')
const url = (focused) => new URL(focused ? '?demo=arrival&reading=' + (adaptive ? 'adaptive' : 'focused') : '?demo=arrival', base)
const y = locator => locator.evaluate(el => el.scrollTop)
const setY = (locator, pos) => locator.evaluate((el, pos) => { el.scrollTop = pos; return el.scrollTop }, pos)
const active = locator => locator.evaluate(el => document.activeElement === el)
const geometry = locator => locator.evaluate(el => ({ width: el.clientWidth, height: el.clientHeight, total: el.scrollHeight }))
const shortTitle = 'How Claude is uplifting biomolecular modeling'

async function main() {
  fs.mkdirSync(output, { recursive: true })
  const browser = await chromium.launch({ channel: 'chrome' })
  const api = [], errors = [], mobile = []
  const open = async (options, focused) => {
    const page = await browser.newPage(options)
    await page.route('**/*', route => {
      const u = new URL(route.request().url())
      if (u.pathname.includes('/api/')) api.push(u.pathname)
      return u.origin === base.origin && route.request().method() === 'GET' ? route.continue() : route.abort()
    })
    page.on('pageerror', error => errors.push(error.message))
    await page.goto(url(focused).href)
    return page
  }
  const snap = (page, file) => page.screenshot({ path: path.join(output, file), animations: 'disabled' })
  try {
    for (const width of [320, 390]) {
      const options = { viewport: { width, height: 720 }, isMobile: true, hasTouch: true, reducedMotion: 'reduce' }
      const measurements = {}
      for (const focused of [false, true]) {
        const page = await open(options, focused)
        if (width === 320) await page.getByRole('button', { name: 'Switch interface to Chinese' }).click()
        const list = page.locator('[data-arrival-timeline]')
        const reader = page.locator('[data-arrival-reader]')
        const row = list.getByRole('button', { name: shortTitle })
        if (focused) await expect(reader).toHaveCount(0)
        await row.click()
        await expect(reader.locator('h1')).toHaveText(shortTitle)
        if (adaptive && focused) {
          await expect(reader.locator('h1')).toHaveCount(1)
          await expect(reader.locator('[data-reader-block="body-0"]')).not.toContainText('# ' + shortTitle)
          await expect(reader.locator('[data-reader-block="metadata"] a')).toHaveAttribute('href', /^https:\/\/www\.anthropic\.com\//)
        }
        // The replay packet only contains excerpts. This sample exists solely
        // in the browser test and carries no attributed source content.
        await reader.evaluate(el => {
          const sample = document.createElement('section')
          const title = document.createElement('h2')
          title.textContent = 'Reading layout test sample'
          sample.append(title)
          for (let i = 0; i < 14; i++) {
            const paragraph = document.createElement('p')
            paragraph.style.marginBlock = '1em'
            paragraph.textContent = 'Layout paragraph ' + (i + 1) + '. This synthetic passage measures available reading space, line wrapping, and how much text a single page-down reveals. It is not part of the source article.'
            sample.append(paragraph)
          }
          el.append(sample)
        })
        const area = await geometry(reader)
        assert.ok(area.total > area.height * 2)
        await reader.focus()
        await page.keyboard.press('PageDown')
        await expect.poll(() => y(reader)).toBeGreaterThan(area.height / 2)
        measurements[focused ? 'focused' : 'stacked'] = { ...area, pageDown: await y(reader) }
        await snap(page, width + (focused ? '-focused-long.png' : '-stacked-long.png'))
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
        await page.close()
      }
      assert.ok(measurements.focused.width > measurements.stacked.width)
      assert.ok(measurements.focused.height > measurements.stacked.height * 1.5)

      const page = await open({ ...options, viewport: { width, height: 320 } }, true)
      if (width === 320) await page.getByRole('button', { name: 'Switch interface to Chinese' }).click()
      const list = page.locator('[data-arrival-timeline]')
      const reader = page.locator('[data-arrival-reader]')
      const trigger = page.getByRole('button', { name: width === 320 ? '模拟新动态' : 'Simulate arrival' })
      const notice = page.locator('[data-arrival-notice]')
      const back = page.getByRole('button', { name: width === 320 ? '返回动态' : 'Back to Stream' })
      const arrivalRows = list.locator('[data-arrival-id]')
      for (let i = 0; i < 4; i++) await trigger.click()
      await notice.focus()
      await page.keyboard.press('Enter')
      assert.equal(await arrivalRows.count(), 4)
      assert.equal(await reader.count(), 0, 'receiving and enqueuing must not open Reader')
      assert.equal(await list.evaluate(el => el.getAnimations({ subtree: true }).length), 0)
      await trigger.click()
      const pending = await notice.getAttribute('aria-label')
      const a = list.getByRole('button', { name: shortTitle })
      await a.focus()
      const streamScroll = await y(list)
      const offset = async () => (await a.boundingBox()).y - (await list.boundingBox()).y
      const before = await offset()
      await page.keyboard.press('Enter')
      await expect(reader.locator('h1')).toHaveText(shortTitle)
      await expect(reader).toBeFocused()
      assert.equal(await y(reader), 0)
      const saved = await setY(reader, 55)
      assert.ok(saved > 0)
      await back.focus()
      await page.keyboard.press('Enter')
      await expect(a).toBeFocused()
      assert.equal(await y(list), streamScroll)
      const anchorError = (await offset()) - before
      assert.ok(Math.abs(anchorError) <= 1)
      assert.equal(await notice.getAttribute('aria-label'), pending, 'pending replay survives focused reading')
      await notice.click()
      await expect(arrivalRows).toHaveCount(5)
      await expect(reader).toHaveCount(0)
      const b = arrivalRows.first().getByRole('button')
      await b.focus()
      await page.keyboard.press('Space')
      await expect(reader.locator('h1')).not.toHaveText(shortTitle)
      await expect(reader).toBeFocused()
      assert.equal(await y(reader), 0)
      assert.match(await reader.innerText(), width === 320 ? /未核实.*未分析/ : /Not verified.*Not analyzed/)
      await back.click()
      await expect(b).toBeFocused()
      await expect(arrivalRows.getByLabel(width === 320 ? '未读' : 'Unread', { exact: true })).toHaveCount(4)
      await a.focus()
      await page.keyboard.press('Enter')
      assert.equal(await y(reader), saved)
      await back.click()
      await page.getByRole('button', { name: width === 320 ? '未读' : 'Unread', exact: true }).click()
      const nextUnread = arrivalRows.first().getByRole('button')
      const nextId = await arrivalRows.first().getAttribute('data-arrival-id')
      await nextUnread.focus()
      await page.keyboard.press('Enter')
      await back.click()
      await expect(list).toBeFocused()
      assert.equal(await list.locator(`[data-arrival-id="${nextId}"]`).count(), 0)
      await page.close()
      mobile.push({ width, ...measurements, anchorError, restoredReader: saved })
    }
    const desktop = await open({ viewport: { width: 1440, height: 960 } }, true)
    const aside = await desktop.locator('.gi-arrival-stream').boundingBox()
    const pane = await desktop.locator('[data-arrival-reader]').boundingBox()
    assert.ok(aside.x + aside.width <= pane.x)
    await expect(desktop.getByRole('button', { name: 'Back to Stream' })).toHaveCount(0)
    await snap(desktop, '1440-desktop.png')
    const medium = []
    if (adaptive) {
      for (const width of [600, 700, 800, 900, 1024]) {
        const page = await open({ viewport: { width, height: 820 }, colorScheme: 'dark' }, true)
        const reader = page.locator('[data-arrival-reader]')
        const row = page.getByRole('button', { name: shortTitle })
        if (width <= 900) {
          await expect(reader).toHaveCount(0)
          await row.focus()
          await page.keyboard.press('Enter')
          await expect(reader).toBeFocused()
        }
        await expect(reader.locator('h1')).toHaveText(shortTitle)
        const readerWidth = (await geometry(reader)).width
        assert.ok(readerWidth >= Math.min(width - 48, 540), 'Reader is too narrow at ' + width)
        assert.equal(await reader.locator('..').evaluate(el => getComputedStyle(el).backgroundColor), 'rgb(38, 38, 38)')
        assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true)
        await snap(page, width + '-adaptive-dark.png')
        if (width <= 900) {
          await page.getByRole('button', { name: 'Back to Stream' }).press('Enter')
          await expect(row).toBeFocused()
        }
        medium.push({ width, readerWidth })
        await page.close()
      }
    }
    assert.deepEqual(errors, [])
    assert.deepEqual(api, [])
    const result = { mobile, medium, desktopSplit: true, syntheticLongLayoutTest: true, errors, api }
    fs.writeFileSync(path.join(output, 'metrics.json'), JSON.stringify(result, null, 2))
    console.log(JSON.stringify(result))
  } finally { await browser.close() }
}
main().catch(error => { console.error(error); process.exitCode = 1 })
