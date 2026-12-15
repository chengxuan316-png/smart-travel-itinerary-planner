import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import AddPlaceDialog from './components/AddPlaceDialog';
import AssistantPanel from './components/AssistantPanel';
import SharedTripBar from './components/SharedTripBar';
import type { Share, SyncNotice } from './components/SharedTripBar';
import { readAuthor, writeAuthor } from './data/author';
import type { ChatEntry } from './components/AssistantPanel';
import ExplorePanel from './components/ExplorePanel';
import { interestCounts, mapPlaces, shownPlaces } from './data/explore';
import FilterBar from './components/FilterBar';
import ItineraryPanel from './components/ItineraryPanel';
const MapView = lazy(() => import('./components/MapView'));
import SearchBar from './components/SearchBar';
import type { Trip } from './components/SearchBar';
import {
  ItineraryError,
  askAssistant, previewConditions, readDefaults,
  createTrip,
  mergePlans,
  openTrip,
  saveTrip,
  fetchCityPhoto,
  fetchItinerary,
  fetchPlaces,
  fetchRoutes,
} from './api/itineraryClient';
import RoutePanel from './components/RoutePanel';
import GuideImportDialog from './components/GuideImportDialog';
import PlacePhoto from './components/PlacePhoto';
import { FEATURED, placeFromQuery, placeQuery } from './data/locations';
import type { Place } from './data/locations';
import type {
  Choices,
  Companion,
  DayEdit,
  DayRoute,
  Stop,
  ItineraryResponse,
  PlaceSummary,
  PlanRequest,
} from './types/itinerary';
import {
  DEFAULT_CHOICES,
  DEFAULT_CONTROLS,
  INTERESTS,
  choicesFromRequest,
  controlsFromRequest,
  controlsRequest,
  toOverrides,
} from './types/itinerary';
import type { PlanControls } from './types/itinerary';

/** Merge a rearranged day into the edits, keeping earlier pins on that day. */
function withEdit(edits: DayEdit[], dayIndex: number, order: string[], placed: string): DayEdit[] {
  const existing = edits.find((edit) => edit.day_index === dayIndex);
  const pinned = Array.from(new Set([...(existing?.pinned ?? []), placed]));
  const updated: DayEdit = { day_index: dayIndex, order, pinned };
  return existing
    ? edits.map((edit) => (edit.day_index === dayIndex ? updated : edit))
    : [...edits, updated];
}

function withoutPin(edits: DayEdit[], dayIndex: number | null, poiId: string): DayEdit[] {
  return edits
    .map((edit) =>
      dayIndex === null || edit.day_index === dayIndex
        ? { ...edit, pinned: edit.pinned.filter((id) => id !== poiId) }
        : edit,
    )
    .filter((edit) => edit.pinned.length > 0);
}

/** Stop sending pins the planner had to release. */
function withoutReleased(edits: DayEdit[], response: ItineraryResponse): DayEdit[] {
  return response.day_plans.reduce(
    (pruned, day) =>
      day.released_pins.reduce((acc, pin) => withoutPin(acc, day.day_index, pin.poi_id), pruned),
    edits,
  );
}

const placesCache = new Map<string, PlaceSummary[]>();
const routesCache = new Map<string, DayRoute[]>();

export default function App() {
  const [trip, setTrip] = useState<Trip>({ place: null, days: 3, mode: 'walking' });
  const [choices, setChoices] = useState<Choices>(DEFAULT_CHOICES);
  const [controls, setControls] = useState<PlanControls>(DEFAULT_CONTROLS);
  const [places, setPlaces] = useState<PlaceSummary[] | null>(null);
  // One-day routes for the city, the ones chosen as days, and the one open.
  const [routes, setRoutes] = useState<DayRoute[] | null>(null);
  const [routeDays, setRouteDays] = useState<string[]>([]);
  const [preview, setPreview] = useState<DayRoute | null>(null);
  const [placesError, setPlacesError] = useState<string | null>(null);
  const [hearted, setHearted] = useState<Set<string>>(new Set());
  // Places the traveller found by searching; the city's list lacks them.
  const [ownPlaces, setOwnPlaces] = useState<PlaceSummary[]>([]);
  const [itinerary, setItinerary] = useState<ItineraryResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  // What the last "add" did, shown until dismissed or the next change.
  const [notice, setNotice] = useState<AddNotice | null>(null);
  const pendingAdd = useRef<{ places: PlaceSummary[]; before: PlanRequest; stops: Map<string, string> } | null>(
    null,
  );
  // What a pasted guide said about its places, by poi id.
  const [tips, setTips] = useState<Record<string, string>>({});
  const [isImporting, setIsImporting] = useState(false);
  const [isPlanning, setIsPlanning] = useState(false);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [focusedDay, setFocusedDay] = useState<number | null>(null);
  const [isAdding, setIsAdding] = useState(false);
  const [chat, setChat] = useState<ChatEntry[]>([]);
  const [companions, setCompanions] = useState<Companion[]>([]);

  // A shared trip: the link's key, the version this browser has, and whether
  // the plan on screen has edits not yet saved. Refs, because the solve and
  // the poll read them from callbacks that are bound once.
  const share = useRef<Share | null>(null);
  const [shareState, setShareState] = useState<Share | null>(null);
  const [author, setAuthor] = useState(readAuthor);
  const authorRef = useRef(author);
  const [syncStatus, setSyncStatus] = useState<'idle' | 'saving' | 'saved' | 'error'>('idle');
  const [syncNotices, setSyncNotices] = useState<SyncNotice[]>([]);
  // Every local edit takes the next number; a save carries the number of the
  // latest edit it includes. "Saved" means the server has confirmed the latest
  // number, not merely that some request came back.
  const editSeq = useRef(0);
  const savedSeq = useRef(0);
  const saveLoop = useRef<Promise<void> | null>(null);
  const applyingRemote = useRef(false);
  // Bumped on every city change. A reply, save or poll answered for an older
  // city, or for a shared trip this page has since left, is dropped (stillOn).
  const tripGeneration = useRef(0);
  // The assistant's trace goes on the save that carries its change, and only
  // that one: the edit number it was saved as, and the trace. traceNextSave
  // hands the trace to the next scheduleSave, and is cleared right after.
  const assistantSave = useRef<{ seq: number; traceparent: string } | null>(null);
  const traceNextSave = useRef<string | null>(null);
  const saveTimer = useRef<number | null>(null);
  const noticeId = useRef(0);
  const [isAsking, setIsAsking] = useState(false);
  const [assistantError, setAssistantError] = useState<string | null>(null);
  /** The model key is rate limited until then (ms since epoch); the panel counts down to it. */
  const [assistantRetryAt, setAssistantRetryAt] = useState<number | null>(null);

  const request = useRef<PlanRequest | null>(null);
  // A request can be in flight or fail. Only associate a displayed solution
  // with the exact request that produced it, including any released pins.
  const solutions = useRef(new WeakMap<PlanRequest, ItineraryResponse>());
  const controller = useRef<AbortController | null>(null);
  const appRef = useRef<HTMLDivElement>(null);
  const filterRef = useRef<HTMLDivElement>(null);


  const city = trip.place ? placeQuery(trip.place) : null;

  // The sticky map sits under the filter row, which wraps on narrower
  // screens; track its real height rather than assume one line.
  useLayoutEffect(() => {
    const bar = filterRef.current;
    const app = appRef.current;
    if (!bar || !app) return;
    const observer = new ResizeObserver(() => {
      const sticky = getComputedStyle(bar).position === 'sticky';
      app.style.setProperty('--filterbar', sticky ? `${bar.offsetHeight}px` : '0px');
    });
    observer.observe(bar);
    return () => observer.disconnect();
  }, [city]);

  // Routes are built from the places, so they come a moment later; a city
  // without them simply shows none.
  useEffect(() => {
    if (!city) return;
    const key = `${city}|${trip.mode}`;
    if (routesCache.has(key)) {
      setRoutes(routesCache.get(key) ?? null);
      return;
    }
    setRoutes(null);
    const abort = new AbortController();
    fetchRoutes(city, trip.mode, abort.signal)
      .then((body) => {
        routesCache.set(key, body.routes);
        setRoutes(body.routes);
      })
      .catch(() => setRoutes([]));
    return () => abort.abort();
  }, [city, trip.mode]);

  // Load the city's places as soon as it is picked: exploring comes first.
  useEffect(() => {
    if (!city) return;
    if (placesCache.has(city)) {
      setPlaces(placesCache.get(city) ?? null);
      return;
    }
    const abort = new AbortController();
    setPlaces(null);
    setPlacesError(null);
    fetchPlaces(city, abort.signal)
      .then((body) => {
        placesCache.set(city, body.places);
        setPlaces(body.places);
      })
      .catch((caught) => {
        if ((caught as Error).name === 'AbortError') return;
        setPlacesError(
          caught instanceof ItineraryError ? caught.message : `Could not load places in ${city}.`,
        );
      });
    return () => abort.abort();
  }, [city]);

  const solve = useCallback(async (next: PlanRequest) => {
    request.current = next;
    controller.current?.abort();
    const abort = new AbortController();
    controller.current = abort;
    setIsPlanning(true);
    setError(null);
    try {
      const response = await fetchItinerary(next, abort.signal);
      if (abort.signal.aborted || request.current !== next) return;
      if (response.day_plans.some((day) => day.released_pins.length > 0)) {
        request.current = { ...next, day_edits: withoutReleased(next.day_edits, response) };
      }
      solutions.current.set(request.current, response);
      setItinerary(response);
      // A local edit to a shared trip is saved; one that came from the
      // shared trip is not sent back.
      if (!applyingRemote.current) scheduleSave();
      const added = pendingAdd.current;
      pendingAdd.current = null;
      setNotice(added ? describeAdd(added.places, added.before, added.stops, response) : null);
    } catch (caught) {
      if ((caught as Error).name === 'AbortError') return;
      setError(
        caught instanceof ItineraryError
          ? caught.message
          : 'Something went wrong while planning. Try again.',
      );
    } finally {
      if (controller.current === abort) setIsPlanning(false);
    }
    // scheduleSave reads only refs and setters, so the first one is as good as any.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function publishShare(next: Share | null) {
    share.current = next;
    setShareState(next ? { ...next } : null);
  }

  function addNotices(entries: { author: string | null; text: string; kind: SyncNotice['kind'] }[]) {
    if (entries.length === 0) return;
    setSyncNotices((all) =>
      [...all, ...entries.map((entry) => ({ ...entry, id: ++noticeId.current }))].slice(-6),
    );
  }

  /** Others' saved changes, as notices; this browser's own name is left out. */
  function noticeChanges(changes: { author: string; changes: string[] }[]) {
    addNotices(
      changes
        .filter((change) => change.author !== authorRef.current)
        .map((change) => ({ author: change.author, text: change.changes.join(', '), kind: 'theirs' as const })),
    );
  }

  /** Unsaved local edits: edits numbered past the last one the server confirmed. */
  function hasUnsaved() {
    return editSeq.current > savedSeq.current;
  }

  /**
   * Whether the page is still on the shared trip a request was sent for: same
   * city (no pickPlace since) and same trip. An answer for a trip the page has
   * left must not be published, adopted or merged: publishing it would link
   * the page back to the old trip, and the next edit would be saved there.
   */
  function stillOn(asked: Share, generation: number) {
    const now = share.current;
    return (
      generation === tripGeneration.current && now !== null && now.tripId === asked.tripId && now.key === asked.key
    );
  }

  /** A local edit to the plan on screen: number it, and save it soon. Edits in
   *  quick succession (a drag, then a stay) go out together. */
  function scheduleSave() {
    const trace = traceNextSave.current;
    traceNextSave.current = null;
    const current = share.current;
    if (!current || current.role !== 'edit') return;
    editSeq.current += 1;
    if (trace) assistantSave.current = { seq: editSeq.current, traceparent: trace };
    setSyncStatus('saving');
    if (saveTimer.current !== null) window.clearTimeout(saveTimer.current);
    saveTimer.current = window.setTimeout(() => {
      saveTimer.current = null;
      void runSaves();
    }, 700);
  }

  /**
   * Send saves one at a time until the server has the latest edit.
   *
   * One loop at most: a call while it runs returns the running loop, which
   * sees the newer edit number and goes round again. Each round sends the
   * plan as it is now, on the version the server last confirmed, and only
   * when a round confirms the latest edit number does the page say "Saved".
   */
  function runSaves(): Promise<void> {
    if (saveLoop.current) return saveLoop.current;
    const loop = (async () => {
      while (share.current && share.current.role === 'edit' && hasUnsaved()) {
        const current = share.current;
        const generation = tripGeneration.current;
        const sendSeq = editSeq.current;
        const sent = request.current;
        if (!sent) break;
        // The assistant's trace, if this save is the first to include its change.
        const traced = assistantSave.current;
        const trace = traced && sendSeq >= traced.seq ? traced.traceparent : null;
        let saved;
        try {
          saved = await saveTrip(
            current.tripId, current.key, sent, current.version, authorRef.current || 'Someone', trace,
          );
        } catch {
          if (!stillOn(current, generation)) break;
          setSyncStatus('error');
          await new Promise((resume) => window.setTimeout(resume, 3000));
          continue;
        }
        // Answered for a trip this page has left (another city, or sharing
        // stopped): not this page's to publish. The loop ends; the finally
        // starts one for the current trip if it has edits to save.
        if (!stillOn(current, generation)) break;
        if (trace && assistantSave.current === traced) assistantSave.current = null;
        savedSeq.current = Math.max(savedSeq.current, sendSeq);
        noticeChanges(saved.theirs);
        addNotices(saved.conflicts.map((text) => ({ author: null, text, kind: 'conflict' as const })));
        if (!saved.merged) {
          publishShare({ ...current, version: saved.version });
        } else if (editSeq.current === sendSeq) {
          // Nothing new here: show the trip as the server saved it.
          publishShare({ ...current, version: saved.version });
          await adoptRemote(saved.plan);
        } else {
          // Edited again while that was in flight: carry the newer edits over
          // onto what was saved. Only once that worked does the page move to
          // the saved version. If it failed, the page stays on the version its
          // draft was made on, so the next save is merged by the server, as
          // this one was, instead of passing for an edit of the latest plan
          // and overwriting the others' changes.
          const carried = await rebaseDraft(sent, saved.plan, current, generation);
          if (!stillOn(current, generation)) break;
          if (carried) publishShare({ ...current, version: saved.version });
        }
      }
      if (share.current?.role === 'edit') setSyncStatus(hasUnsaved() ? 'saving' : 'saved');
    })().finally(() => {
      saveLoop.current = null;
      // An edit that landed as the loop was finishing starts another.
      if (share.current?.role === 'edit' && hasUnsaved() && saveTimer.current === null) void runSaves();
    });
    saveLoop.current = loop;
    return loop;
  }

  /**
   * Move the draft on screen, made on `base`, onto `saved`. True once it is
   * there; false if the merge failed or the page left the trip meanwhile.
   * An edit made while the merge was in flight is not overwritten by its
   * result: the merge is redone with the newer draft.
   */
  async function rebaseDraft(base: PlanRequest, saved: PlanRequest, asked: Share, generation: number) {
    let draft = request.current;
    while (draft) {
      let merged;
      try {
        merged = await mergePlans(base, draft, saved, 'your change');
      } catch {
        return false;
      }
      if (!stillOn(asked, generation)) return false;
      if (request.current !== draft) {
        draft = request.current;
        continue;
      }
      addNotices(merged.conflicts.map((text) => ({ author: null, text, kind: 'conflict' as const })));
      await adoptRemote(merged.plan);
      return true;
    }
    return false;
  }

  /** Put a plan request on screen as if it had been set here: the filters,
   *  controls, saved places and group all follow it. */
  function adoptRequest(plan: PlanRequest) {
    setTrip((t) => ({ ...t, place: placeFromQuery(plan.city), days: plan.days, mode: plan.travel_mode }));
    setChoices((c) => choicesFromRequest(plan, c));
    setControls((c) => controlsFromRequest(plan, c));
    setHearted(new Set(plan.added));
    setOwnPlaces(plan.extra_places);
    setRouteDays(plan.route_days);
    setCompanions(plan.companions ?? []);
  }

  /** A plan that came from the shared trip: shown and solved, not saved back. */
  async function adoptRemote(plan: PlanRequest) {
    adoptRequest(plan);
    applyingRemote.current = true;
    try {
      await solve(plan);
    } finally {
      applyingRemote.current = false;
    }
  }

  async function startSharing() {
    const plan = request.current;
    if (!plan) return;
    const generation = tripGeneration.current;
    try {
      const created = await createTrip(plan, authorRef.current || 'Someone');
      if (generation !== tripGeneration.current) return; // shared a city the page has left
      publishShare({
        tripId: created.trip_id,
        key: created.edit_key,
        role: 'edit',
        viewKey: created.view_key,
        version: created.version,
      });
      setSyncStatus('saved');
      const url = new URL(window.location.href);
      url.searchParams.set('trip', created.trip_id);
      url.searchParams.set('key', created.edit_key);
      window.history.replaceState(null, '', url);
    } catch (caught) {
      setError(caught instanceof ItineraryError ? caught.message : 'Could not share the trip. Try again.');
    }
  }

  function stopSharing() {
    if (saveTimer.current !== null) window.clearTimeout(saveTimer.current);
    saveTimer.current = null;
    assistantSave.current = null;
    savedSeq.current = editSeq.current;
    publishShare(null);
    setSyncNotices([]);
    setSyncStatus('idle');
    const url = new URL(window.location.href);
    url.searchParams.delete('trip');
    url.searchParams.delete('key');
    window.history.replaceState(null, '', url);
  }

  function changeAuthor(name: string) {
    setAuthor(name);
    authorRef.current = name;
    writeAuthor(name);
  }

  const resolveWith = useCallback(
    (change: (current: PlanRequest) => PlanRequest) => {
      if (request.current) void solve(change(request.current));
    },
    [solve],
  );

  // Opened from a shared link: load the trip and plan it.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const tripId = params.get('trip');
    const key = params.get('key');
    if (!tripId || !key) return;
    let live = true;
    const generation = tripGeneration.current;
    openTrip(tripId, key)
      .then((state) => {
        if (!live || generation !== tripGeneration.current) return; // another city was picked meanwhile
        publishShare({ tripId, key, role: state.role, viewKey: state.view_key, version: state.version });
        setSyncStatus('saved');
        void adoptRemote(state.plan);
      })
      .catch((caught) => {
        if (live) setError(caught instanceof ItineraryError ? caught.message : 'Could not open the shared trip.');
      });
    return () => {
      live = false;
    };
    // Once, on arrival; the helpers read only refs and setters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // While a trip is shared, look for others' saves every few seconds.
  useEffect(() => {
    if (!shareState) return;
    const timer = window.setInterval(() => {
      const current = share.current;
      // Unsaved edits here are merged when they save; no need to pull first.
      if (!current || hasUnsaved() || saveLoop.current || applyingRemote.current) return;
      const generation = tripGeneration.current;
      openTrip(current.tripId, current.key, current.version)
        .then((state) => {
          const now = share.current;
          // A poll for a trip the page has left says nothing about this one.
          if (!now || !stillOn(current, generation)) return;
          if (state.version <= now.version || hasUnsaved() || saveLoop.current) return;
          publishShare({ ...now, version: state.version });
          noticeChanges(state.changes);
          void adoptRemote(state.plan);
        })
        .catch(() => undefined); // a missed poll is retried by the next
    }, 4000);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shareState?.tripId, shareState?.key]);

  function pickPlace(place: Place) {
    tripGeneration.current += 1;
    setIsAsking(false);
    // A new city starts over: its places, saves and plan are its own.
    controller.current?.abort();
    request.current = null;
    setTrip((t) => ({ ...t, place }));
    setItinerary(null);
    setHearted(new Set());
    setOwnPlaces([]);
    setRouteDays([]);
    setChat([]);
    previews.current.clear();
    undoPoint.current = null;
    setAssistantError(null);
    // Another city is another trip: this browser leaves the shared one.
    if (share.current) stopSharing();
    // The same people come along; their places belonged to the old city.
    setCompanions((group) => group.map((c) => ({ ...c, must_visit: [], avoid: [] })));
    // Stays, bookings, hours and the hotel belong to the old city; meal times carry over.
    setControls((c) => ({ ...DEFAULT_CONTROLS, meals: c.meals }));
    setPreview(null);
    setNotice(null);
    setFocusedDay(null);
    setError(null);
    setIsPlanning(false);
  }

  function plan() {
    if (!city) return;
    setFocusedDay(null);
    void solve({
      text: '',
      days: trip.days,
      city,
      travel_mode: trip.mode,
      overrides: toOverrides(choices),
      day_edits: [],
      removed: [],
      added: [...hearted],
      extra_places: ownPlaces,
      route_days: routeDays.slice(0, trip.days),
      ...controlsRequest(controls),
      companions,
    });
  }

  /** Who is coming: a changed group re-plans the trip for everyone. */
  function changeCompanions(next: Companion[]) {
    setCompanions(next);
    if (itinerary) resolveWith((r) => ({ ...r, companions: next }));
  }

  /**
   * Ask the assistant for a change in words. It edits the same plan request
   * the buttons edit and the planner re-solves it; the app then adopts that
   * request as its own, so the filter row, day controls and saved places all
   * show what the assistant did, and the next tap starts from there.
   */
  /** What-ifs waiting for the traveller's word, by chat entry: the proposal
   *  and the plan it was made on. */
  const previews = useRef(new Map<number, { base: PlanRequest; plan: PlanRequest; itinerary: ItineraryResponse }>());
  const chatId = useRef(0);
  const undoPoint = useRef<{id:number; before:PlanRequest; after:PlanRequest} | null>(null);

  function commitChange(next:PlanRequest, solved:ItineraryResponse, traceparent?:string | null) {
    controller.current?.abort();
    controller.current = null;
    setIsPlanning(false);
    request.current = {...next,day_edits:withoutReleased(next.day_edits,solved)};
    solutions.current.set(request.current, solved);
    setItinerary(solved);
    adoptRequest(next);
    setNotice(null);
    traceNextSave.current = traceparent ?? null;
    scheduleSave();
    return request.current;
  }

  async function undoChange(id:number) {
    const point = undoPoint.current;
    const current = request.current;
    if (!point || point.id !== id || !current || isAsking || isPlanning) return;
    const generation = tripGeneration.current;
    setIsAsking(true);
    setAssistantError(null);
    setChat(rows=>rows.map(e=>e.id===id ? {...e,undo:'pending'} : e));
    try {
      // Live restaurant search can return different stops on a second solve.
      // Restore the exact local plan only when nothing else has changed.
      const snapshot = current === point.after && !share.current
        ? solutions.current.get(point.before) : undefined;
      let plan = point.before;
      let solved = snapshot;
      if (!solved) {
        const merged = await mergePlans(point.after, point.before, current, 'your change');
        if (merged.conflicts.length) throw new Error('A later edit overlaps this change. Nothing was undone.');
        plan = merged.plan;
        solved = await fetchItinerary(plan);
      }
      if (generation !== tripGeneration.current) return;
      if (current !== request.current || point !== undoPoint.current)
        throw new Error('The plan changed while checking. Try undo again.');
      commitChange(plan, solved);
      undoPoint.current = null;
      setChat(rows=>[...rows.map(e=>e.id===id ? {...e,undo:'done' as const} : e),
        {role:'assistant',content:'The last change was undone. Use the current plan for subsequent requests.'}]);
    } catch (err) {
      if (generation !== tripGeneration.current) return;
      setAssistantError(err instanceof Error ? err.message : 'Undo failed. Your plan is unchanged.');
      setChat(rows=>rows.map(e=>e.id===id ? {...e,undo:'ready'} : e));
    } finally {
      if(generation === tripGeneration.current) setIsAsking(false);
    }
  }

  async function ask(message: string, settings?: {start_date: string | null; rainy_days: number[]}) {
    // The trip as the assistant sees it. The reply is a change to this plan,
    // and is merged on top of whatever the page holds when it comes back.
    const base = request.current;
    if (!base || isAsking) return;
    const generation = tripGeneration.current;
    const history = chat.map(({ role, content }) => ({ role, content }));
    setChat((entries) => [...entries, { role: 'user', content: message }]);
    setIsAsking(true);
    setAssistantError(null);
    try {
      const response = settings ? await previewConditions(base, settings) : await askAssistant(message, base, history, undefined, readDefaults());
      if (generation !== tripGeneration.current) return;
      const id = ++chatId.current;
      // Auto-apply needs an explicit grant for this turn. Fail closed for
      // missing fields, older APIs and edits made while the answer was pending.
      const needsConfirmation = response.preview !== false || response.auto_apply !== true
        || request.current !== base || Boolean(settings);
      const entry: ChatEntry = {
        id,
        role: 'assistant',
        content: response.reply,
        sources: response.sources,
        steps: response.steps,
        cutShort: response.stop_reason === 'step_limit',
        usage: response.rounds ? (response.prompt_tokens + response.completion_tokens).toLocaleString() + ' tokens · ' + response.rounds + ' calls' : undefined,
        impact: response.changed ? (response.impact?.length ? response.impact
          : ['Review the proposed itinerary before applying it.']) : undefined,
        preview: response.changed && response.itinerary && needsConfirmation ? 'open' : undefined,
      };
      setChat((entries) => [...entries, entry]);
      if (!response.changed || !response.itinerary) return;
      if (needsConfirmation) {
        // A what-if: nothing changes until the traveller says so.
        previews.current.set(id, { base, plan: response.plan, itinerary: response.itinerary });
        return;
      }
      // Applied now, as part of this turn: its merge and save join the turn's trace.
      const conflicts = await applyAssistantChange(id, base, response.plan, response.itinerary, response.traceparent);
      if (conflicts.length > 0) {
        setChat((entries) => entries.map((e) => (e.id === id ? { ...e, conflicts } : e)));
      }
    } catch (caught) {
      if (generation !== tripGeneration.current) return;
      setAssistantError(
        caught instanceof ItineraryError ? caught.message : 'The assistant could not answer. Try again.',
      );
      // The limit is on the gateway key, not the trip: the wait holds across a city change.
      if (caught instanceof ItineraryError && caught.retryAfter) {
        setAssistantRetryAt(Date.now() + caught.retryAfter * 1000);
      }
    } finally {
      if (generation === tripGeneration.current) setIsAsking(false);
    }
  }

  /**
   * Put the assistant's change on the page, and in the shared trip.
   *
   * The change was made on `base`. If the page still holds exactly that plan,
   * the reply is used as it is. If anything moved meanwhile (a teammate's
   * save arrived, or an edit made here while waiting), the change is merged
   * onto the current plan with the server's three-way merge, so neither the
   * assistant's change nor the newer edits are lost. Either way it is then a
   * local edit, saved on the version this page holds.
   */
  async function applyAssistantChange(
    id: number, base: PlanRequest, proposed: PlanRequest, solved: ItineraryResponse,
    traceparent?: string | null,
  ): Promise<string[]> {
    const generation = tripGeneration.current;
    while (generation === tripGeneration.current) {
      const current = request.current;
      if (!current) return [];
      const merged = current === base ? {plan: proposed, conflicts: []}
        : await mergePlans(base, proposed, current, "the assistant's change", traceparent);
      if (generation !== tripGeneration.current) return [];
      if (current !== request.current) continue;
      const result = current === base ? solved : await fetchItinerary(merged.plan);
      if (generation !== tripGeneration.current) return [];
      if (current !== request.current) continue;
      const after = commitChange(merged.plan,result,traceparent);
      undoPoint.current = {id, before:current, after};
      setChat(rows=>rows.map(e=>e.id===id ? {...e,undo:'ready'} : e.undo==='ready' ? {...e,undo:undefined} : e));
      return merged.conflicts;
    }
    return [];
  }

  async function applyPreview(id: number) {
    const held = previews.current.get(id);
    if (!held || isAsking) return;
    setIsAsking(true);
    const generation = tripGeneration.current;
    setChat((entries) => entries.map((e) => (e.id === id ? { ...e, preview: 'applying' } : e)));
    try {
      // Merged on the plan the preview was made on, so a teammate's edit
      // that arrived while it was on screen survives.
      const conflicts = await applyAssistantChange(id, held.base, held.plan, held.itinerary);
      previews.current.delete(id);
      setChat((entries) =>
        entries.map((e) =>
          e.id === id ? { ...e, preview: 'applied', conflicts: conflicts.length ? conflicts : e.conflicts } : e,
        ),
      );
    } catch {
      if (generation !== tripGeneration.current) return;
      setChat((entries) => entries.map((e) => (e.id === id ? { ...e, preview: 'open' } : e)));
      setAssistantError('Could not use that plan. Try again.');
    } finally {
      if (generation === tripGeneration.current) setIsAsking(false);
    }
  }

  function dismissPreview(id: number) {
    previews.current.delete(id);
    setChat((entries) => entries.map((e) => (e.id === id ? { ...e, preview: 'dismissed' } : e)));
  }

  /** Change how the days run: stays, bookings, hours, hotel, meals. Re-plans a plan. */
  function changeControls(change: (current: PlanControls) => PlanControls) {
    const next = change(controls);
    setControls(next);
    if (itinerary) resolveWith((r) => ({ ...r, ...controlsRequest(next) }));
  }

  function changeChoices(next: Choices) {
    setChoices(next);
    // Once there is a plan, a changed choice re-plans it.
    if (itinerary) resolveWith((r) => ({ ...r, overrides: toOverrides(next) }));
  }

  /**
   * Put a place into the planned trip and say what happened: which day and
   * time it got, or why it could not fit, and anything it pushed out.
   */
  function addToTrip(place: PlaceSummary | PlaceSummary[]) {
    if (!request.current || !itinerary) return;
    const adding = Array.isArray(place) ? place : [place];
    if (adding.length === 0) return;
    const known = new Set((places ?? []).map((p) => p.poi_id));
    const extra = adding.filter((p) => !known.has(p.poi_id));
    const ids = adding.map((p) => p.poi_id);
    if (extra.length) {
      setOwnPlaces((own) => [...extra.filter((p) => !own.some((o) => o.poi_id === p.poi_id)), ...own]);
    }
    setHearted((h) => new Set([...h, ...ids]));
    pendingAdd.current = {
      places: adding,
      before: request.current,
      stops: new Map(
        itinerary.day_plans.flatMap((d) => d.stops.map((s) => [s.poi_id, s.name] as [string, string])),
      ),
    };
    const extraIds = new Set(extra.map((p) => p.poi_id));
    resolveWith((r) => ({
      ...r,
      added: [...new Set([...r.added, ...ids])],
      removed: r.removed.filter((id) => !ids.includes(id)),
      extra_places: [...r.extra_places.filter((p) => !extraIds.has(p.poi_id)), ...extra],
    }));
  }


  /** Take a route as a day of the trip, or give the day back. */
  function toggleRoute(route: DayRoute) {
    const chosen = routeDays.includes(route.id);
    if (!chosen && routeDays.length >= trip.days) return;
    const next = chosen ? routeDays.filter((id) => id !== route.id) : [...routeDays, route.id];
    setRouteDays(next);
    if (itinerary) resolveWith((r) => ({ ...r, route_days: next }));
  }

  /** Save one stop of a route to be planned like any other place. */
  function toggleRouteStop(stop: Stop) {
    const place: PlaceSummary = {
      poi_id: stop.poi_id,
      name: stop.name,
      lat: stop.lat,
      lng: stop.lng,
      category: stop.category,
      district: stop.district,
      opening_hours: stop.opening_hours,
      hours_estimated: stop.hours_estimated,
      price_tier: stop.price_tier,
      tags: stop.tags,
      google_place_id: stop.google_place_id ?? null,
      rating: null,
      rating_count: null,
      avg_stay_minutes: stop.avg_stay_minutes,
    };
    if (hearted.has(place.poi_id)) {
      setHearted((h) => {
        const next = new Set(h);
        next.delete(place.poi_id);
        return next;
      });
      setOwnPlaces((own) => own.filter((p) => p.poi_id !== place.poi_id));
      return;
    }
    addOwn(place);
  }

  function undoAdd() {
    if (!notice) return;
    const { places: added, before } = notice;
    setNotice(null);
    setHearted((h) => {
      const next = new Set(h);
      added.forEach((p) => next.delete(p.poi_id));
      return next;
    });
    void solve(before);
  }

  function toggleHeart(poiId: string) {
    if (itinerary) {
      // On the plan, a place clicked on the map is added to the trip.
      const place = [...ownPlaces, ...(places ?? [])].find((p) => p.poi_id === poiId);
      if (place) addToTrip(place);
      return;
    }
    setHearted((h) => {
      const next = new Set(h);
      if (next.has(poiId)) next.delete(poiId);
      else next.add(poiId);
      return next;
    });
  }

  const onRearrange = (dayIndex: number, order: string[], placed: string) =>
    resolveWith((r) => ({ ...r, day_edits: withEdit(r.day_edits, dayIndex, order, placed) }));

  const onRelease = (dayIndex: number, poiId: string) =>
    resolveWith((r) => ({ ...r, day_edits: withoutPin(r.day_edits, dayIndex, poiId) }));

  const onRemove = (poiId: string) => {
    const { [poiId]: _dropped, ...stays } = controls.stays;
    const bookings = controls.bookings.filter((b) => b.poi_id !== poiId);
    const kept = { ...controls, stays, bookings };
    setControls(kept);
    setHearted((h) => {
      const next = new Set(h);
      next.delete(poiId);
      return next;
    });
    resolveWith((r) => ({
      ...r,
      removed: [...new Set([...r.removed, poiId])],
      added: r.added.filter((id) => id !== poiId),
      day_edits: withoutPin(r.day_edits, null, poiId),
      ...controlsRequest(kept),
    }));
  };

  const onAdd = (place: PlaceSummary) => {
    setIsAdding(false);
    addToTrip(place);
  };

  // Bring the place just added into view, and mark it for a moment.
  useEffect(() => {
    if (notice?.kind !== 'added') return;
    const first = notice.places.find((p) => document.querySelector(`[data-poi="${CSS.escape(p.poi_id)}"]`));
    const element = first && document.querySelector(`[data-poi="${CSS.escape(first.poi_id)}"]`);
    if (!element) return;
    element.scrollIntoView({ block: 'center', behavior: 'smooth' });
    element.classList.add('is-new');
    const timer = window.setTimeout(() => element.classList.remove('is-new'), 2400);
    return () => window.clearTimeout(timer);
  }, [notice]);

  // The list's order is also the map's: earlier places win label space.
  // What explore lists and maps: own and saved places, then must-sees or
  // interest matches by rating. The list order is also the map's label priority.
  const shown = useMemo(
    () => (places ? shownPlaces(places, ownPlaces, hearted, choices.interests) : null),
    [places, ownPlaces, hearted, choices.interests],
  );

  const onMap = useMemo(
    () => (places ? mapPlaces(places, ownPlaces, hearted, choices.interests) : null),
    [places, ownPlaces, hearted, choices.interests],
  );

  const counts = useMemo(
    () =>
      places
        ? interestCounts(
            [...ownPlaces, ...places],
            INTERESTS.map((i) => i.tag),
          )
        : null,
    [places, ownPlaces],
  );

  function addOwn(place: PlaceSummary) {
    if (itinerary) {
      addToTrip(place);
      return;
    }
    setOwnPlaces((own) => (own.some((p) => p.poi_id === place.poi_id) ? own : [place, ...own]));
    setHearted((h) => new Set(h).add(place.poi_id));
  }

  const planned = new Set(
    itinerary?.day_plans.flatMap((day) => day.stops.map((stop) => stop.poi_id)) ?? [],
  );
  const stage = !trip.place ? 'home' : itinerary ? 'plan' : 'explore';

  return (
    <div className={`app stage-${stage}`} ref={appRef}>
      <header className="topbar">
        <a className="brand" href="/" aria-label="Itinerary Planner, start over">
          <svg viewBox="0 0 32 32" aria-hidden="true">
            <path d="M7 24c3-9 6-3 9-8s5-8 9-8" />
            <circle cx="7" cy="24" r="2.6" />
            <circle cx="25" cy="8" r="2.6" />
          </svg>
          <span>Itinerary Planner</span>
        </a>
        <SearchBar
          trip={trip}
          onPickPlace={pickPlace}
          onChange={setTrip}
          onSubmit={plan}
          isPlanning={isPlanning}
        />
      </header>

      {stage !== 'home' && (
        <div className="filterbar" ref={filterRef}>
          <FilterBar
            choices={choices}
            onChange={changeChoices}
            disabled={isPlanning}
            counts={counts}
          />
        </div>
      )}

      {isPlanning && <div className="progress" role="progressbar" aria-label="Planning" />}

      {error && (
        <div className="banner" role="alert">
          <p>{error}</p>
          <button type="button" className="link" onClick={() => setError(null)}>
            Dismiss
          </button>
        </div>
      )}

      {stage === 'home' ? (
        <main className="home">
          <h1 className="home-title">Where to next?</h1>
          <p className="home-lede">
            Pick a city to see what is there. Choose the pace and what you are into, save the
            places you must see, then plan days grouped by neighbourhood and timed around
            opening hours.
          </p>
          <div className="destinations">
            {FEATURED.map((place) => {
              const query = placeQuery(place);
              return (
                <article key={query} className="destination">
                  <div className="destination-photo">
                    <PlacePhoto
                      lookupKey={`city-photo:${query}`}
                      load={() => fetchCityPhoto(query, 800)}
                      name={place.city}
                    />
                  </div>
                  <button
                    type="button"
                    className="destination-pick"
                    onClick={() => pickPlace(place)}
                  >
                    <span className="destination-city">{place.city}</span>
                    <span className="destination-country">{place.country}</span>
                  </button>
                </article>
              );
            })}
          </div>
          <p className="home-foot">
            Not here? Pick any of 40 cities from <strong>Where</strong> in the search bar.
            <span className="google-attribution">
              Photos from <span lang="en">Google Maps</span>
            </span>
          </p>
        </main>
      ) : (
        <main className="results">
          <div className="results-list">
            {stage === 'plan' && itinerary ? (
              <ItineraryPanel
                share={
                  <SharedTripBar
                    share={shareState}
                    author={author}
                    status={syncStatus}
                    notices={syncNotices}
                    isBusy={isPlanning}
                    onAuthor={changeAuthor}
                    onShare={() => void startSharing()}
                    onDismiss={() => setSyncNotices([])}
                  />
                }
                companions={companions}
                onCompanions={changeCompanions}
                assistant={
                  <AssistantPanel
                    itinerary={itinerary}
                    places={places ? [...ownPlaces, ...places] : ownPlaces}
                    entries={chat}
                    isAsking={isAsking}
                    error={assistantError}
                    retryAt={assistantRetryAt}
                    onRetryReady={() => {
                      setAssistantRetryAt(null);
                      setAssistantError(null);
                    }}
                    onAsk={(message, settings) => void ask(message, settings)}
                    calendar={city?.split(',')[0].trim().toLowerCase() === 'tokyo' ? {
                      start_date: request.current?.start_date ?? null,
                      rainy_days: request.current?.rainy_days ?? [],
                    } : undefined}
                    onApplyPreview={(index) => void applyPreview(index)}
                    onDismissPreview={dismissPreview}
                    onUndo={(id)=>void undoChange(id)}
                  />
                }
                controls={controls}
                onControls={changeControls}
                city={city ?? ''}
                onImportGuide={() => setIsImporting(true)}
                tips={tips}
                itinerary={itinerary}
                places={places ? [...ownPlaces, ...places] : ownPlaces}
                isPlanning={isPlanning}
                focusedDay={focusedDay}
                removedCount={request.current?.removed.length ?? 0}
                onFocusDay={setFocusedDay}
                onHoverStop={setHoveredId}
                onRearrange={onRearrange}
                onRelease={onRelease}
                onRemove={onRemove}
                onRemoveRoute={(id) => {
                  const route = routes?.find((r) => r.id === id);
                  if (route) toggleRoute(route);
                  else {
                    const next = routeDays.filter((r) => r !== id);
                    setRouteDays(next);
                    resolveWith((r) => ({ ...r, route_days: next }));
                  }
                }}
                onRestoreRemoved={() => resolveWith((r) => ({ ...r, removed: [] }))}
                onAddPlace={() => setIsAdding(true)}
                onBack={() => {
                  setItinerary(null);
                  setFocusedDay(null);
                }}
              />
            ) : (
              preview ? (
                <RoutePanel
                  route={preview}
                  chosen={routeDays.includes(preview.id)}
                  tripDays={trip.days}
                  routeDaysUsed={routeDays.length}
                  saved={hearted}
                  hoveredId={hoveredId}
                  onBack={() => setPreview(null)}
                  onToggleRoute={toggleRoute}
                  onToggleStop={toggleRouteStop}
                  onHover={setHoveredId}
                />
              ) : (
              <ExplorePanel
                onImportGuide={() => setIsImporting(true)}
                tips={tips}
                routes={routes}
                routeDays={routeDays}
                onOpenRoute={(route) => {
                  setPreview(route);
                  window.scrollTo({ top: 0 });
                }}
                city={trip.place?.city ?? ''}
                country={trip.place?.country ?? ''}
                cityQuery={city ?? ''}
                places={places}
                shown={shown}
                counts={counts}
                error={placesError}
                interests={choices.interests}
                hearted={hearted}
                own={ownPlaces}
                hoveredId={hoveredId}
                onHover={setHoveredId}
                onToggleHeart={toggleHeart}
                onAddOwn={addOwn}
                onPickInterest={(tag) => {
                  changeChoices({ ...choices, interests: [tag] });
                  window.scrollTo({ top: 0, behavior: 'smooth' });
                }}
              />
              )
            )}
          </div>
          <div className="results-map">
            <Suspense fallback={<div role="status">Loading map…</div>}>
            <MapView
              places={preview && stage === 'explore' ? [] : onMap}
              lookup={places ? [...ownPlaces, ...places] : null}
              itinerary={
                preview && stage === 'explore'
                  ? { day_plans: [{ ...preview.day, day_index: 1 }] }
                  : itinerary
              }
              hearted={hearted}
              hoveredId={hoveredId}
              focusedDay={focusedDay}
              onHover={setHoveredId}
              onToggleHeart={toggleHeart}
              hotel={itinerary ? controls.hotel : null}
            />
            </Suspense>
          </div>
        </main>
      )}

      {stage === 'explore' && places && (
        <div className="plan-cta">
          <button type="button" onClick={plan} disabled={isPlanning}>
            {isPlanning
              ? 'Planning…'
              : planLabel(trip.days, hearted.size, routeDays.length)}
          </button>
        </div>
      )}

      {notice && stage === 'plan' && (
        <div className={`toast is-${notice.kind}`} role="status">
          <p>
            <strong>{notice.title}</strong>
            {notice.detail && <span>{notice.detail}</span>}
          </p>
          <div className="toast-actions">
            <button type="button" onClick={undoAdd}>
              Undo
            </button>
            <button type="button" aria-label="Dismiss" onClick={() => setNotice(null)}>
              <svg viewBox="0 0 16 16" aria-hidden="true">
                <path d="m4 4 8 8M12 4l-8 8" />
              </svg>
            </button>
          </div>
        </div>
      )}

      {isImporting && city && (
        <GuideImportDialog
          city={city}
          planning={Boolean(itinerary)}
          known={new Set([...hearted, ...planned])}
          onClose={() => setIsImporting(false)}
          onAdd={(picked) => {
            setIsImporting(false);
            setTips((t) => ({ ...t, ...Object.fromEntries(picked.filter((p) => p.tip).map((p) => [p.place.poi_id, p.tip])) }));
            const chosen = picked.map((p) => p.place);
            if (itinerary) {
              addToTrip(chosen);
              return;
            }
            const known = new Set((places ?? []).map((p) => p.poi_id));
            const extra = chosen.filter((p) => !known.has(p.poi_id));
            setOwnPlaces((own) => [...extra.filter((p) => !own.some((o) => o.poi_id === p.poi_id)), ...own]);
            setHearted((h) => new Set([...h, ...chosen.map((p) => p.poi_id)]));
          }}
        />
      )}

      {isAdding && city && (
        <AddPlaceDialog city={city} planned={planned} onAdd={onAdd} onClose={() => setIsAdding(false)} />
      )}
    </div>
  );
}

interface AddNotice {
  kind: 'added' | 'not-fitted';
  places: PlaceSummary[];
  /** The request before the add, for Undo. */
  before: PlanRequest;
  title: string;
  detail: string | null;
}

/** What adding places did to the plan, in words the traveller can act on. */
function describeAdd(
  places: PlaceSummary[],
  before: PlanRequest,
  stopsBefore: Map<string, string>,
  response: ItineraryResponse,
): AddNotice {
  const stopsAfter = new Set(response.day_plans.flatMap((d) => d.stops.map((s) => s.poi_id)));
  const pushedOut = [...stopsBefore]
    .filter(([id]) => !stopsAfter.has(id))
    .map(([, name]) => name);
  const madeRoom = pushedOut.length ? `To make room, ${listOf(pushedOut)} came off the plan.` : null;
  const placed = places.filter((p) => stopsAfter.has(p.poi_id));
  const missed = places.filter((p) => !stopsAfter.has(p.poi_id));

  if (places.length === 1) {
    const [place] = places;
    const day = response.day_plans.find((d) => d.stops.some((s) => s.poi_id === place.poi_id));
    if (!day) {
      const skipped = response.day_plans.flatMap((d) => d.skipped).find((s) => s.poi_id === place.poi_id);
      return {
        kind: 'not-fitted',
        places,
        before,
        title: `${place.name} could not fit`,
        detail: skipped?.reason ?? 'No day had room for it inside its opening hours.',
      };
    }
    const stop = day.stops.find((s) => s.poi_id === place.poi_id);
    return {
      kind: 'added',
      places,
      before,
      title: `Added ${place.name} to day ${day.day_index}, ${stop?.arrival_time ?? ''}`,
      detail: madeRoom,
    };
  }

  const notes = [
    missed.length ? `${listOf(missed.map((p) => p.name))} could not fit.` : null,
    madeRoom,
  ].filter(Boolean);
  return {
    kind: placed.length ? 'added' : 'not-fitted',
    places,
    before,
    title: `Added ${placed.length} of ${places.length} places to your days`,
    detail: notes.length ? notes.join(' ') : null,
  };
}

function listOf(names: string[]): string {
  if (names.length <= 1) return names.join('');
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
}

function planLabel(days: number, saved: number, routes: number): string {
  const extras = [
    saved > 0 ? `${saved} must-see${saved === 1 ? '' : 's'}` : '',
    routes > 0 ? `${routes} route${routes === 1 ? '' : 's'}` : '',
  ].filter(Boolean);
  return `Plan ${days} days${extras.length ? ` with ${extras.join(' and ')}` : ''}`;
}
