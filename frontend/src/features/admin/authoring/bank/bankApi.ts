/** Client for the V2 question-bank endpoints (verification, filters, bulk operations). */
import { api } from '@/lib/api';
import type { QuestionBrief } from '../types';

export type Verification = 'unverified' | 'verified' | 'needs_review';
export type QuestionSource = 'manual' | 'import' | 'ai_import';

export const VERIFICATION_LABELS: Record<Verification, string> = {
  unverified: 'Unverified',
  verified: 'Verified',
  needs_review: 'Needs review',
};

export const SOURCE_LABELS: Record<QuestionSource, string> = {
  manual: 'Written here',
  import: 'ZIP import',
  ai_import: 'ZIP import (AI)',
};

export interface VerificationInfo {
  status: Verification;
  verified_by: string | null;
  verified_at: string | null;
  note: string;
  source: QuestionSource;
}

export interface BankRow extends QuestionBrief {
  verification_status: Verification;
  verification: VerificationInfo;
  source: QuestionSource;
  has_image: boolean;
  has_solution: boolean;
  has_duplicates?: boolean;
  possible_duplicates?: { id: string; external_id: string; title: string; is_archived: boolean; verification_status: Verification }[];
}

export interface BankFilters {
  q: string;
  type: string;
  difficulty: string;
  topic: string;
  preset: string;
  verification: string;
  source: string;
  has_image: string; // '' | '1' | '0'
  has_solution: string;
  in_exam: string;
  duplicates: string;
  external_prefix: string;
  updated_after: string; // yyyy-mm-dd
  updated_before: string;
  archived: boolean;
  sort: string;
}

export const EMPTY_FILTERS: BankFilters = {
  q: '', type: '', difficulty: '', topic: '', preset: '', verification: '', source: '', has_image: '', has_solution: '',
  in_exam: '', duplicates: '', external_prefix: '', updated_after: '', updated_before: '', archived: false, sort: '-updated',
};

export const SORTS: { value: string; label: string }[] = [
  { value: '-updated', label: 'Recently updated' },
  { value: 'updated', label: 'Least recently updated' },
  { value: '-created', label: 'Newest first' },
  { value: 'title', label: 'Title A–Z' },
  { value: '-title', label: 'Title Z–A' },
  { value: 'type', label: 'Type' },
  { value: 'difficulty', label: 'Difficulty' },
  { value: 'verification', label: 'Verification status' },
  { value: 'external_id', label: 'External ID' },
];

/** Number of filters that differ from the defaults (shown on the "More filters" toggle). */
export function activeAdvancedCount(f: BankFilters): number {
  return [f.verification, f.source, f.has_image, f.has_solution, f.in_exam, f.duplicates, f.external_prefix, f.updated_after, f.updated_before]
    .filter(Boolean).length;
}

export function hasAnyFilter(f: BankFilters): boolean {
  return Boolean(f.q || f.type || f.difficulty || f.topic || f.preset || activeAdvancedCount(f) > 0);
}

export function buildQuery(f: BankFilters, limit: number, offset: number): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(f)) {
    if (k === 'archived' || k === 'sort') continue;
    if (v) p.set(k, String(v));
  }
  if (f.archived) p.set('archived', '1');
  if (f.sort && f.sort !== '-updated') p.set('sort', f.sort);
  p.set('limit', String(limit));
  p.set('offset', String(offset));
  return p.toString();
}

export type BulkAction =
  | 'set_preset' | 'set_difficulty' | 'add_topics' | 'remove_topics' | 'set_estimated_time'
  | 'set_verification' | 'archive' | 'unarchive' | 'duplicate';

export interface BulkItemResult {
  id: string;
  ok: boolean;
  code?: string;
  message?: string;
  new_id?: string;
}

export interface BulkResult {
  action: BulkAction;
  atomic: boolean;
  applied: boolean;
  succeeded: number;
  failed: number;
  results: BulkItemResult[];
}

export const bankApi = {
  list: (f: BankFilters, limit: number, offset: number, signal?: AbortSignal) =>
    api.get<{ count: number; results: BankRow[] }>(`/api/admin/questions?${buildQuery(f, limit, offset)}`, signal),
  get: (id: string) => api.get<BankRow>(`/api/admin/questions/${id}`),
  verify: (id: string, status: Verification, note: string) =>
    api.post<BankRow>(`/api/admin/questions/${id}/verify`, { status, note }),
  bulk: (question_ids: string[], action: BulkAction, value?: unknown, atomic = true) =>
    api.post<BulkResult>('/api/admin/questions/bulk', { question_ids, action, value, atomic }),
};
