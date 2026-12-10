/**
 * Data model of the `msq_rules` engine (docs/GRADING.md "Rule engine").
 * Rules are plain JSON; the editor only builds and edits that JSON, nothing is evaluated here.
 */

export const VARIABLES = [
  { id: 'correct_selected', label: 'correct options selected' },
  { id: 'incorrect_selected', label: 'incorrect options selected' },
  { id: 'total_selected', label: 'options selected' },
  { id: 'total_correct', label: 'correct options in the key' },
  { id: 'total_incorrect', label: 'incorrect options in the key' },
  { id: 'total_options', label: 'options in the question' },
  { id: 'missed_correct', label: 'correct options not selected' },
] as const;

export const COMPARE_OPS = ['==', '!=', '<', '<=', '>', '>='] as const;
export const EXPR_OPS = [
  { id: 'add', label: 'add (+)' },
  { id: 'sub', label: 'subtract (−)' },
  { id: 'mul', label: 'multiply (×)' },
  { id: 'div', label: 'divide (÷)' },
  { id: 'min', label: 'smallest of' },
  { id: 'max', label: 'largest of' },
] as const;

export type Expr = { const: string } | { var: string } | { op: string; args: Expr[] };

export type Cond =
  | { type: 'unanswered' }
  | { type: 'exact_match' }
  | { type: 'compare'; var: string; op: string; value: string | { var: string } }
  | { type: 'selection_equals' | 'selection_includes' | 'selection_excludes'; options: string[] }
  | { type: 'and' | 'or'; conditions: Cond[] }
  | { type: 'not'; condition: Cond };

export type Action = { type: 'score'; value: string } | { type: 'expression'; expr: Expr };

export interface Rule {
  label?: string;
  when: Cond;
  then: Action;
}

export const COND_TYPES: { id: Cond['type']; label: string }[] = [
  { id: 'unanswered', label: 'No option selected' },
  { id: 'exact_match', label: 'Selection equals the answer key' },
  { id: 'compare', label: 'Compare a count' },
  { id: 'selection_equals', label: 'Selection is exactly these options' },
  { id: 'selection_includes', label: 'Selection includes these options' },
  { id: 'selection_excludes', label: 'Selection excludes these options' },
  { id: 'and', label: 'All of (and)' },
  { id: 'or', label: 'Any of (or)' },
  { id: 'not', label: 'Not' },
];

export function newCondition(type: Cond['type']): Cond {
  switch (type) {
    case 'unanswered':
    case 'exact_match':
      return { type };
    case 'compare':
      return { type, var: 'incorrect_selected', op: '>', value: '0' };
    case 'selection_equals':
    case 'selection_includes':
    case 'selection_excludes':
      return { type, options: [] };
    case 'and':
    case 'or':
      return { type, conditions: [{ type: 'exact_match' }] };
    case 'not':
      return { type, condition: { type: 'exact_match' } };
  }
}

/** Keeps what can be kept when the user switches a condition's type (nested conditions, option sets). */
export function changeCondition(old: Cond, type: Cond['type']): Cond {
  const fresh = newCondition(type);
  if ('options' in old && 'options' in fresh) return { ...fresh, options: old.options };
  if ('conditions' in old && 'conditions' in fresh) return { ...fresh, conditions: old.conditions };
  if (('conditions' in old || 'condition' in old) && 'conditions' in fresh) {
    return { ...fresh, conditions: 'condition' in old ? [old.condition] : [] };
  }
  if ('conditions' in old && fresh.type === 'not') return { ...fresh, condition: old.conditions[0] ?? fresh.condition };
  return fresh;
}

export function newRule(): Rule {
  return { label: '', when: { type: 'exact_match' }, then: { type: 'score', value: '0' } };
}

export function newExpr(kind: 'const' | 'var' | 'op'): Expr {
  if (kind === 'const') return { const: '1' };
  if (kind === 'var') return { var: 'correct_selected' };
  return { op: 'mul', args: [{ var: 'correct_selected' }, { const: '1' }] };
}

export function exprKind(e: Expr): 'const' | 'var' | 'op' {
  return 'const' in e ? 'const' : 'var' in e ? 'var' : 'op';
}

/** Readable one-line description of a condition, used for the collapsed rule heading. */
export function describeCondition(c: Cond | undefined): string {
  if (!c) return '';
  switch (c.type) {
    case 'unanswered':
      return 'nothing selected';
    case 'exact_match':
      return 'selection equals the key';
    case 'compare': {
      const v = VARIABLES.find((x) => x.id === c.var)?.label ?? c.var;
      const rv = c.value;
      const rhs = typeof rv === 'string' ? rv : (VARIABLES.find((x) => x.id === rv.var)?.label ?? rv.var);
      return `${v} ${c.op} ${rhs}`;
    }
    case 'selection_equals':
      return `selection is exactly {${c.options.join(', ')}}`;
    case 'selection_includes':
      return `selection includes {${c.options.join(', ')}}`;
    case 'selection_excludes':
      return `selection excludes {${c.options.join(', ')}}`;
    case 'and':
      return c.conditions.map((x) => `(${describeCondition(x)})`).join(' and ');
    case 'or':
      return c.conditions.map((x) => `(${describeCondition(x)})`).join(' or ');
    case 'not':
      return `not (${describeCondition(c.condition)})`;
  }
}

export function describeAction(a: Action | undefined): string {
  if (!a) return '';
  return a.type === 'score' ? `score ${a.value}` : `score = ${describeExpr(a.expr)}`;
}

export function describeExpr(e: Expr): string {
  if ('const' in e) return e.const;
  if ('var' in e) return e.var;
  const sym: Record<string, string> = { add: '+', sub: '−', mul: '×', div: '÷' };
  if (sym[e.op]) return `(${e.args.map(describeExpr).join(` ${sym[e.op]} `)})`;
  return `${e.op}(${e.args.map(describeExpr).join(', ')})`;
}
