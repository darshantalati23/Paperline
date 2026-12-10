import type { ReactNode } from 'react';
import { Markdown } from '@/components/Markdown';
import type { ChoiceOption } from '@/lib/types';
import type { ReviewQuestion } from '../api';

/**
 * Readable renderings of a student's response and of the answer key.
 *
 * Option ids are internal; the student saw per-attempt labels (A, B, C …) and
 * possibly shuffled positions, so everything is mapped through the
 * `definition` the API returns in the student's own order.
 */

type Payload = Record<string, unknown> | null;

function labelled(options: ChoiceOption[] | undefined, id: string, fallbackIndex?: number): ReactNode {
  const index = options?.findIndex((o) => o.id === id) ?? -1;
  const option = index >= 0 ? options![index] : undefined;
  if (!option) return <span className="text-mute">Unknown option</span>;
  const label = option.label ?? (fallbackIndex != null ? String(fallbackIndex + 1) : String(index + 1));
  return (
    <span className="stu-opt">
      <strong className="stu-opt-label">{label}</strong>
      <Markdown source={option.content_md} inline />
    </span>
  );
}

const None = () => <span className="text-mute">No answer</span>;

function Rows({ children }: { children: ReactNode }) {
  return <ul className="stu-answer-list">{children}</ul>;
}

function describeRule(rule: Record<string, string | boolean | undefined>): string {
  switch (rule.type) {
    case 'exact':
      return `${rule.value}`;
    case 'range': {
      const lo = rule.min_inclusive === false ? '(' : '[';
      const hi = rule.max_inclusive === false ? ')' : ']';
      return `between ${rule.min} and ${rule.max} (${lo}${rule.min}, ${rule.max}${hi})`;
    }
    case 'tolerance': {
      const parts = [];
      if (rule.absolute) parts.push(`± ${rule.absolute}`);
      if (rule.relative) parts.push(`± ${Number(rule.relative) * 100}%`);
      return `${rule.value} ${parts.join(' or ')}`;
    }
    default:
      return JSON.stringify(rule);
  }
}

function rulesText(rules: unknown): string {
  return ((rules as Record<string, string | boolean | undefined>[] | undefined) ?? []).map(describeRule).join('; ');
}

/** What the student submitted. */
export function StudentAnswer({ q }: { q: ReviewQuestion }) {
  const payload = (q.response?.payload ?? null) as Payload;
  if (!payload) return <None />;
  const d = q.definition;
  switch (q.type) {
    case 'mcq':
      return <Rows><li>{labelled(d.options, String(payload.selected))}</li></Rows>;
    case 'msq': {
      const ids = (payload.selected as string[]) ?? [];
      if (ids.length === 0) return <None />;
      return <Rows>{ids.map((id) => <li key={id}>{labelled(d.options, id)}</li>)}</Rows>;
    }
    case 'true_false':
      return <span>{payload.value ? 'True' : 'False'}</span>;
    case 'numerical':
      return <span className="tabular">{String(payload.value)}{d.unit ? ` ${d.unit}` : ''}</span>;
    case 'text':
      return <span className="stu-text-answer">{String(payload.value)}</span>;
    case 'matching': {
      const pairs = (payload.pairs as Record<string, string>) ?? {};
      return (
        <Rows>
          {(d.left ?? []).map((l, i) => (
            <li key={l.id}>
              {labelled(d.left, l.id, i)} <span aria-label="matched with">→</span>{' '}
              {pairs[l.id] ? labelled(d.right, pairs[l.id]) : <span className="text-mute">not matched</span>}
            </li>
          ))}
        </Rows>
      );
    }
    case 'ordering': {
      const order = (payload.order as string[]) ?? [];
      return (
        <ol className="stu-answer-list stu-ordered">
          {order.map((id) => <li key={id}><Markdown source={d.items?.find((i) => i.id === id)?.content_md} inline /></li>)}
        </ol>
      );
    }
    case 'multi_numerical': {
      const values = (payload.values as Record<string, string>) ?? {};
      return (
        <dl className="stu-fields tabular">
          {(d.fields ?? []).map((f) => (
            <div key={f.id}>
              <dt>{f.label}</dt>
              <dd>{values[f.id] ? `${values[f.id]}${f.unit ? ` ${f.unit}` : ''}` : <span className="text-mute">blank</span>}</dd>
            </div>
          ))}
        </dl>
      );
    }
    default:
      return <None />;
  }
}

/** The answer key, mapped to the labels this student saw. */
export function CorrectAnswer({ q }: { q: ReviewQuestion }) {
  const key = (q.answer_key ?? {}) as Record<string, unknown>;
  const d = q.definition;
  switch (q.type) {
    case 'mcq':
    case 'msq': {
      const ids = (key.correct as string[]) ?? [];
      const labels = q.correct_option_labels ?? [];
      const joined = labels.length > 1 ? `${labels.slice(0, -1).join(', ')} and ${labels[labels.length - 1]}` : labels[0] ?? '';
      const extra = (key.accepted_sets as string[][] | undefined) ?? [];
      return (
        <>
          <p className="font-medium">{q.type === 'mcq' && ids.length > 1 ? `Any of: ${labels.join(', ')}` : `Option${labels.length === 1 ? '' : 's'} ${joined}`}</p>
          <Rows>{ids.map((id) => <li key={id}>{labelled(d.options, id)}</li>)}</Rows>
          {extra.length > 0 && (
            <p className="text-xs text-mute mt-1">
              Also fully correct: {extra.map((set) => set.map((id) => d.options?.find((o) => o.id === id)?.label ?? '?').join(' + ')).join('; ')}.
            </p>
          )}
        </>
      );
    }
    case 'true_false':
      return <span>{key.correct ? 'True' : 'False'}</span>;
    case 'numerical': {
      const partial = (key.partial as { match: Record<string, string>; fraction: string }[] | undefined) ?? [];
      return (
        <>
          <span className="tabular">{rulesText(key.accepted)}{d.unit ? ` ${d.unit}` : ''}</span>
          {partial.length > 0 && (
            <p className="text-xs text-mute mt-1">
              Partial credit: {partial.map((p) => `${describeRule(p.match)} earns ${p.fraction} of the marks`).join('; ')}.
            </p>
          )}
        </>
      );
    }
    case 'text': {
      const accepted = (key.accepted as string[]) ?? [];
      return (
        <>
          <span className="stu-text-answer">{accepted.join(' / ')}</span>
          <p className="text-xs text-mute mt-1">
            {key.case_sensitive ? 'Capital letters matter.' : 'Capital letters are ignored.'}
            {key.normalize_whitespace !== false && ' Extra spaces are ignored.'}
          </p>
        </>
      );
    }
    case 'matching': {
      const pairs = (key.pairs as Record<string, string>) ?? {};
      return (
        <Rows>
          {(d.left ?? []).map((l, i) => (
            <li key={l.id}>{labelled(d.left, l.id, i)} → {labelled(d.right, pairs[l.id])}</li>
          ))}
        </Rows>
      );
    }
    case 'ordering':
      return (
        <ol className="stu-answer-list stu-ordered">
          {((key.order as string[]) ?? []).map((id) => <li key={id}><Markdown source={d.items?.find((i) => i.id === id)?.content_md} inline /></li>)}
        </ol>
      );
    case 'multi_numerical': {
      const fields = (key.fields as Record<string, { accepted: unknown }>) ?? {};
      return (
        <dl className="stu-fields tabular">
          {(d.fields ?? []).map((f) => (
            <div key={f.id}>
              <dt>{f.label}</dt>
              <dd>{rulesText(fields[f.id]?.accepted)}{f.unit ? ` ${f.unit}` : ''}</dd>
            </div>
          ))}
        </dl>
      );
    }
    default:
      return null;
  }
}
