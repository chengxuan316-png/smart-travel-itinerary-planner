// Shared-trip race checks: late saves and polls after a city change, a merge
// that fails or is overtaken by an edit, and which save carries the
// assistant's trace. The page is real; the API is faked here, with responses
// held back on demand to force each interleaving.
//
// npm run dev, then open /tests/sharing-races.html. Each case runs in a fresh
// page load (the app keeps state in module scope), results collect in
// sessionStorage, and the last load shows them all.

const CASES = ['late-save', 'late-poll', 'merge-fails', 'edit-during-rebase', 'trace-manual', 'trace-assistant'];
const TRACE = '00-11111111111111111111111111111111-2222222222222222-01';

const out = document.querySelector('#result');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const $ = (s) => document.querySelector(s);
const json = (x, status = 200) =>
  new Response(JSON.stringify(x), { status, headers: { 'content-type': 'application/json' } });
const solved = (p) => ({ meta: { poi_city: p.city, num_scheduled_pois: 0 }, preferences: { city: p.city }, day_plans: [], skipped: [] });

// ------------------------------------------------------------------ fake API

const api = {
  trips: 0,
  plans: [],    // every /api/itinerary request body
  puts: [],     // {trip, body, traceparent}
  polls: [],    // {trip}
  merges: [],   // request bodies
  hold: {},     // name -> true: the next such call waits for release[name]
  release: {},  // name -> function(response?) once a held call is waiting
  mergeFails: false,
};

function holdable(name, respond) {
  if (!api.hold[name]) return respond();
  api.hold[name] = false;
  return new Promise((resolve) => {
    api.release[name] = (override) => {
      api.release[name] = null;
      resolve(override ? json(override) : respond());
    };
  });
}

/** The server's three-way merge, field by field: whatever `mine` changed from `base` wins. */
function threeWay(base, mine, theirs) {
  const merged = { ...theirs };
  for (const key of Object.keys(mine)) {
    if (JSON.stringify(mine[key]) !== JSON.stringify(base[key])) merged[key] = mine[key];
  }
  return merged;
}

const nativeFetch = window.fetch;
window.fetch = async (url, init = {}) => {
  const path = new URL(url, location.href).pathname;
  if (!path.startsWith('/api/')) return nativeFetch(url, init);
  const method = init.method || 'GET';
  const body = JSON.parse(init.body || '{}');
  const traceparent = (init.headers || {}).traceparent || null;

  if (path === '/api/itinerary') {
    api.plans.push(body);
    return json(solved(body));
  }
  if (path === '/api/trips' && method === 'POST') {
    const id = 'T' + ++api.trips;
    return json({ trip_id: id, edit_key: 'k' + id, view_key: 'v' + id, version: 1 });
  }
  const trip = path.match(/^\/api\/trips\/([^/]+)$/)?.[1];
  if (trip && method === 'PUT') {
    api.puts.push({ trip, body, traceparent });
    return holdable('put', () =>
      json({ version: body.base_version + 1, plan: body.plan, merged: false, theirs: [], conflicts: [] }));
  }
  if (trip && method === 'GET') {
    api.polls.push({ trip });
    const since = Number(new URL(url, location.href).searchParams.get('since') || 1);
    return holdable('poll', () => json({ version: since, plan: {}, changes: [], role: 'edit', view_key: 'v' }));
  }
  if (path === '/api/plans/merge') {
    api.merges.push(body);
    if (api.mergeFails) return json({ detail: 'merge is down' }, 503);
    return holdable('merge', () => json({ plan: threeWay(body.base, body.mine, body.theirs), conflicts: [] }));
  }
  if (path === '/api/agent') {
    return json({
      changed: true, preview: false, impact: ['Five days'], reply: 'Done', steps: [],
      stop_reason: 'answered', model: 'fake', gateway_request_ids: [],
      plan: { ...body.plan, days: 5 }, itinerary: solved(body.plan), traceparent: TRACE, trace_id: TRACE.split('-')[1],
    });
  }
  return json(path.includes('photo') ? {} : { places: [], routes: [] });
};

// --------------------------------------------------------------- page driver

const errors = [];
window.addEventListener('error', (event) => errors.push(event.message));

async function wait(test, label, ms = 6000) {
  for (let t = 0; t < ms; t += 25) {
    if (test()) return;
    await sleep(25);
  }
  throw Error(`timed out waiting for ${label} ${errors.join(' ')}`);
}
async function click(find, label) {
  await wait(() => find() && !find().disabled, label);
  find().click();
  await sleep(50);
}
const button = (text) => Array.from(document.querySelectorAll('button')).find((b) => b.textContent.trim() === text);

async function choose(city) {
  await click(() => $('.seg-where'), 'where');
  for (const step of city === 'Paris' ? ['Europe', 'France', 'Paris'] : ['Asia', 'Japan', 'Tokyo']) {
    await click(() => Array.from(document.querySelectorAll('.where-col button')).find((b) => b.textContent.startsWith(step)), step);
  }
}
async function planTrip(city) {
  await choose(city);
  const before = api.plans.length;
  await click(() => $('.search-go'), 'plan');
  await wait(() => api.plans.length > before && api.plans.at(-1).city.includes(city), `${city} planned`);
  await sleep(100);
}
/** An edit: a planning control, which re-plans and (when shared) saves. */
async function edit(label) {
  const before = api.plans.length;
  await click(() => button(label), label);
  await wait(() => api.plans.length > before, `re-plan after ${label}`);
}
async function share() {
  const trips = api.trips;
  await click(() => button('Share this trip'), 'share');
  await wait(() => api.trips > trips, 'trip created');
  await sleep(100);
}
async function ask() {
  if ($('.assistant-open')) await click(() => $('.assistant-open'), 'open assistant');
  await click(() => $('.assistant-suggestions button'), 'suggested prompt');
}
const lastPut = () => api.puts.at(-1);

// --------------------------------------------------------------------- cases

const run = {
  // Bug 1: a save sent for Tokyo comes back after the switch to Paris.
  async 'late-save'() {
    await planTrip('Tokyo');
    await share();
    api.hold.put = true;
    await edit('Busy');
    await wait(() => api.puts.length === 1 && api.release.put, 'Tokyo save in flight');
    await planTrip('Paris');
    api.release.put();
    await sleep(300);
    await edit('Chill');
    await sleep(1200); // past the save debounce
    const strays = api.puts.slice(1);
    if (strays.length) throw Error(`Paris edit saved to ${strays[0].trip} (city ${strays[0].body.plan.city})`);
  },

  // Bug 1: a poll for Tokyo comes back after Paris became a shared trip of its own.
  async 'late-poll'() {
    await planTrip('Tokyo');
    await share();
    api.hold.poll = true;
    await wait(() => api.release.poll, 'Tokyo poll in flight', 6000);
    await planTrip('Paris');
    await share();
    const plans = api.plans.length;
    api.release.poll({ version: 5, plan: { ...api.plans[0], days: 7 }, changes: [{ author: 'Ana', changes: ['7 days'] }], role: 'edit', view_key: 'v' });
    await sleep(400);
    const adopted = api.plans.slice(plans).find((p) => p.city.includes('Tokyo'));
    if (adopted) throw Error('late Tokyo poll put the Tokyo plan on the Paris page');
    if (!$('.seg-where').textContent.includes('Paris')) throw Error('page no longer shows Paris');
  },

  // Bug 2: the save merged a teammate's edit, then carrying the newer local edit over fails.
  // Pace caps: Chill 3, Balanced 4, Busy 6. The latest pace picked must survive.
  async 'merge-fails'() {
    await planTrip('Tokyo');
    await share();
    api.hold.put = true;
    await edit('Busy');
    await wait(() => api.puts.length === 1 && api.release.put, 'save in flight');
    await edit('Chill');                        // edited again while it was in flight
    api.mergeFails = true;
    const sent = lastPut().body;
    api.release.put({ version: 3, merged: true, plan: { ...sent.plan, days: 4 }, conflicts: [],
      theirs: [{ version: 2, author: 'Ana', changes: ['4 days'] }] });
    await wait(() => api.puts.length === 2, 'next save');
    const next = lastPut().body;
    // On version 3 the server would take this draft as made on the latest plan and
    // drop Ana's 4 days. On version 1 it merges, as it would have here.
    if (next.base_version !== 1) throw Error(`next save claims version ${next.base_version} with a draft that never saw Ana's edit`);
    if (next.plan.overrides.daily_intensity_cap !== 3) throw Error('the newer edit was lost');
  },

  // Bug 2 (same place): an edit made while the draft is being carried over.
  async 'edit-during-rebase'() {
    await planTrip('Tokyo');
    await share();
    api.hold.put = true;
    await edit('Busy');
    await wait(() => api.puts.length === 1 && api.release.put, 'save in flight');
    await edit('Chill');
    api.hold.merge = true;
    const sent = lastPut().body;
    api.release.put({ version: 3, merged: true, plan: { ...sent.plan, days: 4 }, conflicts: [],
      theirs: [{ version: 2, author: 'Ana', changes: ['4 days'] }] });
    await wait(() => api.release.merge, 'carry-over merge in flight');
    await edit('Balanced');                     // edited during the merge
    api.release.merge();
    await wait(() => api.puts.length >= 2, 'next save');
    await sleep(1000);
    const next = lastPut().body;
    if (next.plan.days !== 4) throw Error("Ana's edit lost");
    if (next.plan.overrides.daily_intensity_cap !== 4) throw Error(`edit made during the merge lost (pace cap ${next.plan.overrides.daily_intensity_cap}, expected Balanced = 4)`);
    if (next.base_version !== 3) throw Error(`expected a save on version 3, got ${next.base_version}`);
  },

  // Bug 3: an edit made by hand must not be filed under the assistant's trace.
  async 'trace-manual'() {
    await planTrip('Tokyo');
    await ask();                                // applied, not shared yet: nothing saved
    await wait(() => document.body.innerText.includes('Done'), 'assistant reply');
    await share();
    await edit('Busy');
    await wait(() => api.puts.length === 1, 'manual save');
    if (lastPut().traceparent) throw Error('a save made by hand carried the assistant turn\'s traceparent');
  },

  // ...while the save that does carry the assistant's change keeps it, once.
  async 'trace-assistant'() {
    await planTrip('Tokyo');
    await share();
    await ask();
    await wait(() => api.puts.length === 1, "save of the assistant's change");
    if (lastPut().traceparent !== TRACE) throw Error(`assistant's save carried ${lastPut().traceparent}`);
    await edit('Busy');
    await wait(() => api.puts.length === 2, 'manual save');
    if (lastPut().traceparent) throw Error('the next, manual save carried the trace too');
  },
};

// -------------------------------------------------------------------- runner

const params = new URLSearchParams(location.search);
if (!params.get('case')) {
  sessionStorage.removeItem('sharing-races');
  location.search = '?case=' + CASES[0];
} else {
  const name = params.get('case');
  window.localStorage.setItem('itinerary-planner.author', 'Sean'); // sharing needs a name
  await import('../src/main.tsx');
  let result;
  try {
    await run[name]();
    result = `ok ${name}`;
  } catch (e) {
    result = `FAIL ${name}: ${e.message}`;
  }
  const results = [...JSON.parse(sessionStorage.getItem('sharing-races') || '[]'), result];
  sessionStorage.setItem('sharing-races', JSON.stringify(results));
  const next = CASES[CASES.indexOf(name) + 1];
  if (next) {
    location.search = '?case=' + next;
  } else {
    const failed = results.filter((r) => r.startsWith('FAIL'));
    out.textContent = (failed.length ? `FAIL ${failed.length}/${results.length}\n` : `PASS ${results.length}/${results.length}\n`) + results.join('\n');
    document.title = failed.length ? 'FAIL' : 'PASS';
  }
}
