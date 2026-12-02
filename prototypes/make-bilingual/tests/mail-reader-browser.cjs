const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium, expect } = require('@playwright/test')

const base = new URL(process.argv[2])
const output = process.argv[3]
if (base.hostname !== '127.0.0.1' || !output) throw new Error('Specify a loopback preview and artifact directory')

const scroll = (element, top) => element.evaluate((el, y) => {
  if (y !== undefined) el.scrollTop = y
  return el.scrollTop
}, top)

async function main() {
  fs.mkdirSync(output, { recursive: true })
  const browser = await chromium.launch({ channel: 'chrome' })
  const apiCalls = [], errors = []
  const open = async (width, height, colorScheme, query = '?reading=mail') => {
    const page = await browser.newPage({ viewport: { width, height }, colorScheme, reducedMotion: 'reduce' })
    page.on('pageerror', error => errors.push(error.message))
    await page.route('**/*', route => {
      const url = new URL(route.request().url())
      if (url.pathname.startsWith('/api/')) apiCalls.push(url.pathname)
      return url.origin === base.origin && route.request().method() === 'GET' ? route.continue() : route.abort()
    })
    await page.goto(new URL(query, base).href)
    return page
  }
  const snap = (page, file) => page.screenshot({ path: path.join(output, file) })
  const list = page => page.locator('.gi-mail-list')
  const reader = page => page.getByRole('article', { name: 'Reader' })
  const noOverflow = async page => assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))

  try {
    const desktop = await open(1440, 900, 'dark')
    const rows = list(desktop).locator('[data-stream-item]')
    await expect(rows).toHaveCount(6)
    await expect(reader(desktop)).toHaveCount(0)
    assert.ok(await rows.first().locator('img').evaluate(image => image.complete && image.naturalWidth > 0))
    await expect(rows.first().locator('time')).toHaveAttribute('datetime', /^\d{4}-\d{2}-\d{2}/)
    await expect(rows.first().locator('.gi-mail-row-excerpt')).not.toBeEmpty()
    for (const excerpt of await rows.locator('.gi-mail-row-excerpt').allTextContents()) assert.doesNotMatch(excerpt, /^\s*#/)
    const history = desktop.getByRole('button', { name: 'Continue my research' })
    await history.click()
    await expect(list(desktop)).toContainText('No articles opened yet.')
    await desktop.getByRole('button', { name: 'Timeline', exact: true }).click()
    await rows.nth(1).click()
    const a = await reader(desktop).locator('h1').innerText()
    await expect(rows.nth(1)).toHaveAttribute('aria-current', 'true')
    await expect(rows.nth(1).locator('.gi-mail-unread')).toHaveCount(0)
    await expect(rows.nth(0).locator('.gi-mail-unread')).toHaveCount(1)
    await expect(reader(desktop).getByRole('link', { name: 'Open original source' })).toHaveAttribute('href', /^https:\/\//)
    await snap(desktop, '1440-dark-timeline.png')
    await rows.nth(3).focus()
    await desktop.keyboard.press('Enter')
    const b = await reader(desktop).locator('h1').innerText()
    assert.notEqual(a, b)
    await history.click()
    await expect(rows).toHaveCount(2)
    await expect(rows.first()).toHaveAccessibleName(b)
    await rows.getByText(a, { exact: true }).click()
    await expect(reader(desktop).locator('h1')).toHaveText(a)
    await expect(rows).toHaveCount(2)
    await snap(desktop, '1440-dark-continue.png')
    await noOverflow(desktop)
    await desktop.close()

    const unread = await open(700, 455, 'dark')
    await unread.getByRole('button', { name: 'Unread', exact: true }).click()
    const openedId = await list(unread).locator('[data-stream-item]').first().getAttribute('data-stream-item')
    await list(unread).locator('[data-stream-item]').first().click()
    await unread.getByRole('button', { name: 'Back to Stream' }).click()
    await expect(list(unread)).toBeFocused()
    await expect(list(unread).locator(`[data-stream-item="${openedId}"]`)).toHaveCount(0)
    await unread.getByRole('button', { name: 'Continue my research' }).click()
    await expect(list(unread).locator(`[data-stream-item="${openedId}"]`)).toHaveCount(1)
    await unread.close()

    for (const width of [320, 700, 900, 1024]) {
      const page = await open(width, 455, 'light')
      const stream = list(page)
      const items = stream.locator('[data-stream-item]')
      const row = items.nth(4)
      // Constrain this short excerpt to exercise real scroll restoration.
      const constraint = width <= 900 ? await page.addStyleTag({ content: '[data-arrival-reader] { max-height: 125px; }' }) : null
      await scroll(stream, 155)
      await row.focus()
      const before = await scroll(stream)
      assert.ok(before > 0)
      await page.keyboard.press('Enter')
      await expect(reader(page).locator('h1')).toBeVisible()
      if (width <= 900) {
        await expect(stream).toHaveCount(0)
        await expect(reader(page)).toBeFocused()
        const saved = await scroll(reader(page), 35)
        assert.ok(saved > 0)
        await page.getByRole('button', { name: 'Back to Stream' }).click()
        await expect(row).toBeFocused()
        assert.equal(await scroll(stream), before)
        await page.getByRole('button', { name: 'Continue my research' }).click()
        await items.first().click()
        await expect.poll(() => scroll(reader(page))).toBe(saved)
        if (width === 700) {
          // Use original height for the visual receipt.
          await constraint.evaluate(el => el.remove())
          await snap(page, '700-light-reader.png')
        }
        await page.getByRole('button', { name: 'Back to Stream' }).click()
        await expect(items.first()).toBeFocused()
        await page.getByRole('button', { name: 'Timeline', exact: true }).click()
        assert.equal(await scroll(stream), before)
      } else {
        await expect(stream).toBeVisible()
        await expect(row).toBeFocused()
        assert.equal(await scroll(stream), before)
      }
      await noOverflow(page)
      if (width === 320) {
        await page.getByRole('button', { name: 'Switch interface to Chinese' }).click()
        await expect(page.getByRole('button', { name: '继续我的研究' })).toBeVisible()
        await snap(page, '320-light-timeline-zh.png')
      }
      await page.close()
    }
    assert.deepEqual(apiCalls, [])
    assert.deepEqual(errors, [])
    console.log('Mail Reader: wide split, narrow return/focus, per-view anchors, article position, locales and no API verified.')
  } finally {
    await browser.close()
  }
}

main().catch(error => { console.error(error); process.exitCode = 1 })
