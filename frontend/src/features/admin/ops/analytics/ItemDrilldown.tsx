import { Dialog } from '@/components/Dialog';
import { Markdown } from '@/components/Markdown';
import { QUESTION_TYPE_LABELS } from '@/lib/types';
import type { ItemRow } from '../types';
import { Histogram } from './Histogram';
import { pct } from './format';

/** Response distribution of one item: options and combinations, or numeric bins. */
export function ItemDrilldown({ item, onClose }: { item: ItemRow | null; onClose: () => void }) {
  const dist = item?.response_distribution;
  return (
    <Dialog open={Boolean(item)} onClose={onClose} width={680} title={item ? item.title : 'Item'}>
      {item && (
        <div>
          <p className="text-sm text-soft">{QUESTION_TYPE_LABELS[item.type]} · {item.difficulty || 'no difficulty set'} · delivered to {item.delivered} of {item.of_participants} participants</p>
          {dist?.options && (
            <>
              <h3 className="mt-3 text-base">Chosen options</h3>
              <div className="table-wrap mt-1">
                <table className="table ops-compact">
                  <caption className="sr-only">Option choices</caption>
                  <thead><tr><th scope="col">Option</th><th scope="col">Key</th><th scope="col" className="num">Chosen by</th><th scope="col">Share of {item.delivered}</th></tr></thead>
                  <tbody>
                    {dist.options.map((o) => (
                      <tr key={o.id}>
                        <td><code className="ops-opt-id">{o.id}</code> <span className="ops-opt-body"><Markdown source={o.label} inline /></span></td>
                        <td>{o.is_correct ? <span className="tag tag-success">✓ correct</span> : <span className="text-mute">distractor</span>}</td>
                        <td className="num">{o.selected}</td>
                        <td><progress className="ops-progress" max={Math.max(1, item.delivered)} value={o.selected} aria-label={`${o.selected} of ${item.delivered}`} /> <span className="text-xs tabular">{item.delivered ? pct(o.selected / item.delivered) : '—'}</span></td>
                      </tr>
                    ))}
                    <tr><td colSpan={2} className="text-soft">No answer</td><td className="num">{dist.omitted ?? 0}</td><td /></tr>
                  </tbody>
                </table>
              </div>
            </>
          )}
          {dist?.combinations && dist.combinations.length > 0 && (
            <>
              <h3 className="mt-3 text-base">Combinations chosen</h3>
              <div className="table-wrap mt-1">
                <table className="table ops-compact">
                  <caption className="sr-only">Selected option combinations</caption>
                  <thead><tr><th scope="col">Options chosen together</th><th scope="col" className="num">Participants</th></tr></thead>
                  <tbody>{dist.combinations.map((c) => <tr key={c.selection}><td><code className="mono">{c.selection || '(none)'}</code></td><td className="num">{c.count}</td></tr>)}</tbody>
                </table>
              </div>
            </>
          )}
          {dist?.bins && (
            <>
              <h3 className="mt-3 text-base">Numeric responses</h3>
              <p className="text-sm text-soft">{dist.n_numeric ?? 0} numeric answers{dist.omitted ? `, ${dist.omitted} unanswered` : ''}.</p>
              {(dist.n_numeric ?? 0) > 0 && (
                <Histogram
                  name="Numeric responses" unit="Participants" axis="Horizontal axis: value entered."
                  bins={dist.bins.map((b) => ({ label: b.from === b.to ? String(b.from) : `${b.from} to ${b.to}`, short: String(b.from), count: b.count }))}
                />
              )}
            </>
          )}
          {!dist && <p className="mt-3 text-sm text-soft">This question type has no response distribution in the analysis.</p>}
        </div>
      )}
    </Dialog>
  );
}
