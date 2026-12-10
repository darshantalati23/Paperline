/**
 * Response shapes added by the V2 grading engine on top of `../types`
 * (`POST /api/admin/grading/validate` and preset versions). Kept here so the shared types file stays untouched.
 */
import type { Issue } from '@/lib/types';
import type { SampleQuestion, TruthRow, ValidationResult } from '../types';

export interface RuleStatItem {
  index: number;
  label: string;
  /** Selections for which the rule's condition holds. */
  matches: number;
  /** Selections the rule actually decides (first match wins). */
  fires: number;
  /** Earlier rules (0-based) that win over this one for selections it also matches. */
  shadowed_by: number[];
  overridden_by_penalty?: boolean;
}

export interface RuleStats {
  kind: 'rules' | 'tiers' | 'combinations';
  total: number;
  items: RuleStatItem[];
  default_fires: number;
  unanswered: number;
  penalty_fires?: number;
  blank_uses_default?: boolean;
}

export interface TruthRowV2 extends TruthRow {
  under_min?: boolean;
}

export interface TruthTableV2 {
  exhaustive: boolean;
  selection_limits: { min: number | null; max: number | null } | null;
  rows: TruthRowV2[];
}

export interface PolicyCheck extends Omit<ValidationResult, 'truth_table' | 'issues'> {
  issues: Issue[];
  truth_table: TruthTableV2 | null;
  /** PRIVATE plain-language description of the whole policy. Never shown to students. */
  admin_explanation: string;
  rule_stats: RuleStats | null;
}

export interface PolicySample extends SampleQuestion {
  min_selections?: number;
  max_selections?: number;
}

export interface TemplateVersion {
  strategy: string;
  params: Record<string, unknown>;
  summary: string;
}
