const out = document.querySelector('#result'), sleep = ms => new Promise(r => setTimeout(r, ms)), $ = s => document.querySelector(s), solved = p => ({ meta: { poi_city: p.city, num_scheduled_pois: 0 }, preferences: { city: p.city }, day_plans: [], skipped: [] });
let agent, merge, hold = false, plans = [], checks = [], errors = [];
window.addEventListener('error', event => errors.push(event.message));
const json = x => new Response(JSON.stringify(x), { headers: { 'content-type': 'application/json' } });
const nativeFetch = fetch;
window.fetch = async (u, o = {}) => {
    const path = new URL(u, location.href).pathname;
    if (!path.startsWith('/api/'))
        return nativeFetch(u, o);
    const b = JSON.parse(o.body || '{}');
    if (path === '/api/agent')
        return new Promise(r => agent = (label) => { r(json({ changed: true, preview: true, impact: ['Change days'], reply: label, plan: { ...b.plan, days: 5 }, itinerary: solved(b.plan) })); });
    if (path === '/api/plans/merge') {
        const v = json({ plan: { ...b.theirs, days: b.mine.days }, conflicts: [] });
        if (hold) {
            hold = false;
            return new Promise(r => merge = () => { merge = null; r(v); });
        }
        return v;
    }
    if (path === '/api/itinerary') {
        plans.push(b);
        return json(solved(b));
    }
    return json(path.includes('photo') ? {} : { places: [], routes: [] });
};
async function wait(f, label) { for (let i = 0; i < 200; i++) {
    if (f())
        return;
    await sleep(25);
} throw Error(label + ' ' + errors.join(' ')); }
async function click(f, label) { await wait(() => f() && !f().disabled, label); f().click(); await sleep(50); }
const btn = t => Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === t);
async function choose(city) { await click(() => $('.seg-where'), 'where'); for (const t of (city === 'Paris' ? ['Europe', 'France', 'Paris'] : ['Asia', 'Japan', 'Tokyo']))
    await click(() => Array.from(document.querySelectorAll('.where-col button')).find(b => b.textContent.startsWith(t)), t); }
const go = () => click(() => $('.search-go'), 'plan');
async function ask() { agent = null; if ($('.assistant-open'))
    await click(() => $('.assistant-open'), 'open'); await click(() => $('.assistant-suggestions button'), 'prompt'); await wait(() => agent, 'agent'); }
async function preview() { await ask(); agent('Preview'); await wait(() => btn('Use this plan'), 'preview'); }
async function alter() { await go(); await wait(() => !$('.search-go').disabled, 'solved'); }
async function run() {
    await choose('Tokyo');
    await go();
    await ask();
    const oldTokyo = agent;
    await choose('Paris');
    await go();
    await ask();
    const parisAgent = agent;
    oldTokyo('old Tokyo');
    await sleep(80);
    if (!$('.assistant-thinking') || document.body.innerText.includes('old Tokyo'))
        throw Error('old reply disturbed Paris');
    parisAgent('Paris reply');
    await wait(() => btn('Use this plan'), 'Paris response');
    checks.push('late reply / new request');
    await alter();
    hold = true;
    await click(() => btn('Use this plan'), 'use');
    await wait(() => merge, 'merge pending');
    await click(() => btn('Busy'), 'pace');
    await wait(() => plans.at(-1).overrides.daily_intensity_cap === 6, 'pace edit');
    merge();
    await wait(() => plans.at(-1).days === 5 && plans.at(-1).overrides.daily_intensity_cap === 6, 'both edits');
    checks.push('edit during merge');
    await choose('Tokyo');
    await go();
    await preview();
    await alter();
    hold = true;
    await click(() => btn('Use this plan'), 'use2');
    await wait(() => merge, 'merge2');
    await choose('Paris');
    await go();
    let n = plans.length;
    merge();
    await sleep(120);
    if (plans.length !== n || !$('.seg-where').textContent.includes('Paris'))
        throw Error('late merge disturbed Paris');
    checks.push('city switch during merge');
}
await import('../src/main.tsx');
(async () => { try {
    await run();
    out.textContent = 'PASS ' + checks.join(' | ');
}
catch (e) {
    out.textContent = 'FAIL ' + checks.join(' | ') + ' ' + e.message;
} document.title = out.textContent; })();
