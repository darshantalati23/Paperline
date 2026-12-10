import { api } from '@/lib/api';
import type { QuestionDefinition, QuestionType, ResponsePayload } from '@/lib/types';

const BASE = '/api/student/learning';

export type EntryReason = 'incorrect' | 'partial' | 'unanswered_high_time' | 'bookmark';
export type EntryStatus = 'open' | 'mastered';

export interface NotebookEntry {
  id: number;
  exam: { id: string; title: string };
  attempt_id: string;
  question_key: string;
  number: number | null;
  reason: EntryReason;
  status: EntryStatus;
  bookmarked: boolean;
  note: string;
  tags: string[];
  topics: string[];
  difficulty: string;
  type: QuestionType;
  content_md: string;
  definition: QuestionDefinition | Record<string, never>;
  group: { title: string; content_md: string } | null;
  your_response: ResponsePayload;
  score: string | null;
  max_score: string | null;
  classification: string | null;
  time_spent_seconds: number | null;
  correct_answer: string;
  solution_md: string;
  recurrence: number;
  created_at: string;
  mastered_at: string | null;
}

export interface Feedback {
  payload: ResponsePayload;
  score: string;
  score_display: string;
  max_score_display: string;
  classification: string;
  explanation: string;
  correct_answer: string;
  solution_md: string;
  tries: number;
}

export interface PracticeQuestion {
  ref: string;
  number: number;
  unavailable?: boolean;
  exam_title?: string;
  type?: QuestionType;
  content_md?: string;
  definition?: QuestionDefinition;
  group?: { title: string; content_md: string } | null;
  marking_summary?: string;
  feedback?: Feedback | null;
}

export interface PracticeSession {
  id: number;
  title: string;
  source: string;
  created_at: string;
  completed_at: string | null;
  formative_note: string;
  questions: PracticeQuestion[];
}

export interface PracticeRow {
  id: number;
  title: string;
  source: string;
  questions: number;
  answered: number;
  created_at: string;
  completed_at: string | null;
}

export interface TopicRow {
  topic: string;
  open_entries: number;
}

export const learningApi = {
  notebook: (signal?: AbortSignal) => api.get<{ results: NotebookEntry[]; count: number }>(`${BASE}/notebook`, signal),
  sync: () => api.post<{ added: number }>(`${BASE}/notebook/sync`),
  update: (id: number, body: Partial<Pick<NotebookEntry, 'note' | 'tags' | 'status' | 'bookmarked'>>) =>
    api.patch<NotebookEntry>(`${BASE}/notebook/${id}`, body),
  remove: (id: number) => api.del<void>(`${BASE}/notebook/${id}`),
  topics: (signal?: AbortSignal) => api.get<{ topics: TopicRow[] }>(`${BASE}/topics`, signal),
  practiceList: (signal?: AbortSignal) => api.get<{ results: PracticeRow[] }>(`${BASE}/practice`, signal),
  practiceCreate: (body: { entry_ids?: number[]; topics?: string[]; count?: number }) =>
    api.post<PracticeSession>(`${BASE}/practice`, body),
  practice: (id: string | number, signal?: AbortSignal) => api.get<PracticeSession>(`${BASE}/practice/${id}`, signal),
  answer: (id: number, ref: string, payload: ResponsePayload) =>
    api.post<Feedback>(`${BASE}/practice/${id}/answer`, { ref, payload }),
  complete: (id: number) => api.post<PracticeSession>(`${BASE}/practice/${id}/complete`),
};

export const REASON_LABEL: Record<EntryReason, string> = {
  incorrect: 'Incorrect',
  partial: 'Partially correct',
  unanswered_high_time: 'Unanswered after a long look',
  bookmark: 'Bookmarked',
};

export const CLASS_LABEL: Record<string, string> = {
  correct: 'Correct',
  incorrect: 'Incorrect',
  partial: 'Partially correct',
  unanswered: 'Unanswered',
};

interface Opt { id: string; label?: string; content_md?: string }

/** Plain-text rendering of a stored response using the labels the student saw. */
export function describeResponse(type: QuestionType | undefined, def: unknown, payload: ResponsePayload): string {
  if (!payload) return 'No answer';
  const d = (def ?? {}) as { options?: Opt[]; left?: Opt[]; right?: Opt[]; items?: Opt[]; fields?: { id: string; label: string }[] };
  const label = (list: Opt[] | undefined, id: string) => {
    const o = list?.find((x) => x.id === id);
    return o?.label ?? o?.content_md ?? id;
  };
  if ('selected' in payload) {
    const ids = Array.isArray(payload.selected) ? payload.selected : [payload.selected];
    return ids.map((i) => label(d.options, i)).join(', ');
  }
  if ('value' in payload) {
    if (typeof payload.value === 'boolean') return payload.value ? 'True' : 'False';
    return payload.value || 'No answer';
  }
  if ('pairs' in payload) {
    return Object.entries(payload.pairs).map(([l, r]) => `${label(d.left, l)} → ${label(d.right, r)}`).join('; ');
  }
  if ('order' in payload) return payload.order.map((i) => label(d.items, i)).join(' → ');
  if ('values' in payload) {
    return Object.entries(payload.values)
      .map(([k, v]) => `${d.fields?.find((f) => f.id === k)?.label ?? k}: ${v}`)
      .join('; ');
  }
  void type;
  return '—';
}
