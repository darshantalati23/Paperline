import { Markdown } from '@/components/Markdown';
import type { MatchingDefinition } from '@/lib/types';
import type { InputProps } from './types';

/** Each left item gets a select of right-hand labels; the right items are listed for reference. */
export function MatchingInput({ question, payload, disabled, onChange }: InputProps) {
  const def = question.definition as MatchingDefinition;
  const pairs: Record<string, string> = payload && 'pairs' in payload ? payload.pairs : {};
  const rightLabel = (i: number, label?: string) => label ?? String.fromCharCode(65 + i);
  const leftLabel = (i: number, label?: string) => label ?? String(i + 1);

  function set(leftId: string, rightId: string) {
    const next = { ...pairs };
    if (rightId) next[leftId] = rightId;
    else delete next[leftId];
    onChange(Object.keys(next).length ? { pairs: next } : null);
  }

  return (
    <div className="cbt-matching">
      <div className="cbt-match-rows">
        {def.left.map((l, i) => (
          <div key={l.id} className="cbt-match-row">
            <div className="cbt-left">
              <strong>{leftLabel(i, l.label)}.</strong>
              <Markdown source={l.content_md} />
            </div>
            <select
              className="cbt-select"
              value={pairs[l.id] ?? ''}
              disabled={disabled}
              aria-label={`Match for item ${leftLabel(i, l.label)}`}
              onChange={(e) => set(l.id, e.target.value)}
            >
              <option value="">— Select —</option>
              {def.right.map((r, j) => (
                <option key={r.id} value={r.id}>{rightLabel(j, r.label)}</option>
              ))}
            </select>
          </div>
        ))}
      </div>
      <aside className="cbt-match-ref" aria-label="Items to match with">
        <h3>Match with</h3>
        <ul>
          {def.right.map((r, j) => (
            <li key={r.id}>
              <strong>{rightLabel(j, r.label)}.</strong>
              <Markdown source={r.content_md} />
            </li>
          ))}
        </ul>
      </aside>
    </div>
  );
}
