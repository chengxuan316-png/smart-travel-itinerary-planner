// Run with playwright-core on NODE_PATH and Chrome installed. No model calls
// unless --live-agent or --live-missing is supplied. Both modes use live local planning and maps.
const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');
const missingOnly = process.argv.includes('--live-missing');
const live = missingOnly || process.argv.includes('--live-agent');
const width = process.argv.includes('--desktop') ? 1366 : 390;
const base = 'http://127.0.0.1:4173';

async function test(page) {
  page.setDefaultTimeout(30000);
  const errors = [];
  const calls = [];
  let turns = 0;
  page.on('pageerror', e => errors.push(e.name));
  page.on('response', res => {
    const {origin, pathname} = new URL(res.url());
    if (origin === base && pathname.startsWith('/api/') && !/photo/.test(pathname)) {
      calls.push([pathname, res.status()]);
    }
  });
  await page.route('**/api/agent', r => live && ++turns <= (missingOnly ? 1 : 2) ? r.continue() : r.abort());
  const click = name => page.getByRole('button', {name, exact:true}).last().click();
  const text = s => page.getByText(s, {exact:true}).last();
  const state = () => page.locator('section.day').evaluateAll(days =>
    days.map(day => Array.from(day.querySelectorAll('.stop-time, .stop-name'), n => n.textContent)));
  const ids = plan => plan.day_plans.map(day => day.stops.map(s => s.poi_id));
  async function post(path, button) {
    const [response] = await Promise.all([
      page.waitForResponse(r => r.url() === base + '/api/' + path, {timeout:120000}),
      click(button),
    ]);
    assert.ok(response.ok(), path + ' HTTP ' + response.status());
    return response.json();
  }

  await page.goto(base, {waitUntil:'domcontentloaded'});
  await page.getByText('Tokyo', {exact:true}).first().click();
  if (live) {
    const length = page.locator('.seg-days').first();
    await length.click();
    await click('One day more');
    await length.click();
  }
  const original = await post('itinerary', 'Plan trip');
  await page.locator('.assistant-open').click();
  const baseline = await state();
  assert.equal(baseline.length, live ? 4 : 3);

  if (live) {
    async function ask(message) {
      await page.getByLabel('Message to the trip assistant').fill(message);
      const result = await post('agent', 'Send');
      console.log(result.reply.slice(0, 220), result.steps.map(s => s.code || s.tool), result.rounds);
      assert.deepEqual(await state(), baseline);
      assert.deepEqual(result.plan.bookings, []);
      return result;
    }
    assert.ok(!original.day_plans.some(d => d.stops.some(s => /ghibli/i.test(s.name))));
    const missing = await ask('请把吉卜力美术馆移到第四天上午。');
    assert.ok(!missing.changed && !missing.preview);
    assert.match(missing.reply, /添加|加入|加进|新增/);
    assert.match(missing.reply, /[？?]/);
    if (missingOnly) {
      assert.deepEqual(errors, []);
      console.log({width, turns, calls});
      return;
    }
    const stop = original.day_plans[0].stops.find(s => !s.booked);
    const move = await ask('不用添加吉卜力。现在只把第一天的 ' + stop.name + ' 移到第二天，不要固定时间。');
    assert.ok(move.changed && move.preview);
    assert.ok(ids(move.itinerary)[1].includes(stop.poi_id));
    assert.doesNotMatch(move.reply, /已(?:经)?移到/);
  } else {
    await text('Budget & preferences').click();
    await page.locator('[name=adults]').fill('2');
    await page.locator('[name=food_daily]').fill('2500');
    const quote = await post('budget', 'Calculate budget');
    assert.ok(quote.subtotal >= 15000);
    await page.locator('.extra-total').waitFor();
    await text('Budget & preferences').click();
    for (const discard of [true, false]) {
      await text('Dates & rainy days').click();
      await checkCalendar('', false);
      await page.locator('[name=start]').fill(startDate());
      await page.locator('[name=rain][value="2"]').check();
      const proposal = await post('conditions', 'Preview changes');
      assert.ok(proposal.changed && proposal.preview && !proposal.rounds);
      await text('Keep the current plan').waitFor();
      assert.deepEqual(await state(), baseline);
      if (discard) {
        await click('Keep the current plan');
        await text('Kept the current plan.').waitFor();
        assert.deepEqual(await state(), baseline);
      }
    }
  }

  await click('Use this plan');
  await text('Used.').waitFor();
  if (live) {
    assert.notDeepEqual(await state(), baseline);
  } else {
    await text('Dates & rainy days').click();
    await checkCalendar(startDate(), true);
    await text('Dates & rainy days').click();
  }
  const beforeUndo = calls.length;
  await click('Undo this change');
  await text('Change undone.').waitFor();
  assert.ok(!calls.slice(beforeUndo).some(([path]) => path === '/api/itinerary'));
  assert.deepEqual(await state(), baseline);
  if (!live) {
    await text('Dates & rainy days').click();
    await checkCalendar('', false);
  }
  await page.locator('.mapboxgl-marker').first().waitFor({state:'attached'});
  assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
  assert.deepEqual(errors, []);
  console.log({width, turns, calls});

  async function checkCalendar(date, rainy) {
    assert.equal(await page.locator('[name=start]').inputValue(), date);
    assert.equal(await page.locator('[name=rain][value="2"]').isChecked(), rainy);
  }
}

function startDate() {
  return new Date(Date.now() + 7 * 86400000).toISOString().slice(0, 10);
}

(async () => {
  const browser = await chromium.launch({channel:'chrome', headless:true, args:['--enable-unsafe-swiftshader']});
  try {
    const page = await browser.newPage({viewport:{width,height:844}, isMobile:width<500, hasTouch:width<500});
    await test(page);
  } finally {
    await browser.close();
  }
})().catch(e => { console.error(e.message.slice(0, 300)); process.exitCode = 1; });
