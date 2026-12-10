/** Empty-but-well-formed question content per type, so a new question opens ready to edit. */
import type { QuestionType } from '@/lib/types';
import type { EditableFields } from './types';

const letters = 'abcdefghij';
export const optionId = (i: number) => letters[i] ?? `o${i + 1}`;

/** Next unused id with the given prefix ("a".."j" for options, "l1", "r1", "i1", "f1" otherwise). */
export function nextId(existing: string[], prefix = ''): string {
  if (!prefix) {
    for (const c of letters) if (!existing.includes(c)) return c;
  }
  let n = 1;
  while (existing.includes(`${prefix || 'o'}${n}`)) n++;
  return `${prefix || 'o'}${n}`;
}

const emptyRule = () => ({ type: 'exact', value: '' });

export function defaultContent(type: QuestionType): Pick<EditableFields, 'definition' | 'answer_key' | 'shuffle_options'> {
  switch (type) {
    case 'mcq':
    case 'msq':
      return {
        definition: { options: [0, 1, 2, 3].map((i) => ({ id: optionId(i), content_md: '' })) },
        answer_key: { correct: [] },
        shuffle_options: true,
      };
    case 'true_false':
      return { definition: {}, answer_key: { correct: true }, shuffle_options: false };
    case 'numerical':
      return { definition: { integer_only: false }, answer_key: { accepted: [emptyRule()] }, shuffle_options: false };
    case 'text':
      return {
        definition: { max_length: 200 },
        answer_key: { accepted: [''], case_sensitive: false, normalize_whitespace: true },
        shuffle_options: false,
      };
    case 'matching':
      return {
        definition: {
          left: [1, 2, 3].map((n) => ({ id: `l${n}`, content_md: '' })),
          right: [1, 2, 3].map((n) => ({ id: `r${n}`, content_md: '' })),
        },
        answer_key: { pairs: { l1: 'r1', l2: 'r2', l3: 'r3' } },
        shuffle_options: true,
      };
    case 'ordering':
      return {
        definition: { items: [1, 2, 3].map((n) => ({ id: `i${n}`, content_md: '' })) },
        answer_key: { order: ['i1', 'i2', 'i3'] },
        shuffle_options: false,
      };
    case 'multi_numerical':
      return {
        definition: { fields: [1, 2].map((n) => ({ id: `f${n}`, label: n === 1 ? 'x' : 'y' })) },
        answer_key: { fields: { f1: { accepted: [emptyRule()] }, f2: { accepted: [emptyRule()] } } },
        shuffle_options: false,
      };
  }
}

export const newRule = emptyRule;

export const TYPE_HINTS: Record<QuestionType, string> = {
  mcq: 'One correct option among 2 to 10.',
  msq: 'One or more correct options; partial credit depends on the grading preset.',
  true_false: 'A statement judged true or false.',
  numerical: 'A typed number, accepted by exact value, range or tolerance.',
  text: 'A short typed answer compared with accepted strings.',
  matching: 'Match each left item with one right item.',
  ordering: 'Arrange items in the correct sequence.',
  multi_numerical: 'Several labelled numeric fields, each with its own rule.',
};

/** Standard assertion–reason options (fixed wording used in Indian entrance examinations). */
export const ASSERTION_REASON_OPTIONS = [
  'Both Assertion (A) and Reason (R) are true, and R is the correct explanation of A.',
  'Both Assertion (A) and Reason (R) are true, but R is not the correct explanation of A.',
  'A is true, but R is false.',
  'A is false, but R is true.',
];
export const ASSERTION_REASON_SCAFFOLD = '**Assertion (A):** \n\n**Reason (R):** ';

/** Readable location for an issue path such as `definition.options[1].content_md`. */
export function describeIssuePath(path: string | undefined): string {
  if (!path) return '';
  const idx = (m: RegExpMatchArray | null) => (m ? Number(m[1]) : 0);
  let m = path.match(/^definition\.options\[(\d+)\]/);
  if (m) return `Option ${optionId(idx(m)).toUpperCase()}`;
  m = path.match(/^definition\.left\[(\d+)\]/);
  if (m) return `Left item ${idx(m) + 1}`;
  m = path.match(/^definition\.right\[(\d+)\]/);
  if (m) return `Right item ${idx(m) + 1}`;
  m = path.match(/^definition\.items\[(\d+)\]/);
  if (m) return `Item ${idx(m) + 1}`;
  m = path.match(/^definition\.fields\[(\d+)\]/);
  if (m) return `Field ${idx(m) + 1}`;
  if (path.startsWith('definition')) return 'Question setup';
  if (path.startsWith('answer_key')) return 'Answer key';
  if (path === 'content_md') return 'Question text';
  if (path === 'solution_md') return 'Solution';
  if (path === 'preset_version') return 'Grading';
  if (path.startsWith('params')) return 'Grading parameters';
  return '';
}
