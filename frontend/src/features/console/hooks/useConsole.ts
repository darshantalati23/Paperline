/**
 * The console controller: loads state, owns navigation, timing, session and
 * submit flows, and exposes plain data + actions to the presentational
 * components. Persistence of answers is delegated to the SaveQueue
 * (see autosave/saveQueue.ts) and time to ServerClock.
 *
 * Exam engine V2 additions live here too: invigilator pause, adjusted
 * deadlines, per-question timers, read-only revisits, response limits,
 * optional-section choice, warning milestones, heartbeats and announcements.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { useAuth } from '@/features/auth/AuthContext';
import { ApiError, errorMessage } from '@/lib/api';
import type { PaperQuestion, PaperSection } from '@/lib/types';
import { clearSessionToken, type ConsoleApi } from '../api/consoleApi';
import { loadUnsynced, type QueueNotice } from '../autosave/saveQueue';
import { activeSection, canOpen, firstOpenInSection, nextTarget, previousTarget, sectionKeys, type NavContext } from '../logic/navigation';
import { blockedExplanation, blockingLimit, nodeLimits, questionPolicy, type NodeLimit } from '../logic/limits';
import { newOpId } from '../logic/payload';
import { deriveQuestionState } from '../logic/questionState';
import { freezeTimer, startTimer, timerLeftMs, timersFromState, type TimerMap } from '../logic/timers';
import { EMPTY_RESPONSE, type ConsoleView, type LocalResponse, type QuestionStateName, type TelemetryKind, type VisibilityResult } from '../types';
import { useAnnouncements } from './useAnnouncements';
import { useAutosave } from './useAutosave';
import { useEventLog } from './useEventLog';
import { useHeartbeat } from './useHeartbeat';
import { useIntegrity } from './useIntegrity';
import { useServerClock } from './useServerClock';
import { useWindowSignals } from './useWindowSignals';

export type DialogName = 'instructions' | 'submit' | 'submit-final' | 'finish-section' | 'time-up' | 'announcements' | 'choice-confirm' | null;

export interface Banner {
  id: number;
  kind: 'info' | 'warning' | 'error';
  text: string;
}

/** Why the current question cannot be edited (null = editable). */
export type InputLock = null | { reason: 'locked' | 'read_only' | 'expired' | 'limit' | 'paused'; message: string };

const EMPTY_LOCAL: LocalResponse = { payload: null, marked: false, visited: false, locked: false, unsynced: false };
const PAUSE_POLL_MS = 4000;

function minutesText(seconds: number): string {
  const m = Math.round(Math.abs(seconds) / 60);
  if (m >= 1) return `${m} min`;
  return `${Math.round(Math.abs(seconds))} s`;
}

export function useConsole(api: ConsoleApi) {
  const navigate = useNavigate();
  const { user } = useAuth();
  const userId = user?.id ?? null;
  const [state, setState] = useState<ConsoleView | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [currentKey, setCurrentKey] = useState<string | null>(null);
  const [dialog, setDialogRaw] = useState<DialogName>(null);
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
  // V2
  const [pausedAt, setPausedAt] = useState<string | null>(null);
  const [adjustSeconds, setAdjustSeconds] = useState(0);
  const [readOnlyKeys, setReadOnlyKeys] = useState<ReadonlySet<string>>(new Set());
  const [expiredKeys, setExpiredKeys] = useState<ReadonlySet<string>>(new Set());
  const [choiceOpen, setChoiceOpen] = useState(false);
  const [choiceState, setChoiceState] = useState<{ busy: boolean; error: string | null; pick: string[] }>({ busy: false, error: null, pick: [] });
  const [closeNotice, setCloseNotice] = useState<{ unsynced: number } | null>(null);

  // Refs mirror state for async callbacks that must see the latest values.
  const stateRef = useRef<ConsoleView | null>(null);
  const currentRef = useRef<string | null>(null);
  const restoredRef = useRef(false);
  const timeUpRef = useRef(false);
  const submitOpRef = useRef<string>(newOpId());
  const bannerSeq = useRef(0);
  const navChain = useRef<Promise<void>>(Promise.resolve());
  const sectionExpiredFor = useRef<string | null>(null);
  const warned = useRef<Set<string>>(new Set());
  const refreshingWaiting = useRef(false);
  const deadlineRef = useRef<string | null>(null);
  const pausedRef = useRef<string | null>(null);
  const dialogRef = useRef<DialogName>(null);
  const timersRef = useRef<TimerMap>({});
  const expiryHandled = useRef<Set<string>>(new Set());
  const leftReadOnly = useRef<Set<string>>(new Set());
  const logRef = useRef<(kind: TelemetryKind, extra?: { question_key?: string; payload?: Record<string, unknown> }) => void>(() => undefined);

  const showBanner = useCallback((kind: Banner['kind'], text: string) => {
    setBanner({ id: ++bannerSeq.current, kind, text });
  }, []);

  const setDialog = useCallback((d: DialogName) => {
    if (dialogRef.current === 'instructions' && d !== 'instructions') {
      logRef.current('instructions_closed', currentRef.current ? { question_key: currentRef.current } : {});
    }
    dialogRef.current = d;
    setDialogRaw(d);
  }, []);

  const goReceipt = useCallback(() => {
    navigate(`/attempt/${api.attemptId}/receipt`, { replace: true });
  }, [api, navigate]);

  // ---- autosave -------------------------------------------------------------

  const refreshRef = useRef<() => Promise<ConsoleView | null>>(async () => null);

  const setPaused = useCallback((at: string | null) => {
    pausedRef.current = at;
    setPausedAt(at);
  }, []);

  /** The server reported a pause (409 attempt_paused or the clock): freeze the UI, keep edits queued. */
  const handlePaused = useRef<(at: string | null) => void>(() => undefined);

  const onQueueNotice = useCallback(
    (n: QueueNotice) => {
      if (n.kind === 'superseded') setSessionLost(true);
      else if (n.kind === 'closed') {
        if (api.preview) return;
        void refreshRef.current().then(() => leaveRef.current());
      } else if (n.kind === 'paused') {
        handlePaused.current(n.pausedAt);
      } else {
        showBanner('error', n.message || 'That answer could not be saved.');
        void refreshRef.current();
      }
    },
    [api, showBanner],
  );
  const { queue, snapshot } = useAutosave(api, userId, onQueueNotice);

  /**
   * The attempt is over: go to the receipt. If the server never confirmed some answers, say so first
   * instead of silently showing a receipt; the local copies are discarded once the student has seen it.
   */
  const leaveToReceipt = useCallback(() => {
    queue.halt();
    const unsynced = queue.getSnapshot().status.unsynced;
    if (unsynced > 0 && !api.preview) {
      setDialog(null);
      setCloseNotice({ unsynced });
      return;
    }
    queue.discardPersisted();
    clearSessionToken(api.attemptId);
    goReceipt();
  }, [api, goReceipt, queue, setDialog]);
  const leaveRef = useRef(leaveToReceipt);
  useEffect(() => {
    leaveRef.current = leaveToReceipt;
  }, [leaveToReceipt]);

  const confirmCloseNotice = useCallback(() => {
    queue.discardPersisted();
    clearSessionToken(api.attemptId);
    setCloseNotice(null);
    goReceipt();
  }, [api, goReceipt, queue]);

  // ---- clock ------------------------------------------------------------------

  const commitDeadline = useCallback((iso: string | null) => {
    deadlineRef.current = iso;
    setDeadlineAt((prev) => (prev === iso ? prev : iso));
  }, []);

  const onClock = useCallback(
    (r: { server_now: string; status: string; deadline_at: string | null; current_section_id?: string | null; section_states?: Record<string, string>; paused?: boolean; paused_at?: string | null }) => {
      if (!api.preview && r.status !== 'in_progress') {
        leaveRef.current();
        return;
      }
      if (r.paused) {
        if (!pausedRef.current) handlePaused.current(r.paused_at ?? r.server_now);
        return;
      }
      if (pausedRef.current) {
        // Resumed: the deadline and section windows moved. Reload everything, then lift the pause.
        void refreshRef.current();
        return;
      }
      const prev = deadlineRef.current;
      if (prev && r.deadline_at && prev !== r.deadline_at) {
        const delta = (Date.parse(r.deadline_at) - Date.parse(prev)) / 1000;
        if (Math.abs(delta) >= 1) {
          setAdjustSeconds((a) => a + delta);
          showBanner('info', `The invigilator changed your time: ${delta > 0 ? '+' : '-'}${minutesText(delta)}. The timer now follows the new deadline.`);
          warned.current.clear();
          void refreshRef.current();
        }
      }
      commitDeadline(r.deadline_at);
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
    [api, commitDeadline, showBanner],
  );
  const { clock, sync } = useServerClock(api, !!state, onClock, pausedAt ? PAUSE_POLL_MS : 15_000);

  // ---- state loading ----------------------------------------------------------

  const pickCurrent = useCallback((s: ConsoleView, prev: string | null): string | null => {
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
          if (pausedRef.current) return; // re-sent after the resume
          try {
            await api.navigate(key, opId);
            return;
          } catch (err) {
            if (err instanceof ApiError && !err.isTransient) {
              if (err.code === 'attempt_paused') {
                handlePaused.current((err.details as { paused_at?: string } | undefined)?.paused_at ?? null);
              } else if (err.code === 'navigation_forbidden' || err.code === 'section_locked' || err.code === 'section_not_selected' || err.code === 'question_locked') {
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
    (s: ConsoleView, initial: boolean) => {
      stateRef.current = s;
      if (!api.preview && s.attempt.status === 'submitted') {
        leaveRef.current();
        return;
      }
      queue.adoptServer(s.responses ?? {});
      setState(s);

      // --- pause / resume
      const wasPaused = pausedRef.current !== null;
      const nowPaused = !!s.attempt.paused;
      // --- deadline (moves on resume and on admin adjustment)
      const prevDeadline = deadlineRef.current;
      commitDeadline(s.attempt.deadline_at);
      if (!initial && !wasPaused && !nowPaused && prevDeadline && s.attempt.deadline_at && prevDeadline !== s.attempt.deadline_at) {
        const delta = (Date.parse(s.attempt.deadline_at) - Date.parse(prevDeadline)) / 1000;
        if (Math.abs(delta) >= 1) {
          setAdjustSeconds((a) => a + delta);
          showBanner('info', `The invigilator changed your time: ${delta > 0 ? '+' : '-'}${minutesText(delta)}. The timer now follows the new deadline.`);
          warned.current.clear();
        }
      }
      setPaused(nowPaused ? s.attempt.paused_at ?? s.server_now : null);
      if (nowPaused) queue.hold();

      const current = s.session?.is_current !== false;
      setSessionLost(!current);

      const next = pickCurrent(s, currentRef.current);
      const changed = next !== currentRef.current;
      currentRef.current = next;
      setCurrentKey(next);
      if (next) queue.markVisited(next);

      // --- V2 per-question state: timers, read-only revisits, section choice
      timersRef.current = timersFromState(s.question_timers, next, s.nav.current_question, Date.parse(s.server_now), clock.now());
      const expired = new Set(Object.entries(s.question_timers ?? {}).filter(([, t]) => t.expired).map(([k]) => k));
      expired.forEach((k) => expiryHandled.current.add(k));
      setExpiredKeys(expired);
      setReadOnlyKeys(new Set([...(s.nav.read_only_question_keys ?? []), ...leftReadOnly.current]));
      if (s.choice?.pending) {
        if (initial) setChoiceOpen(true);
      } else setChoiceOpen(false);

      if (wasPaused && !nowPaused) {
        queue.releaseHold();
        showBanner('info', 'The invigilator resumed your exam. The timer continues from where it stopped.');
        if (next && current) enqueueNavigate(next);
      } else if (next && current && !nowPaused && (initial || changed)) {
        // Navigation records are writes: they need the current session token.
        enqueueNavigate(next);
      }

      // Re-send edits that survived a crash/refresh: only while the attempt can still accept them.
      const writable = current && !nowPaused && s.attempt.status === 'in_progress' && clock.msUntil(s.attempt.deadline_at) > 0;
      if (!restoredRef.current && writable) {
        restoredRef.current = true;
        // Only questions that are part of this paper can be restored (never stale or foreign keys).
        const stored = api.preview || userId === null ? {} : loadUnsynced(userId, api.attemptId);
        const persisted = Object.fromEntries(Object.entries(stored).filter(([k]) => k in s.paper.questions));
        const restored = queue.restore(persisted);
        if (restored > 0) showBanner('info', `Restored ${restored} unsaved ${restored === 1 ? 'answer' : 'answers'} from this device and re-sending.`);
      }
    },
    [api, clock, commitDeadline, enqueueNavigate, pickCurrent, queue, setPaused, showBanner, userId],
  );

  const refreshState = useCallback(async (): Promise<ConsoleView | null> => {
    try {
      const t0 = performance.now();
      const s = (await api.loadState()) as ConsoleView;
      clock.sync(s.server_now, t0, performance.now());
      applyState(s, false);
      return s;
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        // attempt_closed, or similar
        if (!api.preview) leaveRef.current();
      }
      return null;
    }
  }, [api, applyState, clock]);
  useEffect(() => {
    refreshRef.current = refreshState;
  }, [refreshState]);

  useEffect(() => {
    handlePaused.current = (at) => {
      if (!pausedRef.current) {
        setPaused(at ?? clock.nowIso());
        queue.hold();
        // Stop the open question's countdown at the pause instant.
        freezeTimer(timersRef.current, currentRef.current, at ? Date.parse(at) : clock.now());
      }
    };
  }, [clock, queue, setPaused]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const t0 = performance.now();
        const s = (await api.loadState()) as ConsoleView;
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
  const choice = state?.choice ?? null;
  const choicePending = !!choice?.pending;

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
    if (!paper || active || state?.attempt.status === 'submitted' || state?.choice?.pending) return null;
    const upcoming = paper.sections.find((s) => s.state === 'upcoming');
    const finished = paper.sections.filter((s) => s.state === 'finished' || s.state === 'locked');
    return { upcoming: upcoming ?? null, startsAt: upcoming?.window?.starts_at ?? null, finishedTitles: finished.map((s) => s.title) };
  }, [paper, active, state]);

  // Response limits (live: counts local answers, including edits the server has not confirmed yet).
  const limits: NodeLimit[] = useMemo(
    () => (state ? nodeLimits(state, (k) => responseOf(k).payload !== null) : []),
    [state, responseOf],
  );

  /** Why the question cannot be edited right now (null: editable). */
  const lockOf = useCallback(
    (key: string | null): InputLock => {
      if (!key || !paper) return null;
      const q = paper.questions[key];
      if (!q) return null;
      if (pausedAt) return { reason: 'paused', message: 'The exam is paused by the invigilator.' };
      if (responseOf(key).locked) return { reason: 'locked', message: 'This answer has been submitted and is locked. It can no longer be changed.' };
      if (expiredKeys.has(key)) return { reason: 'expired', message: 'The time for this question has ended. You can still read it, but you can no longer answer it.' };
      if (readOnlyKeys.has(key)) return { reason: 'read_only', message: 'You have already left this question, so it is view-only. Answers to revisited questions can no longer be changed in this exam.' };
      const block = blockingLimit(limits, q, responseOf(key).payload !== null);
      if (block) return { reason: 'limit', message: blockedExplanation(block) };
      return null;
    },
    [expiredKeys, limits, paper, pausedAt, readOnlyKeys, responseOf],
  );

  // ---- navigation actions ------------------------------------------------------

  const currentRevisitPolicy = !!(paper && currentQuestion && questionPolicy(paper, currentQuestion)?.read_only_revisit);
  // Under forward-only / lock-on-commit / read-only revisits the server refuses writes once we leave a question.
  const strictFlush = !!policies && (policies.navigation.mode === 'forward_only' || policies.navigation.lock_on_commit || currentRevisitPolicy);

  const moveTo = useCallback(
    async (key: string): Promise<boolean> => {
      if (!key || key === currentRef.current) return true;
      if (pausedRef.current) return false;
      // Writes for the question being left must reach the server first: under forward-only /
      // lock-on-commit / read-only revisit the server would refuse them once we have moved on.
      const synced = await queue.flush(strictFlush ? 6000 : 1500);
      if (!synced && strictFlush) {
        showBanner('error', 'Your answer could not be saved yet, so you cannot leave this question. Check your connection and try again.');
        return false;
      }
      const s = stateRef.current;
      const leaving = currentRef.current;
      const now = pausedRef.current ? Date.parse(pausedRef.current) : clock.now();
      if (leaving) {
        freezeTimer(timersRef.current, leaving, now);
        const lq = s?.paper.questions[leaving];
        if (s && lq && questionPolicy(s.paper, lq)?.read_only_revisit) {
          leftReadOnly.current.add(leaving);
          setReadOnlyKeys((prev) => new Set([...prev, leaving]));
        }
      }
      currentRef.current = key;
      setCurrentKey(key);
      startTimer(timersRef.current, key, now);
      queue.markVisited(key);
      enqueueNavigate(key);
      return true;
    },
    [clock, enqueueNavigate, queue, showBanner, strictFlush],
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
    [moveTo, navCtx, queue, setDialog, showBanner, strictFlush],
  );

  const saveAndNext = useCallback(async () => {
    const key = currentRef.current;
    if (!key || !policies) return;
    // Under lock-on-commit, Save & Next is the commit point: the answer becomes final.
    if (policies.navigation.lock_on_commit && !lockOf(key)) queue.edit(key, {}, { commit: true });
    await afterNext(key);
  }, [afterNext, lockOf, policies, queue]);

  const markAndNext = useCallback(async () => {
    const key = currentRef.current;
    if (!key) return;
    // A review mark is a write: not possible on a view-only question (only moving on).
    const lock = lockOf(key);
    if (!lock || lock.reason === 'limit') {
      const cur = queue.getSnapshot().responses[key];
      queue.edit(key, { marked: !(cur?.marked ?? false) });
    }
    await afterNext(key);
  }, [afterNext, lockOf, queue]);

  const back = useCallback(async () => {
    const key = currentRef.current;
    if (!key || !navCtx) return;
    const prev = previousTarget(navCtx, key);
    if (prev) await moveTo(prev);
  }, [moveTo, navCtx]);

  const clearResponse = useCallback(() => {
    const key = currentRef.current;
    if (!key) return;
    const lock = lockOf(key);
    if (lock && lock.reason !== 'limit') return;
    queue.edit(key, { payload: null });
    setClearNonce((n) => ({ ...n, [key]: (n[key] ?? 0) + 1 }));
  }, [lockOf, queue]);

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
      if (err instanceof ApiError && err.code === 'attempt_paused') handlePaused.current((err.details as { paused_at?: string } | undefined)?.paused_at ?? null);
      else showBanner('error', errorMessage(err));
    }
    const s = await refreshState();
    const key = currentRef.current;
    if (s && key) enqueueNavigate(key);
    setFinishSectionId(null);
  }, [api, enqueueNavigate, finishSectionId, queue, refreshState, setDialog, showBanner]);

  // ---- optional sections ---------------------------------------------------------

  const togglePick = useCallback(
    (id: string) => {
      setChoiceState((c) => {
        const have = c.pick.includes(id);
        const want = choice?.choose ?? 0;
        if (have) return { ...c, error: null, pick: c.pick.filter((x) => x !== id) };
        if (c.pick.length >= want) return { ...c, error: null, pick: want === 1 ? [id] : c.pick };
        return { ...c, error: null, pick: [...c.pick, id] };
      });
    },
    [choice],
  );

  const confirmChoice = useCallback(async () => {
    const ids = choiceState.pick;
    setChoiceState((c) => ({ ...c, busy: true, error: null }));
    try {
      await queue.flush(2000);
      await api.selectSections(ids);
      setDialog(null);
      setChoiceState({ busy: false, error: null, pick: [] });
      await refreshState();
      showBanner('info', 'Your section choice is recorded. It is final.');
    } catch (err) {
      setDialog(null);
      if (err instanceof ApiError && err.code === 'attempt_paused') {
        handlePaused.current((err.details as { paused_at?: string } | undefined)?.paused_at ?? null);
        setChoiceState((c) => ({ ...c, busy: false, error: 'The exam is paused. Try again after it resumes.' }));
      } else {
        setChoiceState((c) => ({ ...c, busy: false, error: errorMessage(err) }));
        if (err instanceof ApiError && err.code === 'selection_final') void refreshState();
      }
    }
  }, [api, choiceState.pick, queue, refreshState, setDialog, showBanner]);

  // ---- submit ---------------------------------------------------------------------

  const openSubmit = useCallback(() => {
    void queue.flush(2500); // best effort so the summary reflects what the server has
    setSubmitState({ busy: false, error: null, unsynced: 0 });
    setDialog('submit');
  }, [queue, setDialog]);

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
        // Anything still unsynced was never confirmed by the server: say so instead of claiming success.
        leaveRef.current();
      } catch (err) {
        if (err instanceof ApiError && err.code === 'attempt_closed') {
          leaveRef.current();
          return;
        }
        setSubmitState({ busy: false, error: errorMessage(err), unsynced: 0 });
        if (timeUpRef.current) window.setTimeout(() => void finalizeSubmit({ force: true }), 3000);
      }
    },
    [api, queue, setDialog],
  );

  // ---- time: expiry, section expiry, question timers, warnings ----------------------

  const handleTimeUp = useCallback(() => {
    if (api.preview) {
      showBanner('warning', 'Time is up. In a real attempt the exam would be submitted automatically now.');
      return;
    }
    setDialog('time-up');
    void finalizeSubmit({ force: true });
  }, [api, finalizeSubmit, setDialog, showBanner]);

  const handleSectionExpired = useCallback(async () => {
    showBanner('warning', 'Time for this section is over. Moving on…');
    await queue.flush(2000);
    for (let i = 0; i < 10; i++) {
      const s = await refreshState();
      if (s && activeSection(s.paper)?.id !== sectionExpiredFor.current) return;
      await new Promise((r) => setTimeout(r, 1000));
    }
  }, [queue, refreshState, showBanner]);

  /** The open question's own timer reached zero: it becomes read-only and the console moves on. */
  const handleQuestionTimeUp = useCallback(
    async (key: string) => {
      setExpiredKeys((prev) => new Set([...prev, key]));
      const s = stateRef.current;
      if (!s) return;
      await queue.flush(1500);
      const ctx = navContext(s, s.nav.accessible_question_keys);
      const target = nextTarget(ctx, key);
      if (target.type === 'question') {
        showBanner('warning', 'Time for this question is over. Moving to the next question.');
        if (currentRef.current === key) await moveTo(target.key);
      } else {
        showBanner('warning', 'Time for this question is over. It can no longer be answered.');
      }
    },
    [moveTo, queue, showBanner],
  );

  const questionTimerLeftMs = useCallback(
    (key: string | null): number | null => {
      const now = pausedRef.current ? Date.parse(pausedRef.current) : clock.now();
      if (key && expiredKeys.has(key)) return 0;
      return timerLeftMs(timersRef.current, key, now);
    },
    [clock, expiredKeys],
  );

  const milestones = state?.warnings?.milestones;

  useEffect(() => {
    if (!state || !policies) return;
    const id = window.setInterval(() => {
      if (pausedRef.current) return; // the clock is frozen: no deadlines, expiries or warnings
      const dl = deadlineRef.current;
      const examLeft = clock.msUntil(dl);
      if (examLeft <= 0 && !timeUpRef.current && dl) {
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

      // Per-question timer of the open question.
      const ck = currentRef.current;
      if (ck && !timeUpRef.current && !expiryHandled.current.has(ck)) {
        const left = timerLeftMs(timersRef.current, ck, clock.now());
        if (left !== null && left <= 0) {
          expiryHandled.current.add(ck);
          void handleQuestionTimeUp(ck);
        }
      }

      // Non-blocking time warnings, once per window. Sectional exams warn per section.
      const serverMilestones = !sectional && milestones && milestones.length > 0;
      const windowEnd = sec?.window?.ends_at ?? dl;
      const windowStart = sec?.window?.starts_at ?? state.attempt.started_at;
      if (serverMilestones) {
        for (const m of milestones!) {
          const sinceMs = clock.now() - Date.parse(m.at);
          const tag = `ms:${m.at}`;
          if (sinceMs >= 0 && sinceMs <= 90_000 && !warned.current.has(tag) && !timeUpRef.current) {
            warned.current.add(tag);
            if (m.kind === 'halfway') showBanner('info', 'Half of the time for the exam has passed.');
            else {
              const mins = Math.max(1, Math.ceil(clock.msUntil(dl) / 60_000));
              showBanner('warning', `${mins} ${mins === 1 ? 'minute' : 'minutes'} remaining for the exam.`);
            }
          }
        }
      } else if (windowEnd) {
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
        // Extra "N minutes left" milestones the exam configured (the server lists them as absolute instants).
        for (const m of milestones ?? []) {
          if (m.kind !== 'milestone') continue;
          const sinceMs = clock.now() - Date.parse(m.at);
          const mtag = `ms:${m.at}`;
          if (sinceMs >= 0 && sinceMs <= 90_000 && !warned.current.has(mtag) && !timeUpRef.current) {
            warned.current.add(mtag);
            const mins = Math.max(1, Math.ceil(clock.msUntil(dl) / 60_000));
            showBanner('warning', `${mins} ${mins === 1 ? 'minute' : 'minutes'} remaining for the exam.`);
          }
        }
      }
    }, 500);
    return () => window.clearInterval(id);
  }, [clock, handleQuestionTimeUp, handleSectionExpired, handleTimeUp, milestones, policies, refreshState, sectional, showBanner, state, waiting]);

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
      if (currentRef.current && !pausedRef.current) enqueueNavigate(currentRef.current);
    } catch (err) {
      setTakeoverError(errorMessage(err));
    }
  }, [api, enqueueNavigate, queue, refreshState]);

  // ---- integrity + telemetry ------------------------------------------------------

  const telemetryOn = !api.preview && !!state && !sessionLost;
  const events = useEventLog(api, telemetryOn);
  useEffect(() => {
    logRef.current = events.log;
  }, [events.log]);
  const integrityLimit = state?.integrity ?? state?.exam.policies.integrity;
  useIntegrity({
    api,
    clock,
    enabled: telemetryOn,
    debounceMs: integrityLimit?.debounce_ms ?? 1500,
    onResult: (r) => {
      if (r.action === 'none') return; // duplicate period already counted
      if (r.action === 'auto_submitted') {
        leaveRef.current();
        return;
      }
      setIntegrityNotice(r);
    },
  });

  const fullscreenPolicy = state?.exam.policies.integrity.fullscreen;
  useWindowSignals({
    enabled: telemetryOn,
    logFullscreen: !!fullscreenPolicy && fullscreenPolicy !== 'off',
    log: events.log,
    getQuestionKey: () => currentRef.current,
  });

  const ann = useAnnouncements(api, telemetryOn, events.log);
  useHeartbeat({
    api,
    enabled: telemetryOn,
    getQuestionKey: () => currentRef.current,
    onAnnouncements: ann.ingest,
    onSuperseded: () => setSessionLost(true),
    onClosed: () => void refreshRef.current(),
  });

  const openInstructions = useCallback(() => {
    events.log('instructions_opened', currentRef.current ? { question_key: currentRef.current } : {});
    setDialog('instructions');
  }, [events, setDialog]);

  const calcOpenRef = useRef(false);
  const setCalculator = useCallback(
    (open: boolean) => {
      if (calcOpenRef.current === open) return;
      calcOpenRef.current = open;
      setCalculatorOpen(open);
      events.log(open ? 'calculator_opened' : 'calculator_closed', currentRef.current ? { question_key: currentRef.current } : {});
    },
    [events],
  );
  const toggleCalculator = useCallback(() => setCalculator(!calcOpenRef.current), [setCalculator]);
  const closeCalculator = useCallback(() => setCalculator(false), [setCalculator]);

  const openAnnouncements = useCallback(() => {
    setDialog('announcements');
    ann.markSeen(ann.announcements.map((a) => a.id));
  }, [ann, setDialog]);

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

  const attemptNumber = state?.attempt.number ?? 1;
  const extraSeconds = state?.attempt.extra_seconds ?? 0;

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
    closeCalculator,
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
    // --- V2
    pausedAt,
    paused: pausedAt !== null,
    attemptNumber,
    extraSeconds,
    adjustSeconds,
    lockOf,
    limits,
    questionTimerLeftMs,
    choice,
    choicePending,
    choiceOpen,
    setChoiceOpen,
    choiceState,
    togglePick,
    confirmChoice,
    closeNotice,
    confirmCloseNotice,
    announcements: ann.announcements,
    unseenAnnouncements: ann.unseen,
    markAnnouncementsSeen: ann.markSeen,
    openAnnouncements,
  };
}

export type ConsoleController = ReturnType<typeof useConsole>;

function navContext(s: ConsoleView, accessibleKeys: string[]): NavContext {
  return {
    paper: s.paper,
    accessible: new Set(accessibleKeys),
    mode: s.exam.policies.navigation.mode,
    sectional: !!s.exam.timing.sectional_timing,
    furthestIndex: s.nav.furthest_index ?? 0,
  };
}

export { EMPTY_RESPONSE };
