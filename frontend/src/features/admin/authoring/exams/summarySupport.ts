/** Grouping and deep links for the validation report. */
import type { PaperReport, SummaryIssue } from '../types';

export type IssueArea = 'policies' | 'content' | 'schedule';

export const AREA_TITLES: Record<IssueArea, string> = {
  policies: 'Section policies, pools and choices',
  content: 'Questions and content',
  schedule: 'Schedule and examination settings',
};

const SETTINGS_CODES = new Set([
  'carry_forward_global', 'carry_forward_no_sections', 'early_finish_required', 'early_finish_ignored', 'choice_unknown_section',
  'choice_unequal_marks', 'choice_chooses_all', 'choice_sectional_dead_time', 'late_entry_exceeds_duration', 'hard_close_needs_closes_at',
  'hard_close_before_end', 'latest_start_after_close', 'retakes_global', 'retake_settings_unused', 'milestone_beyond_duration',
  'question_timers_exceed_duration',
]);
const POLICY_PREFIXES = ['node_policies', 'response_limit', 'best_of', 'pool_', 'variant_'];
const CONTENT_CODES = new Set(['duplicate_items', 'questions_unverified', 'asset_missing']);

const isSettings = (code: string) => SETTINGS_CODES.has(code);

export function issueArea(issue: SummaryIssue): IssueArea {
  const c = issue.code;
  if (POLICY_PREFIXES.some((p) => c.startsWith(p))) return 'policies';
  if (CONTENT_CODES.has(c) || c.startsWith('group_') || issue.question_id) return 'content';
  if (isSettings(c)) return c.startsWith('choice_') || c.startsWith('carry') || c.startsWith('early') ? 'policies' : 'schedule';
  return 'schedule';
}

export function groupIssues(issues: SummaryIssue[]): { area: IssueArea; issues: SummaryIssue[] }[] {
  const order: IssueArea[] = ['policies', 'content', 'schedule'];
  return order
    .map((area) => ({ area, issues: issues.filter((i) => issueArea(i) === area) }))
    .filter((g) => g.issues.length > 0);
}

export interface IssueLink { label: string; to: string }

/** Where to fix an issue: the question(s), the section, or the settings page. */
export function issueLinks(issue: SummaryIssue, examId: string, report: Pick<PaperReport, 'sections'>): IssueLink[] {
  const rows = new Map<string, { number: number; question_id: string }>();
  const visit = (nodes: PaperReport['sections']) => {
    for (const n of nodes) {
      for (const q of n.questions) rows.set(q.item_id, { number: q.number, question_id: q.question_id });
      if (n.subsections) visit(n.subsections);
    }
  };
  visit(report.sections);
  const build = `/admin/exams/${examId}/build`;
  const ids = [...new Set([...(issue.item_ids ?? []), ...(issue.item_id ? [issue.item_id] : [])])];
  const links: IssueLink[] = [];
  for (const id of ids.slice(0, 6)) {
    const r = rows.get(id);
    if (r) links.push({ label: `Question ${r.number}`, to: `${build}?q=${r.question_id}` });
  }
  if (ids.length > 6) links.push({ label: `+${ids.length - 6} more`, to: build });
  if (links.length === 0 && issue.question_id) links.push({ label: 'Open question', to: `${build}?q=${issue.question_id}` });
  const policyIssue = issueArea(issue) === 'policies';
  if (issue.node_id && (policyIssue || links.length === 0)) links.push({ label: 'Open section settings', to: `${build}?node=${issue.node_id}` });
  if (links.length === 0) {
    if (isSettings(issue.code) || issue.path?.startsWith('policies') || issue.path?.startsWith('timing') || issue.path === 'title' || issue.path === 'closes_at') {
      links.push({ label: 'Open settings', to: `/admin/exams/${examId}/settings` });
    } else links.push({ label: 'Open builder', to: build });
  }
  return links;
}
