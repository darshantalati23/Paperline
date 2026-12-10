/**
 * Calculator key handling as a pure reducer so every key (memory, operations,
 * angle mode, errors) is unit-testable without rendering. Evaluation always
 * goes through logic/calculator (a hand-written parser, never eval/Function).
 */
import { calculate, formatResult, type AngleMode } from './calculator';

export interface CalcState {
  expr: string;
  out: { text: string; error: boolean };
  angle: AngleMode;
  memory: number;
  /** The expression box currently shows a result ("=" was just pressed). */
  justEvaluated: boolean;
}

export type CalcAction =
  | { type: 'insert'; text: string }
  | { type: 'edit'; text: string }
  | { type: 'clear' }
  | { type: 'back' }
  | { type: 'eval' }
  | { type: 'mc' }
  | { type: 'mr' }
  | { type: 'mplus' }
  | { type: 'mminus' }
  | { type: 'angle'; mode: AngleMode };

export const initialCalc: CalcState = { expr: '', out: { text: '0', error: false }, angle: 'deg', memory: 0, justEvaluated: false };

/** Insertions that begin a new operand (a digit, constant or function) replace a displayed result. */
const STARTS_OPERAND = /^[0-9.π(]|^sqrt|^[a-z]/;

function memoryText(m: number): string {
  const t = formatResult(m);
  return m < 0 ? `(${t})` : t;
}

export function calcReducer(s: CalcState, a: CalcAction): CalcState {
  switch (a.type) {
    case 'angle':
      return { ...s, angle: a.mode };
    case 'edit':
      return { ...s, expr: a.text, justEvaluated: false };
    case 'clear':
      return { ...s, expr: '', out: { text: '0', error: false }, justEvaluated: false };
    case 'back':
      return { ...s, expr: s.expr.slice(0, -1), justEvaluated: false };
    case 'mc':
      return { ...s, memory: 0 };
    case 'mr':
      return s.justEvaluated ? { ...s, expr: memoryText(s.memory), justEvaluated: false } : { ...s, expr: s.expr + memoryText(s.memory), justEvaluated: false };
    case 'mplus':
    case 'mminus': {
      if (!s.expr.trim()) return s;
      const r = calculate(s.expr, s.angle);
      if (!r.ok) return { ...s, out: { text: r.text, error: true } };
      return { ...s, memory: s.memory + (a.type === 'mplus' ? r.value : -r.value) };
    }
    case 'eval': {
      if (!s.expr.trim()) return s;
      const r = calculate(s.expr, s.angle);
      if (!r.ok) return { ...s, out: { text: r.text, error: true } };
      return { ...s, expr: r.text, out: { text: r.text, error: false }, justEvaluated: true };
    }
    case 'insert': {
      const replace = s.justEvaluated && STARTS_OPERAND.test(a.text);
      return { ...s, expr: replace ? a.text : s.expr + a.text, justEvaluated: false };
    }
  }
}
