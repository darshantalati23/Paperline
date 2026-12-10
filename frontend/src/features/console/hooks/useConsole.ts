/**
 * The console controller: loads state, owns navigation, timing, session and
 * submit flows, and exposes plain data + actions to the presentational
 * components. Persistence of answers is delegated to the SaveQueue
 * (see autosave/saveQueue.ts) and time to ServerClock.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { ApiError, errorMessage } from '@/lib/api';
import type { ConsoleState, PaperQuestion, PaperSection } from '@/lib/types';
import type { ConsoleApi } from '../api/consoleApi';
import type { PersistedEdit, QueueNotice } from '../autosave/saveQueue';
import { activeSection, canOpen, firstOpenInSection, nextTarget, previousTarget, sectionKeys, type NavContext } from '../logic/navigation';
import { newOpId } from '../logic/payload';
import { deriveQuestionState } from '../logic/questionState';
import { EMPTY_RESPONSE, type LocalResponse, type QuestionStateName, type VisibilityResult } from '../types';
import { useAutosave } from './useAutosave';
import { useEventLog } from './useEventLog';
import { useIntegrity } from './useIntegrity';
import { useServerClock } from './useServerClock';

export type DialogName = 'instructions' | 'submit' | 'submit-final' | 'finish-section' | 'time-up' | null;

export interface Banner {
  id: number;
  kind: 'info' | 'warning' | 'error';
  text: string;
}

const EMPTY_LOCAL: LocalResponse = { payload: null, marked: false, visited: false, locked: false, unsynced: false };

export function useConsole(api: ConsoleApi) {
  const navigate = useNavigate();
  const [state, setState] = useState<ConsoleState | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [currentKey, setCurrentKey] = useState<string | null>(null);
  const [dialog, setDialog] = useState<DialogName>(null);
  const [banner, setBanner] = useState<Banner | null>(null);
  const [sessionLost, setSessionLost] = useState(false);
  const [takeoverError, setTakeoverError] = useState<string | null>(null);
  const [deadlineAt, setDeadlineAt] = useState<string | null>(null);
  const [integrityNotice, setIntegrityNotice] = useState<VisibilityResult | null>(null);
  const [clearNonce, setClearNonce] = useState<Record<string, number>>({});
  const [submitState, setSubmitState] = useState<{ busy: boolean; error: string | null; unsynced: number }>({ busy: false, error: null, unsynced: 0 });
  const [previewDone, setPreviewDone] = useState(false);
  const [calculatorOpen, setCalculatorOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [finishSectionId, setFinishSectionId] = useState<string | null>(null);

  // Refs mirror state for async callbacks that must see the latest values.
  const stateRef = useRef<ConsoleState | null>(null);
  const currentRef = useRef<string | null>(null);
  const restoredRef = useRef(false);
  const timeUpRef = useRef(false);
  const submitOpRef = useRef<string>(newOpId());
  const bannerSeq = useRef(0);
  const navChain = useRef<Promise<void>>(Promise.resolve());
  const sectionExpiredFor = useRef<string | null>(null);
  const warned = useRef<Set<string>>(new Set());
  const refreshingWaiting = useRef(false);

  const showBanner = useCallback((kind: Banner['kind'], text: string) => {
    setBanner({ id: ++bannerSeq.current, kind, text });
  }, []);

  const goReceipt = useCallback(() => {
    navigate(`/attempt/${api.attemptId}/receipt`, { replace: true });
  }, [api, navigate]);

  // ---- autosave -------------------------------------------------------------

  const refreshRef = useRef<() => Promise<ConsoleState | null>>(async () => null);

  const onQueueNotice = useCallback(
    (n: QueueNotice) => {
      if (n.kind === 'superseded') setSessionLost(true);
      else if (n.kind === 'closed') {
        if (api.preview) return;
        void refreshRef.current().then(() => goReceipt());
      } else {
        showBanner('error', n.message || 'That answer could not be saved.');
        void refreshRef.current();
      }
    },
    [api, goReceipt, showBanner],
  );
  const { queue, snapshot } = useAutosave(api, onQueueNotice);

  // ---- clock ------------------------------------------------------------------

  const onClock = useCallback(
    (r: { status: string; deadline_at: string | null; current_section_id?: string | null; section_states?: Record<string, string> }) => {
      if (!api.preview && r.status !== 'in_progress') {
        goReceipt();
        return;
      }
      setDeadlineAt((prev) => (prev === r.deadline_at ? prev : r.deadline_at));
      const s = stateRef.current;
      const active = s ? activeSection(s.paper) : null;
      // A section changed state on the server (window opened/closed, finished early): reload to learn the new rules.
      if (s && r.section_states) {
        const changed = s.paper.sections.some((sec) => (sec.state ?? 'active') !== (r.section_states![sec.id] ?? sec.state ?? 'active'));
        if (changed) void refreshRef.current();
      } else if (s && r.current_section_id !== undefined && (r.current_section_id ?? null) !== (active?.id ?? null) && s.exam.timing.sectional_timing) {
        void refreshRef.current();
      }
    },
    [api, goReceipt],
  );
  const { clock, sync } = useServerClock(api, !!state, onClock);

  // ---- state loading ----------------------------------------------------------

  const pickCurrent = useCallback((s: ConsoleState, prev: string | null): string | null => {
    const ctx = navContext(s, s.nav.accessible_question_keys);
    if (prev && ctx.accessible.has(prev)) return prev;
    if (s.nav.current_question && ctx.accessible.has(s.nav.current_question)) return s.nav.current_question;
    const sec = activeSection(s.paper);
    return (sec && firstOpenInSection(ctx, sec.id)) ?? s.nav.accessible_question_keys[0] ?? null;
  }, []);

  const enqueueNavigate = useCallback(
    (key: string) => {
      const opId = newOpId();
      navChain.current = navChain.current.then(async () => {
        for (let attempt = 0; attempt < 4; attempt++) {
          try {
            await api.navigate(key, opId);
            return;
          } catch (err) {
            if (err instanceof ApiError && !err.isTransient) {
              if (err.code === 'navigation_forbidden' || err.code === 'section_locked') {
                showBanner('error', err.message);
                void refreshRef.current();
              } else if (err.code === 'session_superseded') {
                queue.halt();
                setSessionLost(true);
              } else if (err.code === 'attempt_closed') {
                void refreshRef.current();
              }
              return;
            }
            await new Promise((r) => setTimeout(r, 1000 * 2 ** attempt)); // same op_id on retry
          }
        }
      });
    },
    [api, queue, showBanner],
  );

  const applyState = useCallback(
    (s: ConsoleState, initial: boolean) => {
      stateRef.current = s;
      if (!api.preview && s.attempt.status === 'submitted') {
        queue.discardPersisted();
        goReceipt();
        return;
      }
      queue.adoptServer(s.responses ?? {});
      setState(s);
      setDeadlineAt(s.attempt.deadline_at);
      const current = s.session?.is_current !== false;
      setSessionLost(!current);

      const next = pickCurrent(s, currentRef.current);
      const changed = next !== currentRef.current;
      currentRef.current = next;
      setCurrentKey(next);
      if (next) queue.markVisited(next);
      // Navigation records are writes: they need the current session token.
      if (next && current && (initial || changed)) enqueueNavigate(next);

      // Re-send edits that survived a crash/refresh: only while the attempt can still accept them.
      const writable = current && s.attempt.status === 'in_progress' && clock.msUntil(s.attempt.deadline_at) > 0;
      if (!restoredRef.current && writable) {
        restoredRef.current = true;
        const persisted = api.preview ? {} : readPersisted(api.attemptId);
        const restored = queue.restore(persisted);
        if (restored > 0) showBanner('info', `Restored ${restored} unsaved ${restored === 1 ? 'answer' : 'answers'} from this device and re-sending.`);
      }
    },
    [api, clock, enqueueNavigate, goReceipt, pickCurrent, queue, showBanner],
  );

  const refreshState = useCallback(async (): Promise<ConsoleState | null> => {
    try {
      const t0 = performance.now();
      const s = await api.loadState();
      clock.sync(s.server_now, t0, performance.now());
      applyState(s, false);
      return s;
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        // attempt_closed, or similar
        if (!api.preview) goReceipt();
      }
      return null;
    }
  }, [api, applyState, clock, goReceipt]);
  useEffect(() => {
    refreshRef.current = refreshState;
  }, [refreshState]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const t0 = performance.now();
        const s = await api.loadState();
        if (cancelled) return;
        clock.sync(s.server_now, t0, performance.now());
        applyState(s, true);
      } catch (err) {
        if (!cancelled) setLoadError(errorMessage(err));
      }
    })();
    return () => {
      cancelled = true;
    };
    // initial load only
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api]);

  // ---- derived data -------------------------------------------------------------

  const paper = state?.paper ?? null;
  const policies = state?.exam.policies ?? null;
  const accessible = useMemo(() => new Set(state?.nav.accessible_question_keys ?? []), [state]);
  const navCtx: NavContext | null = useMemo(
    () => (state ? navContext(state, state.nav.accessible_question_keys) : null),
    [state],
  );
  const currentQuestion: PaperQuestion | null = paper && currentKey ? paper.questions[currentKey] ?? null : null;
  const currentSection: PaperSection | null = paper && currentQuestion ? paper.sections.find((s) => s.id === currentQuestion.section_id) ?? null : null;
  const active = paper ? activeSection(paper) : null;
  const sectional = !!state?.exam.timing.sectional_timing;

  const responseOf = useCallback(
    (key: string): LocalResponse => snapshot.responses[key] ?? EMPTY_LOCAL,
    [snapshot],
  );
  const stateOf = useCallback(
    (key: string): QuestionStateName => {
      const r = responseOf(key);
      return deriveQuestionState({ visited: r.visited || key === currentKey, payload: r.payload, marked: r.marked });
    },
    [responseOf, currentKey],
  );

  // When no section is active the student is between windows (or finished everything).
  const waiting = useMemo(() => {
    if (!paper || active || state?.attempt.status === 'submitted') return null;
    const upcoming = paper.sections.find((s) => s.state === 'upcoming');
    const finished = paper.sections.filter((s) => s.state === 'finished' || s.state === 'locked');
    return { upcoming: upcoming ?? null, startsAt: upcoming?.window?.starts_at ?? null, finishedTitles: finished.map((s) => s.title) };
  }, [paper, active, state]);

  // ---- navigation actions ------------------------------------------------------

  const strictFlush = !!policies && (policies.navigation.mode === 'forward_only' || policies.navigation.lock_on_commit);

  const moveTo = useCallback(
    async (key: string): Promise<boolean> => {
      if (!key || key === currentRef.current) return true;
      // Writes for the question being left must reach the server first: under forward-only /
      // lock-on-commit the server would refuse them once we have moved on.
      const synced = await queue.flush(strictFlush ? 6000 : 1500);
      if (!synced && strictFlush) {
        showBanner('error', 'Your answer could not be saved yet, so you cannot leave this question. Check your connection and try again.');
        return false;
      }
      currentRef.current = key;
      setCurrentKey(key);
      queue.markVisited(key);
      enqueueNavigate(key);
      return true;
    },
    [enqueueNavigate, queue, showBanner, strictFlush],
  );

  const openQuestion = useCallback(
    async (key: string) => {
      if (!navCtx || !canOpen(navCtx, key)) return;
      await moveTo(key);
      setPaletteOpen(false);
    },
    [moveTo, navCtx],
  );

  const afterNext = useCallback(
    async (fromKey: string) => {
      if (!navCtx) return;
      const target = nextTarget(navCtx, fromKey);
      if (target.type === 'question') await moveTo(target.key);
      else if (target.type === 'finish-section') {
        const ok = await queue.flush(strictFlush ? 6000 : 1500);
        if (!ok && strictFlush) {
          showBanner('error', 'Your answer could not be saved yet. Check your connection and try again.');
          return;
        }
        setFinishSectionId(target.sectionId);
        setDialog('finish-section');
      } else showBanner('info', 'This is the last question. Use Submit Test when you are ready to finish.');
    },
    [moveTo, navCtx, queue, showBanner, strictFlush],
  );

  const saveAndNext = useCallback(async () => {
    const key = currentRef.current;
    if (!key || !policies) return;
    // Under lock-on-commit, Save & Next is the commit point: the answer becomes final.
    if (policies.navigation.lock_on_commit) queue.edit(key, {}, { commit: true });
    await afterNext(key);
  }, [afterNext, policies, queue]);

  const markAndNext = useCallback(async () => {
    const key = currentRef.current;
    if (!key) return;
    const cur = queue.getSnapshot().responses[key];
    queue.edit(key, { marked: !(cur?.marked ?? false) });
    await afterNext(key);
  }, [afterNext, queue]);

  const back = useCallback(async () => {
    const key = currentRef.current;
    if (!key || !navCtx) return;
    const prev = previousTarget(navCtx, key);
    if (prev) await moveTo(prev);
  }, [moveTo, navCtx]);

  const clearResponse = useCallback(() => {
    const key = currentRef.current;
    if (!key) return;
    queue.edit(key, { payload: null });
    setClearNonce((n) => ({ ...n, [key]: (n[key] ?? 0) + 1 }));
  }, [queue]);

  const selectSection = useCallback(
    async (sectionId: string) => {
      if (!navCtx) return;
      const key = firstOpenInSection(navCtx, sectionId);
      if (key) await moveTo(key);
    },
    [moveTo, navCtx],
  );

  const confirmFinishSection = useCallback(async () => {
    if (!finishSectionId) return;
    setDialog(null);
    try {
      await queue.flush(4000);
      await api.finishSection(finishSectionId);
    } catch (err) {
      showBanner('error', errorMessage(err));
    }
    const s = await refreshState();
    const key = currentRef.current;
    if (s && key) enqueueNavigate(key);
    setFinishSectionId(null);
  }, [api, enqueueNavigate, finishSectionId, queue, refreshState, showBanner]);

  // ---- submit ---------------------------------------------------------------------

  const openSubmit = useCallback(() => {
    void queue.flush(2500); // best effort so the summary reflects what the server has
    setSubmitState({ busy: false, error: null, unsynced: 0 });
    setDialog('submit');
  }, [queue]);

  const finalizeSubmit = useCallback(
    async (opts: { force?: boolean } = {}) => {
      setSubmitState((s) => ({ ...s, busy: true, error: null }));
      const synced = await queue.flush(8000);
      const pending = queue.getSnapshot().status.unsynced;
      if (!synced && pending > 0 && !opts.force && !timeUpRef.current) {
        setSubmitState({ busy: false, error: null, unsynced: pending });
        return;
      }
      if (api.preview) {
        setSubmitState({ busy: false, error: null, unsynced: 0 });
        setDialog(null);
        setPreviewDone(true);
        return;
      }
      try {
        await api.submit(submitOpRef.current);
        queue.discardPersisted();
        queue.halt();
        goReceipt();
      } catch (err) {
        if (err instanceof ApiError && err.code === 'attempt_closed') {
          queue.discardPersisted();
          goReceipt();
          return;
        }
        setSubmitState({ busy: false, error: errorMessage(err), unsynced: 0 });
        if (timeUpRef.current) window.setTimeout(() => void finalizeSubmit({ force: true }), 3000);
      }
    },
    [api, goReceipt, queue],
  );

  // ---- time: expiry, section expiry, warnings ----------------------------------

  const handleTimeUp = useCallback(() => {
    if (api.preview) {
      showBanner('warning', 'Time is up. In a real attempt the exam would be submitted automatically now.');
      return;
    }
    setDialog('time-up');
    void finalizeSubmit({ force: true });
  }, [api, finalizeSubmit, showBanner]);

  const handleSectionExpired = useCallback(async () => {
    showBanner('warning', 'Time for this section is over. Moving on…');
    await queue.flush(2000);
    for (let i = 0; i < 10; i++) {
      const s = await refreshState();
      if (s && activeSection(s.paper)?.id !== sectionExpiredFor.current) return;
      await new Promise((r) => setTimeout(r, 1000));
    }
  }, [queue, refreshState, showBanner]);

  useEffect(() => {
    if (!state || !policies) return;
    const id = window.setInterval(() => {
      const examLeft = clock.msUntil(deadlineAt);
      if (examLeft <= 0 && !timeUpRef.current && deadlineAt) {
        timeUpRef.current = true;
        handleTimeUp();
      }
      const sec = stateRef.current ? activeSection(stateRef.current.paper) : null;
      const ends = sec?.window?.ends_at;
      if (sec && ends && clock.msUntil(ends) <= 0 && sectionExpiredFor.current !== sec.id && !timeUpRef.current) {
        sectionExpiredFor.current = sec.id;
        void handleSectionExpired();
      }
      if (waiting?.startsAt && clock.msUntil(waiting.startsAt) <= 0 && !refreshingWaiting.current) {
        refreshingWaiting.current = true;
        void refreshState().finally(() => window.setTimeout(() => (refreshingWaiting.current = false), 1000));
      }

      // Non-blocking time warnings, once per window. Sectional exams warn per section.
      const windowEnd = sec?.window?.ends_at ?? deadlineAt;
      const windowStart = sec?.window?.starts_at ?? state.attempt.started_at;
      if (windowEnd) {
        const total = Date.parse(windowEnd) - Date.parse(windowStart);
        const left = clock.msUntil(windowEnd);
        const scope = sec ? `${sec.title}` : 'the exam';
        const tag = sec?.id ?? 'exam';
        const finalMs = policies.warnings.final_minutes * 60_000;
        if (policies.warnings.final_minutes > 0 && left > 0 && left <= finalMs && !warned.current.has(`${tag}:final`)) {
          warned.current.add(`${tag}:final`);
          warned.current.add(`${tag}:half`);
          const mins = Math.max(1, Math.ceil(left / 60_000));
          showBanner('warning', `${mins} ${mins === 1 ? 'minute' : 'minutes'} remaining for ${scope}.`);
        } else if (policies.warnings.halfway && total > 0 && left > 0 && left <= total / 2 && !warned.current.has(`${tag}:half`)) {
          warned.current.add(`${tag}:half`);
          showBanner('info', `Half of the time for ${scope} has passed.`);
        }
      }
    }, 500);
    return () => window.clearInterval(id);
  }, [clock, deadlineAt, handleSectionExpired, handleTimeUp, policies, refreshState, showBanner, state, waiting]);

  // ---- session takeover --------------------------------------------------------------

  const takeOver = useCallback(async () => {
    setTakeoverError(null);
    try {
      await api.takeover();
      const s = await refreshState();
      if (s && s.session?.is_current === false) {
        setTakeoverError('This window still does not hold the session. Please try again.');
        return;
      }
      setSessionLost(false);
      queue.resume();
      if (currentRef.current) enqueueNavigate(currentRef.current);
    } catch (err) {
      setTakeoverError(errorMessage(err));
    }
  }, [api, enqueueNavigate, queue, refreshState]);

  // ---- integrity + telemetry ------------------------------------------------------

  const events = useEventLog(api, !api.preview && !!state && !sessionLost);
  const integrityLimit = state?.integrity ?? state?.exam.policies.integrity;
  useIntegrity({
    api,
    clock,
    enabled: !api.preview && !!state && !sessionLost,
    debounceMs: integrityLimit?.debounce_ms ?? 1500,
    onResult: (r) => {
      if (r.action === 'none') return; // duplicate period already counted
      if (r.action === 'auto_submitted') {
        queue.discardPersisted();
        goReceipt();
        return;
      }
      setIntegrityNotice(r);
    },
  });

  const openInstructions = useCallback(() => {
    events.log('instructions_opened', currentRef.current ? { question_key: currentRef.current } : {});
    setDialog('instructions');
  }, [events]);

  const toggleCalculator = useCallback(() => {
    setCalculatorOpen((open) => {
      if (!open) events.log('calculator_opened', currentRef.current ? { question_key: currentRef.current } : {});
      return !open;
    });
  }, [events]);

  // Warn before the tab is closed while answers are still unsynced.
  useEffect(() => {
    if (api.preview) return;
    const handler = (e: BeforeUnloadEvent) => {
      if (queue.getSnapshot().status.unsynced > 0) {
        e.preventDefault();
        e.returnValue = '';
      }
    };
    window.addEventListener('beforeunload', handler);
    return () => window.removeEventListener('beforeunload', handler);
  }, [api, queue]);

  // Resync the clock + state when the student comes back to the page.
  useEffect(() => {
    if (!state) return;
    const onVisible = () => {
      if (document.visibilityState === 'visible') void sync();
    };
    document.addEventListener('visibilitychange', onVisible);
    return () => document.removeEventListener('visibilitychange', onVisible);
  }, [state, sync]);

  return {
    api,
    state,
    loadError,
    paper,
    policies,
    accessible,
    navCtx,
    currentKey,
    currentQuestion,
    currentSection,
    activeSection: active,
    sectional,
    waiting,
    clock,
    deadlineAt,
    queue,
    saveStatus: snapshot.status,
    responseOf,
    stateOf,
    clearNonce,
    dialog,
    setDialog,
    banner,
    dismissBanner: () => setBanner(null),
    showBanner,
    sessionLost,
    takeoverError,
    takeOver,
    integrityNotice,
    dismissIntegrity: () => setIntegrityNotice(null),
    integrityLimit,
    submitState,
    openSubmit,
    finalizeSubmit,
    previewDone,
    calculatorOpen,
    toggleCalculator,
    closeCalculator: () => setCalculatorOpen(false),
    paletteOpen,
    setPaletteOpen,
    finishSectionId,
    confirmFinishSection,
    openInstructions,
    openQuestion,
    saveAndNext,
    markAndNext,
    back,
    clearResponse,
    selectSection,
    refreshState,
    sectionKeysOf: (id: string) => (paper ? sectionKeys(paper, id) : []),
    canGoBack: !!navCtx && !!currentKey && previousTarget(navCtx, currentKey) !== null,
  };
}

export type ConsoleController = ReturnType<typeof useConsole>;

function navContext(s: ConsoleState, accessibleKeys: string[]): NavContext {
  return {
    paper: s.paper,
    accessible: new Set(accessibleKeys),
    mode: s.exam.policies.navigation.mode,
    sectional: !!s.exam.timing.sectional_timing,
    furthestIndex: s.nav.furthest_index ?? 0,
  };
}

function readPersisted(attemptId: string) {
  try {
    const raw = localStorage.getItem(`paperline.unsynced.${attemptId}`);
    return raw ? (JSON.parse(raw) as Record<string, PersistedEdit>) : {};
  } catch {
    return {};
  }
}

export { EMPTY_RESPONSE };
