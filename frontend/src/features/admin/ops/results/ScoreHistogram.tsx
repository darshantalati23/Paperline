import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { formatScore } from '@/lib/format';
import type { ExamResults } from '../types';

/** Score distribution; the same numbers are available as a table for assistive technology. */
export function ScoreHistogram({ bins }: { bins: ExamResults['distribution'] }) {
  if (bins.length === 0) return <p className="text-sm text-soft">No submitted attempts yet.</p>;
  const data = bins.map((b) => ({ range: `${formatScore(b.from.display)} to ${formatScore(b.to.display)}`, short: formatScore(b.from.display), count: b.count }));
  return (
    <div>
      <div className="ops-chart" role="img" aria-label={`Score distribution histogram with ${bins.length} bins; the same data follows as a table.`}>
        <ResponsiveContainer width="100%" height={220}>
          <BarChart data={data} margin={{ top: 8, right: 8, bottom: 4, left: -16 }}>
            <CartesianGrid stroke="#d8dcd5" vertical={false} />
            <XAxis dataKey="short" tick={{ fontSize: 11 }} stroke="#6c736f" />
            <YAxis allowDecimals={false} tick={{ fontSize: 11 }} stroke="#6c736f" />
            <Tooltip formatter={(v) => [String(v), 'Students']} labelFormatter={(_, p) => (p?.[0]?.payload?.range as string) ?? ''} />
            <Bar dataKey="count" fill="#24483f" isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <p className="ops-hint">Horizontal axis: lower bound of each score range.</p>
      <details className="mt-1">
        <summary className="cursor-pointer text-sm">Show as table</summary>
        <div className="table-wrap mt-2">
          <table className="table ops-compact">
            <caption className="sr-only">Score distribution</caption>
            <thead><tr><th scope="col">Score range</th><th scope="col" className="num">Students</th></tr></thead>
            <tbody>{data.map((d) => <tr key={d.range}><td>{d.range}</td><td className="num">{d.count}</td></tr>)}</tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
