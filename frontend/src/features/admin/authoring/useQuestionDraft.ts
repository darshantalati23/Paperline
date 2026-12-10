/**
 * Editing session for one question with automatic saving.
 *
 * - `fields` is the local, always-current copy the editor renders.
 * - Edits accumulate in `pending` and are sent as one partial PATCH after
 *   a short pause (`SAVE_DELAY_MS`), carrying `base_revision` so a second
 *   tab cannot be silently overwritten (409 `stale_revision` -> `conflict`).
 * - Edits made while a save is in flight are kept in `pending` and sent next,
 *   so nothing typed is ever dropped. `flush()` lets callers (switching
 *   questions, leaving the page) wait for everything to be persisted.
 * - Server-derived data (issues, grading bounds, revision) is merged from
 *   each response into `question` without touching the local `fields`.
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, errorMessage } from '@/lib/api';
import { questionApi } from './client';
import type { EditableFields, Question } from './types';

export type SaveState = 'idle' | 'dirty' | 'saving' | 'saved' | 'error' | 'conflict';
const SAVE_DELAY_MS = 800;

interface Session {
  id: string;
  revision: number;
  pending: Partial<EditableFields>;
  timer: number | undefined;
  inflight: Promise<void> | null;
  conflict: boolean;
  failed: boolean;
  dead: boolean;
}

export function fieldsOf(q: Question): EditableFields {
  return {
    title: q.title,
    external_id: q.external_id,
    content_md: q.content_md,
    definition: q.definition,
    answer_key: q.answer_key,
    solution_md: q.solution_md,
    preset: q.preset?.ref ?? null,
    params_override: q.params_override,
    difficulty: q.difficulty,
    topics: q.topics,
    estimated_time_seconds: q.estimated_time_seconds,
    shuffle_options: q.shuffle_options,
    group_id: q.group_id,
  };
}

export interface QuestionDraft {
  question: Question | null;
  fields: EditableFields | null;
  loading: boolean;
  loadError: string | null;
  state: SaveState;
  saveError: string | null;
  update: (patch: Partial<EditableFields>) => void;
  /** Persist everything now. Resolves true when nothing is left unsaved. */
  flush: () => Promise<boolean>;
  retry: () => void;
  /** Discard local edits and load the latest server copy (conflict recovery). */
  reload: () => void;
}

export function useQuestionDraft(
  questionId: string | null,
  onSaved?: (q: Question) => void,
): QuestionDraft {
  const [question, setQuestion] = useState<Question | null>(null);
  const [fields, setFields] = useState<EditableFields | null>(null);
  const [loading, setLoading] = useState(Boolean(questionId));
  const [loadError, setLoadError] = useState<string | null>(null);
  const [state, setState] = useState<SaveState>('idle');
  const [saveError, setSaveError] = useState<string | null>(null);
  const [reloadTick, setReloadTick] = useState(0);
  const session = useRef<Session | null>(null);
  const onSavedRef = useRef(onSaved);
  onSavedRef.current = onSaved;

  const persist = useCallback(async (s: Session): Promise<void> => {
    window.clearTimeout(s.timer);
    while (s.inflight) await s.inflight;
    if (s.conflict || Object.keys(s.pending).length === 0) return;
    const patch = s.pending;
    s.pending = {};
    s.failed = false;
    if (!s.dead) setState('saving');
    s.inflight = (async () => {
      try {
        const saved = await questionApi.patch(s.id, { ...patch, base_revision: s.revision });
        s.revision = saved.revision;
        if (!s.dead) {
          setQuestion(saved);
          setSaveError(null);
        }
        onSavedRef.current?.(saved);
      } catch (err) {
        // Put the unsent edits back underneath anything typed since.
        s.pending = { ...patch, ...s.pending };
        if (err instanceof ApiError && err.code === 'stale_revision') {
          s.conflict = true;
          if (!s.dead) setState('conflict');
        } else {
          s.failed = true;
          if (!s.dead) {
            setState('error');
            setSaveError(errorMessage(err));
          }
        }
      }
    })();
    await s.inflight;
    s.inflight = null;
    if (s.conflict || s.failed) return;
    if (Object.keys(s.pending).length) return persist(s);
    if (!s.dead) setState('saved');
  }, []);

  // Load (or switch to) a question; flush whatever the previous one still owed.
  useEffect(() => {
    if (!questionId) {
      setQuestion(null);
      setFields(null);
      setLoading(false);
      setState('idle');
      return;
    }
    let cancelled = false;
    setLoading(true);
    setLoadError(null);
    setState('idle');
    setSaveError(null);
    questionApi.get(questionId).then(
      (q) => {
        if (cancelled) return;
        session.current = {
          id: q.id, revision: q.revision, pending: {}, timer: undefined,
          inflight: null, conflict: false, failed: false, dead: false,
        };
        setQuestion(q);
        setFields(fieldsOf(q));
        setLoading(false);
      },
      (err) => {
        if (cancelled) return;
        setLoadError(errorMessage(err));
        setLoading(false);
      },
    );
    return () => {
      cancelled = true;
      const s = session.current;
      session.current = null;
      if (s) {
        void persist(s).finally(() => (s.dead = true));
        s.dead = true;
      }
    };
  }, [questionId, reloadTick, persist]);

  const update = useCallback(
    (patch: Partial<EditableFields>) => {
      const s = session.current;
      if (!s) return;
      setFields((f) => (f ? { ...f, ...patch } : f));
      s.pending = { ...s.pending, ...patch };
      if (s.conflict) return;
      setState('dirty');
      window.clearTimeout(s.timer);
      s.timer = window.setTimeout(() => void persist(s), SAVE_DELAY_MS);
    },
    [persist],
  );

  const flush = useCallback(async () => {
    const s = session.current;
    if (!s) return true;
    await persist(s);
    return !s.conflict && !s.failed && Object.keys(s.pending).length === 0;
  }, [persist]);

  const retry = useCallback(() => {
    const s = session.current;
    if (!s) return;
    s.failed = false;
    void persist(s);
  }, [persist]);

  const reload = useCallback(() => {
    const s = session.current;
    if (s) {
      s.pending = {};
      s.conflict = false;
    }
    setReloadTick((t) => t + 1);
  }, []);

  // Warn before closing the tab while edits are unsent.
  useEffect(() => {
    if (state === 'idle' || state === 'saved') return;
    const handler = (e: BeforeUnloadEvent) => {
      e.preventDefault();
    };
    window.addEventListener('beforeunload', handler);
    return () => window.removeEventListener('beforeunload', handler);
  }, [state]);

  return { question, fields, loading, loadError, state, saveError, update, flush, retry, reload };
}
