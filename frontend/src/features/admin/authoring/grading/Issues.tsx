/** Validation issues and the MSQ scoring truth table. */
import { describeIssuePath } from '../defaults';
import type { Issue, TruthRow } from '../types';
import { Icon, ICONS } from '../editor/common';

export function IssueList({ issues, empty }: { issues: Issue[]; empty?: string }) {
  if (!issues.length) {
    return empty ? <p className="text-sm text-success" role="status">{empty}</p> : null;
  }
  const sorted = [...issues].sort((a, b) => (a.level === b.level ? 0 : a.level === 'error' ? -1 : 1));
  return (
    <ul className="grid gap-1.5" aria-label="Validation issues">
      {sorted.map((i, n) => {
        const where = describeIssuePath(i.path);
        return (
          <li key={`${i.code}-${i.path}-${n}`} className={`notice ${i.level === 'error' ? 'notice-danger' : 'notice-warning'} flex gap-2 !py-1.5`}>
            <span className={i.level === 'error' ? 'text-danger' : 'text-warning'}><Icon d={ICONS.warn} /></span>
            <span>
              <span className="sr-only">{i.level === 'error' ? 'Error: ' : 'Warning: '}</span>
              {where && <strong className="font-medium">{where}: </strong>}
              {i.message}
            </span>
          </li>
        );
      })}
    </ul>
  );
}

const CLASS_LABEL: Record<string, string> = { correct: 'Correct', partial: 'Partial', incorrect: 'Incorrect', unanswered: 'Blank' };

export function TruthTable({ rows, exhaustive }: { rows: TruthRow[]; exhaustive: boolean }) {
  return (
    <div>
      <div className="max-h-60 overflow-auto rounded border border-line bg-white">
        <table className="au-truth">
          <caption className="sr-only">Score for each possible selection</caption>
          <thead>
            <tr><th scope="col">Selected</th><th scope="col">Score</th><th scope="col">Result</th></tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} title={r.explanation}>
                <td className="font-mono">{r.selected.length ? r.selected.map((s) => s.toUpperCase()).join(', ') : '(none)'}</td>
                <td className="tabular">{r.display_score}</td>
                <td>{CLASS_LABEL[r.classification] ?? r.classification}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!exhaustive && <p className="mt-1 text-xs text-mute">A representative sample of selections is shown.</p>}
    </div>
  );
}
