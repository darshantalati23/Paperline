import type { JsonSchema } from '../types';

/** Student-independent wording for the strategy parameters (the schema only has generated titles). */
export const FIELD_INFO: Record<string, { label: string; hint?: string }> = {
  correct: { label: 'Marks for a correct answer' },
  incorrect: { label: 'Marks for an incorrect answer', hint: 'A signed score: enter -1 to deduct a mark.' },
  unanswered: { label: 'Marks when unanswered' },
  marks: { label: 'Marks for a correct answer' },
  negative_fraction: { label: 'Fraction deducted when wrong', hint: 'Fraction of the marks, e.g. 1/3 loses a third of the marks.' },
  full: { label: 'Marks for a full answer' },
  per_correct: { label: 'Marks per correct option' },
  per_incorrect: { label: 'Marks deducted per incorrect option', hint: 'A positive amount that is subtracted.' },
  per_component: { label: 'Marks per correct part' },
  per_wrong: { label: 'Marks deducted per wrong part', hint: 'A positive amount that is subtracted.' },
  mode: { label: 'Marking mode' },
  min_score: { label: 'Lowest possible score', hint: 'Optional. Scores below this are raised to it.' },
  max_score: { label: 'Highest possible score', hint: 'Optional. Scores above this are lowered to it.' },
  default: { label: 'Score for any other selection', hint: 'Used when no listed combination, tier or rule applies.' },
  weights: { label: 'Score for each option', hint: 'The selection scores the sum of its options. Leave a row empty for an option that is not scored.' },
  combinations: { label: 'Scored combinations', hint: 'An exact set of selected options earns the score. Order does not matter.' },
  tiers: { label: 'Score tiers', hint: 'Score by how many correct options were chosen.' },
  any_wrong: {
    label: 'Score if any incorrect option is chosen (optional)',
    hint: 'When set, choosing even one incorrect option scores this, whatever else was chosen. Leave empty for no such override.',
  },
  groups: { label: 'Option groups', hint: 'Split the options into named groups that are scored separately and added together.' },
};

export const ENUM_LABELS: Record<string, string> = {
  all_or_nothing: 'All or nothing',
  per_component: 'Per correct part',
};

/** Display order of generated fields: most important first, optional bounds last. */
const ORDER = [
  'mode', 'marks', 'correct', 'full', 'per_correct', 'per_component', 'negative_fraction', 'incorrect', 'per_incorrect',
  'per_wrong', 'weights', 'combinations', 'tiers', 'groups', 'rules', 'any_wrong', 'default', 'min_score', 'max_score', 'unanswered',
];

export function orderedFields(schema: JsonSchema): string[] {
  const names = Object.keys(schema.properties ?? {});
  return names.sort((a, b) => (ORDER.indexOf(a) === -1 ? 99 : ORDER.indexOf(a)) - (ORDER.indexOf(b) === -1 ? 99 : ORDER.indexOf(b)));
}

export function isStringish(s: JsonSchema | undefined): boolean {
  if (!s) return false;
  if (s.type === 'string') return true;
  return Boolean(s.anyOf?.some((x) => x.type === 'string'));
}
