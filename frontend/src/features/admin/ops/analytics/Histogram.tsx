import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';

export interface Bin {
  label: string;
  short: string;
  count: number;
}

/** Bar chart with the same data available as a table (for assistive technology and exact reading). */
export function Histogram({ bins, name, unit, axis }: { bins: Bin[]; name: string; unit: string; axis: string }) {
  const total = bins.reduce((s, b) => s + b.count, 0);
  return (
    <div>
      <div className="ops-chart" role="img" aria-label={`${name}: histogram with ${bins.length} bins, ${total} ${unit} in total. The same data follows as a table.`}>
        <ResponsiveContainer width="100%" height={200}>
          <BarChart data={bins} margin={{ top: 8, right: 8, bottom: 4, left: -16 }}>
            <CartesianGrid stroke="#d8dcd5" vertical={false} />
            <XAxis dataKey="short" tick={{ fontSize: 11 }} stroke="#6c736f" interval="preserveStartEnd" />
            <YAxis allowDecimals={false} tick={{ fontSize: 11 }} stroke="#6c736f" />
            <Tooltip formatter={(v) => [String(v), unit]} labelFormatter={(_, p) => (p?.[0]?.payload?.label as string) ?? ''} />
            <Bar dataKey="count" fill="#24483f" isAnimationActive={false} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <p className="ops-hint">{axis} Total {total}.</p>
      <details className="mt-1">
        <summary className="cursor-pointer text-sm">Show as table</summary>
        <div className="table-wrap mt-2">
          <table className="table ops-compact">
            <caption className="sr-only">{name}</caption>
            <thead><tr><th scope="col">Range</th><th scope="col" className="num">{unit}</th></tr></thead>
            <tbody>{bins.map((b, i) => <tr key={i}><td>{b.label}</td><td className="num">{b.count}</td></tr>)}</tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
