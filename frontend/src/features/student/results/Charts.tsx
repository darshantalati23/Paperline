import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { formatDuration, formatScore } from '@/lib/format';
import type { AttemptResult } from '../api';
import { ChartWithTable } from './ChartWithTable';

const FOREST = '#24483f';
const SAND = '#b9bfb7';
const AXIS = { fontSize: 12, fill: '#4b524f' };

function shorten(text: string, n = 18) {
  return text.length > n ? `${text.slice(0, n - 1)}…` : text;
}

const toNumber = (v: string) => {
  if (v.includes('/')) {
    const [a, b] = v.split('/').map(Number);
    return a / b;
  }
  return Number(v);
};

export function TimeAllocationChart({ result }: { result: AttemptResult }) {
  const rows = result.time_allocation;
  const total = rows.reduce((s, r) => s + r.seconds, 0);
  if (total === 0) {
    return (
      <p className="notice notice-info text-sm">
        Time spent per question was not recorded for this attempt, so the time allocation cannot be shown.
      </p>
    );
  }
  const data = rows.map((r) => ({ name: shorten(r.title), minutes: Math.round((r.seconds / 60) * 10) / 10 }));
  return (
    <ChartWithTable
      title="Time by section"
      description="Estimated minutes spent on each section."
      chart={
        <ResponsiveContainer width="100%" height={Math.max(150, rows.length * 44 + 40)}>
          <BarChart data={data} layout="vertical" margin={{ left: 8, right: 16, top: 4, bottom: 4 }}>
            <CartesianGrid horizontal={false} stroke="#d8dcd5" />
            <XAxis type="number" tick={AXIS} unit=" min" />
            <YAxis type="category" dataKey="name" width={110} tick={AXIS} />
            <Tooltip formatter={(v) => [`${v} min`, 'Time']} />
            <Bar dataKey="minutes" fill={FOREST} isAnimationActive={false} barSize={18} />
          </BarChart>
        </ResponsiveContainer>
      }
      table={
        <table className="table">
          <caption className="sr-only">Time spent by section</caption>
          <thead>
            <tr><th scope="col">Section</th><th scope="col" className="num">Time</th><th scope="col" className="num">Share</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.section_id}>
                <th scope="row" className="stu-plain-th">{r.title}</th>
                <td className="num">{formatDuration(r.seconds)}</td>
                <td className="num">{r.share ? `${formatScore(r.share.percent)}%` : '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      }
    />
  );
}

export function SectionScoreChart({ result }: { result: AttemptResult }) {
  const rows = result.sections;
  const data = rows.map((s) => ({
    name: shorten(s.title),
    Scored: toNumber(s.marks.exact),
    Maximum: toNumber(s.max_marks.exact),
  }));
  return (
    <ChartWithTable
      title="Score by section"
      description="Marks scored against the maximum for each section."
      chart={
        <ResponsiveContainer width="100%" height={Math.max(180, rows.length * 56 + 60)}>
          <BarChart data={data} layout="vertical" margin={{ left: 8, right: 16, top: 4, bottom: 4 }}>
            <CartesianGrid horizontal={false} stroke="#d8dcd5" />
            <XAxis type="number" tick={AXIS} />
            <YAxis type="category" dataKey="name" width={110} tick={AXIS} />
            <Tooltip />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Bar dataKey="Maximum" fill={SAND} isAnimationActive={false} barSize={12} />
            <Bar dataKey="Scored" fill={FOREST} isAnimationActive={false} barSize={12} />
          </BarChart>
        </ResponsiveContainer>
      }
      table={
        <table className="table">
          <caption className="sr-only">Score by section</caption>
          <thead>
            <tr><th scope="col">Section</th><th scope="col" className="num">Scored</th><th scope="col" className="num">Maximum</th></tr>
          </thead>
          <tbody>
            {rows.map((s) => (
              <tr key={s.id}>
                <th scope="row" className="stu-plain-th">{s.title}</th>
                <td className="num">{formatScore(s.marks.exact)}</td>
                <td className="num">{formatScore(s.max_marks.exact)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      }
    />
  );
}
