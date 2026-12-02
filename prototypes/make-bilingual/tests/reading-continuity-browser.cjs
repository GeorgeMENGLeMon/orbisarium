const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const { chromium } = require('@playwright/test')

const url = new URL('?demo=arrival', process.argv[2] ?? 'http://127.0.0.1:5208/')
if (url.hostname !== '127.0.0.1') throw new Error('Local replay only')
const output = process.argv[3]
if (!output) throw new Error('Supply a local artifact directory')
const baseline = process.argv.includes('--baseline')
const scenarios = [
  { name: 'desktop', viewport: { width: 1440, height: 320 } },
  { name: 'mobile-zh', viewport: { width: 320, height: 650 }, isMobile: true, hasTouch: true },
  { name: 'mobile-zh-reduced', viewport: { width: 320, height: 650 }, isMobile: true, hasTouch: true, reducedMotion: 'reduce' },
]

const scroll = locator => locator.evaluate(el => el.scrollTop)
const setScroll = (locator, y) => locator.evaluate((el, y) => { el.scrollTop = y; return el.scrollTop }, y)
const frame = page => page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
const round = value => Math.round(value * 100) / 100

async function loadUnreservedImage(page, container) {
  await container.evaluate(el => {
    const image = document.createElement('img')
    image.dataset.testLateImage = ''
    image.alt = ''
    image.style.cssText = 'display:block;width:1px;height:0'
    el.prepend(image)
  })
  await frame(page)
  await container.locator('[data-test-late-image]').evaluate(async image => {
    image.src = 'data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7'
    await image.decode()
    image.style.height = '64px'
  })
  await frame(page)
}

function findVisibleRow(list) {
  return list.evaluate(el => {
    const bounds = el.getBoundingClientRect()
    const rows = [...el.querySelectorAll('button')]
    const row = rows.find(row => {
      const rect = row.getBoundingClientRect()
      return rect.bottom > bounds.top + 26 && rect.top < bounds.bottom
    })
    if (!row) throw new Error('No visible row')
    return { label: row.textContent, y: row.getBoundingClientRect().top - bounds.top }
  })
}

function offset(list, label) {
  return list.evaluate((el, label) => {
    const row = [...el.querySelectorAll('button')].find(row => row.textContent === label)
    if (!row) throw new Error('Anchor row missing')
    return row.getBoundingClientRect().top - el.getBoundingClientRect().top
  }, label)
}

async function checkScenario(browser, scenario, requestErrors, pageErrors) {
  const { name, ...options } = scenario
  const page = await browser.newPage({ timezoneId: 'Asia/Shanghai', ...options })
  await page.route('**/*', route => {
    const request = new URL(route.request().url())
    if (request.pathname.startsWith('/api/')) requestErrors.push(request.pathname)
    return request.origin === url.origin && !request.pathname.startsWith('/api/') ? route.continue() : route.abort()
  })
  page.on('pageerror', error => pageErrors.push(error.message))
  try {
    await page.goto(url.href)
    const zh = options.isMobile
    if (zh) await page.getByRole('button', { name: 'Switch interface to Chinese' }).click()
    const trigger = page.getByRole('button', { name: zh ? '模拟新动态' : 'Simulate arrival', exact: true })
    const list = page.locator('[data-arrival-timeline]')
    const article = page.locator('main article')
    const title = () => article.locator('h1').innerText()
    const notice = page.locator('[data-arrival-notice]')
    const rows = list.locator('[data-arrival-id]')
    const receive = n => trigger.evaluate((el, count) => { for (let i = 0; i < count; i++) el.click() }, n)
    const reveal = async key => {
      await notice.focus()
      await page.keyboard.press(key)
      assert.equal(await notice.evaluate(el => document.activeElement === el), true, 'keep keyboard focus on the notice')
    }
    const finish = () => list.evaluate(el => Promise.allSettled(el.getAnimations({ subtree: true }).map(a => a.finished)))
    const home = await title()
    const originalPosition = await setScroll(article, 85)
    assert.ok(originalPosition > 0, 'exercise a genuinely scrolled Reader')

    await receive(2)
    assert.equal(await rows.count(), 0)
    await reveal('Enter')
    if (options.reducedMotion === 'reduce') {
      assert.equal(await list.evaluate(el => el.getAnimations({ subtree: true }).length), 0)
    }
    await finish()
    assert.equal(await rows.count(), 2)
    assert.equal(await scroll(list), 0, 'new rows are visible from the top')
    const firstBox = await rows.first().boundingBox()
    const listBox = await list.boundingBox()
    assert.ok(firstBox.y + firstBox.height <= listBox.y + listBox.height)
    const batches = []
    for (const count of [2, 1]) {
      const scrolled = await setScroll(list, 120)
      assert.ok(scrolled > 10, 'exercise a genuinely scrolled Stream')
      const anchor = await findVisibleRow(list)
      await receive(count)
      assert.equal(await offset(list, anchor.label), anchor.y, 'pending does not affect list')
      await reveal('Space')
      const firstFrameError = round(await offset(list, anchor.label) - anchor.y)
      await finish()
      const settledError = round(await offset(list, anchor.label) - anchor.y)
      batches.push({ count, scrollBefore: scrolled, scrollAfter: await scroll(list), firstFrameError, settledError })
      assert.equal(await title(), home)
      assert.equal(await scroll(article), originalPosition)
    }
    assert.equal(await rows.count(), 5)
    assert.equal(await rows.getByLabel(zh ? '未读' : 'Unread', { exact: true }).count(), 5)
    await page.screenshot({ path: path.join(output, name + '-anchored.png'), animations: 'disabled' })

    await rows.first().getByRole('button').focus()
    await page.keyboard.press('Enter')
    assert.notEqual(await title(), home)
    assert.equal(await scroll(article), 0, 'first open of B starts at the top')
    assert.equal(await rows.getByLabel(zh ? '未读' : 'Unread', { exact: true }).count(), 4)
    const original = list.getByRole('button', { name: new RegExp(home) })
    await original.evaluate(el => {
      el.addEventListener('click', () => requestAnimationFrame(() => {
        window.readerFirstFrame = document.querySelector('main article').scrollTop
      }), { once: true })
    })
    await original.focus()
    await page.keyboard.press('Enter')
    const returned = await scroll(article)
    await page.waitForFunction(() => typeof window.readerFirstFrame === 'number')
    const firstFrame = await page.evaluate(() => window.readerFirstFrame)
    assert.equal(await title(), home)
    assert.equal(await original.evaluate(el => document.activeElement === el), true)
    const retained = await setScroll(article, originalPosition)
    const navPosition = await setScroll(list, 135)
    const navAnchor = await findVisibleRow(list)
    const nav = page.locator('nav').first()
    await nav.getByRole('button', { name: zh ? '资料库' : 'Library', exact: true }).click()
    const back = nav.getByRole('button', { name: zh ? '动态' : 'Stream', exact: true })
    await back.focus()
    await page.keyboard.press('Enter')
    assert.equal(await title(), home)
    assert.equal(await back.evaluate(el => document.activeElement === el), true)
    assert.equal(await list.locator('[aria-current=true]').count(), 1)
    assert.equal(await rows.getByLabel(zh ? '未读' : 'Unread', { exact: true }).count(), 4)
    const navError = round(await offset(list, navAnchor.label) - navAnchor.y)
    const readerNavError = round(await scroll(article) - retained)
    await page.screenshot({ path: path.join(output, name + '-returned.png'), animations: 'disabled' })

    await setScroll(article, originalPosition)
    await page.keyboard.press(']')
    await frame(page)
    const readerPaneError = round(await scroll(article) - originalPosition)
    await page.keyboard.press(']')
    await frame(page)

    // A deliberately late, local image above the visible row. Real fixture logos have fixed bounds.
    await setScroll(list, 205)
    await frame(page)
    const resizeAnchor = await findVisibleRow(list)
    await loadUnreservedImage(page, rows.first().locator(':scope > div'))
    const imageError = round(await offset(list, resizeAnchor.label) - resizeAnchor.y)
    const titleOffset = () => article.evaluate(el => el.querySelector('h1').getBoundingClientRect().top - el.getBoundingClientRect().top)
    const yBeforeImage = await titleOffset()
    await loadUnreservedImage(page, article)
    const readerImageError = round(await titleOffset() - yBeforeImage)

    let keyboard = null
    if (!baseline) {
      await setScroll(list, 100)
      await setScroll(article, 0)
      const streamPosition = await scroll(list)
      await article.focus()
      await page.keyboard.press('End')
      await page.waitForFunction(() => {
        const el = document.querySelector('main article')
        return el.scrollTop > 0 && el.scrollHeight - el.clientHeight === Math.round(el.scrollTop)
      })
      assert.equal(await scroll(list), streamPosition, 'Reader keyboard scroll must not move Stream')
      const readerPosition = await scroll(article)
      await list.focus()
      await page.keyboard.press('Home')
      await page.waitForFunction(() => document.querySelector('[data-arrival-timeline]').scrollTop === 0)
      assert.equal(await scroll(article), readerPosition, 'Stream keyboard scroll must not move Reader')
      await list.hover()
      await page.mouse.wheel(0, 48)
      await page.waitForFunction(() => document.querySelector('[data-arrival-timeline]').scrollTop >= 48)
      assert.equal(await scroll(article), readerPosition, 'Stream wheel must not move Reader')
      keyboard = { streamIndependent: true, readerIndependent: true, wheelIndependent: true }
    }
    return {
      name, viewport: options.viewport, batches, reader: { saved: originalPosition, returned, firstFrame, error: returned - originalPosition },
      navigation: { listScrollBefore: navPosition, anchorError: navError, readerError: readerNavError },
      layout: { streamImageError: imageError, readerImageError, readerPaneError }, keyboard,
    }
  } finally { await page.close() }
}

async function main() {
  fs.mkdirSync(output, { recursive: true })
  const browser = await chromium.launch({ channel: 'chrome', headless: true })
  const report = { url: url.href, baseline, scenarios: [], requestErrors: [], pageErrors: [] }
  try {
    for (const scenario of scenarios) report.scenarios.push(await checkScenario(browser, scenario, report.requestErrors, report.pageErrors))
    fs.writeFileSync(path.join(output, 'measurements.json'), JSON.stringify(report, null, 2) + '\n')
    console.log(JSON.stringify(report))
    assert.deepEqual(report.requestErrors, [])
    assert.deepEqual(report.pageErrors, [])
    if (!baseline) {
      for (const s of report.scenarios) {
        const errors = [...s.batches.flatMap(b => [b.firstFrameError, b.settledError]), s.reader.error, s.reader.firstFrame - s.reader.saved,
          s.navigation.anchorError, s.navigation.readerError, ...Object.values(s.layout)]
        assert.ok(errors.every(error => Math.abs(error) <= 1), s.name + ': ' + JSON.stringify(errors))
      }
    }
  } finally { await browser.close() }
}

main().catch(error => { console.error(error); process.exitCode = 1 })
