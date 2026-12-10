/** Node policy helpers: settings <-> form state, compact chips, mapping server errors to fields. */
import type { NodePolicies } from '../types';

export type Tri = 'inherit' | 'on' | 'off';

export interface NodeForm {
  shuffle: Tri;
  navigation: 'inherit' | 'free' | 'sequential' | 'forward_only';
  readOnly: Tri;
  timer: 'inherit' | 'none' | 'set';
  timerSeconds: string;
  limitOn: boolean;
  limitCount: string;
  limitMode: 'limit' | 'best_of';
  poolOn: boolean;
  poolDraw: string;
}

const tri = (v: boolean | undefined): Tri => (v === undefined ? 'inherit' : v ? 'on' : 'off');

export function toNodeForm(raw: Record<string, unknown> | undefined): NodeForm {
  const s = (raw ?? {}) as NodePolicies & { questions?: boolean };
  const shuffle = s.shuffle ?? s.questions;
  return {
    shuffle: tri(shuffle),
    navigation: s.navigation ?? 'inherit',
    readOnly: tri(s.read_only_revisit),
    timer: s.question_timer_seconds === undefined ? 'inherit' : s.question_timer_seconds === 0 ? 'none' : 'set',
    timerSeconds: s.question_timer_seconds ? String(s.question_timer_seconds) : '',
    limitOn: Boolean(s.response_limit),
    limitCount: s.response_limit ? String(s.response_limit.count) : '',
    limitMode: s.response_limit?.mode ?? 'limit',
    poolOn: Boolean(s.pool),
    poolDraw: s.pool ? String(s.pool.draw) : '',
  };
}

const num = (v: string): number => (v.trim() === '' ? NaN : Math.trunc(Number(v)));

/** Only the keys the node overrides are sent (an empty object inherits everything). */
export function toSettings(f: NodeForm): NodePolicies {
  const out: NodePolicies = {};
  if (f.shuffle !== 'inherit') out.shuffle = f.shuffle === 'on';
  if (f.navigation !== 'inherit') out.navigation = f.navigation;
  if (f.readOnly !== 'inherit') out.read_only_revisit = f.readOnly === 'on';
  if (f.timer === 'none') out.question_timer_seconds = 0;
  if (f.timer === 'set') out.question_timer_seconds = num(f.timerSeconds);
  if (f.limitOn) out.response_limit = { count: num(f.limitCount), mode: f.limitMode };
  if (f.poolOn) out.pool = { draw: num(f.poolDraw) };
  return out;
}

/** Client-side checks that mirror the server limits, so obvious slips never need a round trip. */
export function checkNodeForm(f: NodeForm): Partial<Record<FieldKey, string>> {
  const e: Partial<Record<FieldKey, string>> = {};
  if (f.timer === 'set') {
    const n = num(f.timerSeconds);
    if (!Number.isFinite(n) || n < 5 || n > 7200) e.question_timer_seconds = 'Enter 5 to 7200 seconds.';
  }
  if (f.limitOn) {
    const n = num(f.limitCount);
    if (!Number.isFinite(n) || n < 1 || n > 1000) e.response_limit = 'Enter a count from 1 to 1000.';
  }
  if (f.poolOn) {
    const n = num(f.poolDraw);
    if (!Number.isFinite(n) || n < 1 || n > 1000) e.pool = 'Enter a number from 1 to 1000.';
  }
  return e;
}

export type FieldKey = 'shuffle' | 'navigation' | 'read_only_revisit' | 'question_timer_seconds' | 'response_limit' | 'pool' | 'general';

interface PydanticError { loc?: (string | number)[]; msg?: string }

/** `details.settings` is a list of pydantic errors; group the messages by the field they name. */
export function settingsErrors(details: unknown): Partial<Record<FieldKey, string>> {
  const list = (details as { settings?: PydanticError[] } | undefined)?.settings;
  const out: Partial<Record<FieldKey, string>> = {};
  if (!Array.isArray(list)) return out;
  for (const err of list) {
    const head = String(err.loc?.[0] ?? 'general') as FieldKey;
    const key: FieldKey = ['shuffle', 'navigation', 'read_only_revisit', 'question_timer_seconds', 'response_limit', 'pool'].includes(head) ? head : 'general';
    const msg = (err.msg ?? 'Invalid value').replace(/^Value error, /, '');
    out[key] = out[key] ? `${out[key]} ${msg}` : msg;
  }
  return out;
}

export function formatSeconds(s: number): string {
  if (s % 60 === 0 && s >= 60) return `${s / 60} min`;
  return `${s} s`;
}

export interface Chip { text: string; title: string }

/** Compact summary of what a node overrides, shown beside its title in the tree. */
export function policyChips(raw: Record<string, unknown> | undefined): Chip[] {
  const s = (raw ?? {}) as NodePolicies & { questions?: boolean };
  const chips: Chip[] = [];
  const shuffle = s.shuffle ?? s.questions;
  if (shuffle === false) chips.push({ text: 'ordered', title: 'Questions keep their authored order here' });
  if (shuffle === true) chips.push({ text: 'shuffled', title: 'Questions are shuffled here' });
  if (s.navigation) chips.push({ text: s.navigation === 'forward_only' ? 'forward only' : s.navigation, title: `Navigation: ${s.navigation.replace('_', ' ')}` });
  if (s.read_only_revisit !== undefined) chips.push({ text: s.read_only_revisit ? 'read-only revisit' : 'revisit editable', title: 'Revisiting a question after leaving it' });
  if (s.question_timer_seconds !== undefined) chips.push(
    s.question_timer_seconds === 0
      ? { text: 'no timer', title: 'The exam-wide question timer is switched off here' }
      : { text: `${formatSeconds(s.question_timer_seconds)}/q`, title: `Each question is limited to ${formatSeconds(s.question_timer_seconds)}` },
  );
  if (s.response_limit) chips.push(
    s.response_limit.mode === 'limit'
      ? { text: `answer ≤ ${s.response_limit.count}`, title: `Students may answer at most ${s.response_limit.count} questions here` }
      : { text: `best ${s.response_limit.count}`, title: `All may be answered; the best ${s.response_limit.count} count` },
  );
  if (s.pool) chips.push({ text: `pool ${s.pool.draw}`, title: `${s.pool.draw} questions are drawn per attempt` });
  return chips;
}
