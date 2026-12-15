// Run from the repository root with Chrome and playwright-core on NODE_PATH.
// The browser uses the production UI and a separate FastAPI TestClient process.
// Never forward a model request or a save to the user's running services.
const { chromium } = require('playwright-core');
const assert = require('node:assert/strict');
const { execFileSync } = require('node:child_process');
const base = 'http://127.0.0.1:4173';
const python = String.raw`
import json, sys
from fastapi.testclient import TestClient
from tests.test_agent import app, settings, gateway, ScriptedModel, tools, call, answer
settings.mapbox_token = settings.anthropic_api_key = settings.google_places_api_key = None
settings.llm_gateway_url = settings.llm_gateway_key = None
path = sys.argv[1]
if path == '/api/agent':
    settings.llm_gateway_url = 'http://gateway.test/v1'
    settings.llm_gateway_key = 'sk-gw-test'
    gateway.chat = ScriptedModel([
        tools(call('update_trip', {'day_start': '10:00'})),
        answer('建议调整出门时间。'),
    ])
result = TestClient(app).post(path, json=json.load(sys.stdin))
result.raise_for_status()
print(json.dumps(result.json()))
`;

async function check(browser, width) {
  const page = await browser.newPage({ viewport: { width, height: 900 }, serviceWorkers: 'block' });
  const errors = [], inputs = [], unexpected = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route('**/*', async route => {
    const req = route.request();
    const { origin, pathname } = new URL(req.url());
    if (origin !== base) return route.abort();
    if (!pathname.startsWith('/api/')) return route.continue();
    if (pathname === '/api/agent' || pathname === '/api/itinerary') {
      const body = req.postDataJSON();
      if (pathname === '/api/agent') inputs.push(body.plan);
      const output = execFileSync('.venv/bin/python', ['-B', '-c', python, pathname], {
        cwd: 'backend', input: JSON.stringify(body), encoding: 'utf8', timeout: 30000,
        env: { ...process.env, LOKY_MAX_CPU_COUNT: '1' },
      });
      const data = JSON.parse(output);
      if (pathname === '/api/agent' && inputs.length === 3) {
        // A legacy service supplied a change but did not explicitly grant a save.
        delete data.auto_apply;
        data.preview = false;
        data.impact = [];
      }
      return route.fulfill({ json: data });
    }
    if (req.method() !== 'GET') unexpected.push(pathname);
    return route.fulfill({ json: { routes: [], places: [] } });
  });
  const button = name => page.getByRole('button', { name, exact: true }).last();
  const state = () => page.locator('section.day').evaluateAll(days =>
    days.map(day => Array.from(day.querySelectorAll('.stop-time, .stop-name'), n => n.textContent)));
  async function ask(text) {
    await page.getByLabel('Message to the trip assistant').fill(text);
    const [response] = await Promise.all([
      page.waitForResponse(r => r.url() === base + '/api/agent'), button('Send').click(),
    ]);
    const result = await response.json();
    await page.getByText(result.reply.split('\n')[0], {exact:false}).last().waitFor();
    return result;
  }
  await page.goto(base, {waitUntil:'domcontentloaded'});
  await page.getByText('Tokyo', {exact:true}).first().click();
  await button('Plan trip').click();
  await page.locator('.assistant-open').click();
  const original = await state();
  assert.equal(original.length, 3);
  const first = await ask('浅草寺第一天上午10点的门票还有吗？');
  assert.equal(first.steps[0].code, 'read_only_turn');
  assert.equal(first.changed, false);
  assert.equal(first.preview, false);
  assert.equal(first.auto_apply, false);
  assert.equal(await button('Use this plan').count(), 0);
  assert.equal(await button('Undo this change').count(), 0);
  assert.deepEqual(await state(), original);
  const proposed = await ask('早上有点赶');
  assert.equal(proposed.preview, true);
  assert.ok(proposed.impact.some(line => line.includes("09:00 → 10:00")));
  assert.equal(proposed.auto_apply, false);
  assert.deepEqual(inputs[1], inputs[0]);
  await button('Keep the current plan').click();
  assert.deepEqual(await state(), original);
  await ask('节奏有点紧');
  await button('Use this plan').waitFor();
  assert.deepEqual(inputs[2], inputs[0]);
  assert.deepEqual(await state(), original);
  await button('Use this plan').click();
  await button('Undo this change').waitFor();
  assert.notDeepEqual(await state(), original);
  await button('Undo this change').click();
  await page.getByText('Change undone.', {exact:true}).waitFor();
  assert.deepEqual(await state(), original);
  assert.deepEqual(unexpected, []);
  assert.deepEqual(errors, []);
  console.log('PASS', width, 'query rollback, draft dismissal, missing grant, confirmation, undo');
  await page.close();
}
(async () => {
  const browser = await chromium.launch({ channel:'chrome', headless:true });
  try { for (const width of [1366, 390]) await check(browser, width); }
  finally { await browser.close(); }
})().catch(error => { console.error(error.message.slice(0, 500)); process.exitCode = 1; });
