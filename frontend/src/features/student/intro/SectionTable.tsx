import { formatDuration, formatScore } from '@/lib/format';
import type { ExamDetail } from '../api';

/** Sections and subsections with question counts, marks and (sectional timing) durations. */
export function SectionTable({ exam }: { exam: ExamDetail }) {
  const timed = exam.timing.sectional;
  return (
    <div className="table-wrap">
      <table className="table">
        <caption className="sr-only">Sections of the examination</caption>
        <thead>
          <tr>
            <th scope="col">Section</th>
            <th scope="col" className="num">Questions</th>
            <th scope="col" className="num">Marks</th>
            {timed && <th scope="col" className="num">Time</th>}
          </tr>
        </thead>
        <tbody>
          {exam.sections.map((s) => (
            <SectionRows key={s.id} section={s} timed={timed} />
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row">Total</th>
            <td className="num">{exam.totals.question_count}</td>
            <td className="num">{formatScore(exam.totals.max_score)}</td>
            {timed && <td className="num">{formatDuration(exam.timing.duration_seconds)}</td>}
          </tr>
        </tfoot>
      </table>
    </div>
  );
}

function SectionRows({ section, timed }: { section: ExamDetail['sections'][number]; timed: boolean }) {
  return (
    <>
      <tr>
        <th scope="row" className="stu-plain-th">{section.title}</th>
        <td className="num">{section.question_count}</td>
        <td className="num">{formatScore(section.max_score)}</td>
        {timed && <td className="num">{formatDuration(section.duration_seconds)}</td>}
      </tr>
      {section.subsections.map((sub) => (
        <tr key={sub.id} className="stu-sub-row">
          <th scope="row" className="stu-plain-th stu-indent">{sub.title}</th>
          <td className="num">{sub.question_count}</td>
          <td className="num">{formatScore(sub.max_score)}</td>
          {timed && <td className="num" />}
        </tr>
      ))}
    </>
  );
}

/** Marking rules: each distinct summary with the number of questions that use it. */
export function MarkingTable({ marking }: { marking: ExamDetail['marking'] }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <caption className="sr-only">Marking rules</caption>
        <thead>
          <tr>
            <th scope="col">Marking rule</th>
            <th scope="col" className="num">Questions</th>
          </tr>
        </thead>
        <tbody>
          {marking.map((m) => (
            <tr key={m.summary}>
              <td>{m.summary}</td>
              <td className="num">{m.count}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
