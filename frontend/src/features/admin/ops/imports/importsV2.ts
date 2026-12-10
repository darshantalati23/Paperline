/**
 * Format 1.1 additions to the import types and API (verification, node policies, selective import,
 * prompt modes). Kept next to the import pages; the shared ops types stay as they are.
 */
import { api, ApiError } from '@/lib/api';
import { invalidateCatalogue } from '../../authoring/catalogue';
import type { Verification } from '../../authoring/bank/bankApi';
import type { CommitResult, ImportJob, QuestionEntry, TreeNode } from '../types';

export type ImportedQuestion = QuestionEntry & {
  verification_status?: Verification;
  verification_note?: string;
  generated_by?: string | null;
  source?: string | null;
  variant_key?: string | null;
  pin_position?: boolean;
};

export type NodePolicies = {
  shuffle?: boolean;
  navigation?: string;
  read_only_revisit?: boolean;
  question_timer_seconds?: number | null;
  response_limit?: { count: number; mode: string };
  pool?: { draw: number };
};

export type PolicyNode = TreeNode & { policies?: NodePolicies };

export type CommitResultV2 = CommitResult & { selection?: { mode: 'all' | 'questions' | 'sections'; questions: number } };

export const commitJob = (id: string, body: unknown) =>
  api.post<CommitResultV2>(`/api/admin/imports/jobs/${id}/commit`, body).finally(invalidateCatalogue);

/** Short human labels for a node's policies (shown beside section titles in the workspace). */
export function describePolicies(p: NodePolicies | undefined): string[] {
  if (!p) return [];
  const out: string[] = [];
  if (p.pool) out.push(`Pool: ${p.pool.draw} drawn per attempt`);
  if (p.response_limit) out.push(p.response_limit.mode === 'best_of' ? `Best ${p.response_limit.count} count` : `Answer at most ${p.response_limit.count}`);
  if (p.navigation && p.navigation !== 'free') out.push(`Navigation: ${p.navigation.replace('_', ' ')}`);
  if (p.read_only_revisit) out.push('Read-only revisit');
  if (p.question_timer_seconds) out.push(`${p.question_timer_seconds}s per question`);
  if (p.shuffle === false) out.push('No shuffle');
  if (p.shuffle === true) out.push('Shuffled');
  return out;
}

export type PromptMode = 'complete_paper' | 'selected_sections' | 'solve_supplied';

export const PROMPT_MODES: { value: PromptMode; label: string; hint: string }[] = [
  { value: 'complete_paper', label: 'Complete paper', hint: 'Convert everything you supply: questions, passages, answer keys and solutions.' },
  { value: 'selected_sections', label: 'Selected sections only', hint: 'Convert only the sections you name; the rest of the source is ignored.' },
  { value: 'solve_supplied', label: 'Solve supplied questions', hint: 'The source has questions without answers. The tool solves them and marks its work as AI generated and unverified.' },
];

export interface PromptOptions {
  mode: PromptMode;
  sections: string;
  verify: boolean;
  preserveDiagrams: boolean;
  reportIssues: boolean;
  title: string;
  notes: string;
}

export async function fetchPrompt(o: PromptOptions): Promise<string> {
  const q = new URLSearchParams({
    mode: o.mode,
    verify_solutions: o.verify ? '1' : '0',
    preserve_diagrams: o.preserveDiagrams ? '1' : '0',
    report_issues: o.reportIssues ? '1' : '0',
  });
  if (o.mode === 'selected_sections' && o.sections.trim()) q.set('sections', o.sections.trim());
  if (o.title.trim()) q.set('exam_title', o.title.trim());
  if (o.notes.trim()) q.set('notes', o.notes.trim());
  const response = await fetch(`/api/admin/imports/prompt?${q}`, { credentials: 'same-origin' });
  if (!response.ok) {
    let message = response.statusText;
    try {
      message = (await response.json()).error?.message ?? message;
    } catch {
      /* not JSON */
    }
    throw new ApiError(response.status, { code: `http_${response.status}`, message });
  }
  return response.text();
}

export const treeOf = (job: ImportJob): PolicyNode[] => (job.tree?.sections ?? []) as PolicyNode[];
