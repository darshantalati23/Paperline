import type { ReactNode } from 'react';
import { QUESTION_TYPE_LABELS, type QuestionType } from '@/lib/types';
import { analyticsApi } from '../../api';
import type { GroupRow } from '../../analyticsTypes';
import { useLoad } from '../../hooks';
import { Definition, LoadBoundary, Notice } from '../common';
import { marks, percent, seconds } from '../derive';

/** Every group table uses the same columns, each with its own denominator spelled out. */
function GroupTable({ caption, firstHeading, rows, extra }: { caption: string; firstHeading: string; rows: { id: string; label: ReactNode; sub?: boolean; row: GroupRow; extra?: ReactNode }[]; extra?: string }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>
            <th scope="col">{firstHeading}</th>
            <th scope="col" className="num">Questions</th>
            <th scope="col" className="num">Attempted</th>
            <th scope="col" className="num">Correct</th>
            <th scope="col" className="num">Partial</th>
            <th scope="col" className="num">Incorrect</th>
            <th scope="col" className="num">Marks</th>
            <th scope="col" className="num">Share of marks</th>
            <th scope="col" className="num">Strict accuracy</th>
            <th scope="col" className="num">Viewing time</th>
            {extra && <th scope="col">{extra}</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ id, label, sub, row, extra: cell }) => (
            <tr key={id} className={sub ? 'stu-sub-row' : undefined}>
              <th scope="row" className={`stu-plain-th ${sub ? 'stu-indent' : ''}`}>{label}</th>
              <td className="num">{row.questions}</td>
              <td className="num">{row.attempted}</td>
              <td className="num">{row.correct}</td>
              <td className="num">{row.partial}</td>
              <td className="num">{row.incorrect}</td>
              <td className="num">{marks(row.marks)} / {marks(row.max_marks)}</td>
              <td className="num">{percent(row.marks_ratio)}</td>
              <td className="num">{row.attempted > 0 ? <>{percent(row.strict_accuracy)} <span className="text-mute">({row.correct} of {row.attempted})</span></> : '—'}</td>
              <td className="num">{row.viewing_seconds > 0 ? seconds(row.viewing_seconds) : '—'}</td>
              {extra && <td>{cell}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

const cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) : 'Not set');

export function SectionsTab({ attemptId }: { attemptId: string }) {
  const st = useLoad((s) => analyticsApi.sectionsTopics(attemptId, s), [attemptId]);
  const d = st.data;
  return (
    <LoadBoundary loading={st.loading} hasData={!!d} message={st.message} apiError={st.apiError} reload={st.reload} what="Sections and topics">
      {d && (
        <div>
          <p className="text-sm text-soft">
            Each row states its own denominators. Strict accuracy is fully correct answers out of attempted answers; share of marks is marks earned out of the maximum for those questions.
          </p>

          <section aria-labelledby="h-sec" className="stu-block">
            <h2 id="h-sec">Sections and subsections</h2>
            <GroupTable
              caption="Marks, accuracy and viewing time by section and subsection"
              firstHeading="Section"
              rows={d.sections.flatMap((s) => [
                { id: s.id, label: s.title, row: s },
                ...s.subsections.map((u) => ({ id: u.id, label: u.title, sub: true, row: u })),
              ])}
            />
          </section>

          <section aria-labelledby="h-type" className="stu-block">
            <h2 id="h-type">By question type</h2>
            <GroupTable
              caption="Results by question type"
              firstHeading="Type"
              rows={d.by_question_type.map((r) => ({ id: r.type, label: QUESTION_TYPE_LABELS[r.type as QuestionType] ?? r.type, row: r }))}
            />
          </section>

          <section aria-labelledby="h-diff" className="stu-block">
            <h2 id="h-diff">By difficulty</h2>
            <GroupTable
              caption="Results by difficulty as tagged by the setter"
              firstHeading="Difficulty"
              rows={d.by_difficulty.map((r) => ({ id: r.difficulty || 'none', label: cap(r.difficulty), row: r }))}
            />
          </section>

          <section aria-labelledby="h-topic" className="stu-block">
            <h2 id="h-topic">By topic</h2>
            <Notice title="Topics overlap.">
              {d.topic_overlap.note} Here {d.topic_overlap.tagged_questions} tagged question{d.topic_overlap.tagged_questions === 1 ? '' : 's'} produce {d.topic_overlap.sum_of_topic_question_counts} topic memberships
              {d.topic_overlap.untagged_questions > 0 ? `, and ${d.topic_overlap.untagged_questions} question${d.topic_overlap.untagged_questions === 1 ? ' has' : 's have'} no topic` : ''}; the rows below are never totalled.
            </Notice>
            {d.topics.length === 0 ? (
              <p className="mt-2 text-sm text-soft">No questions in this paper are tagged with topics.</p>
            ) : (
              <div className="mt-2">
                <GroupTable
                  caption="Results by topic; rows overlap"
                  firstHeading="Topic"
                  extra="Flag"
                  rows={d.topics.map((t) => ({
                    id: t.topic,
                    label: t.topic,
                    row: t,
                    extra: t.weak ? 'Review suggested' : '',
                  }))}
                />
                <Definition>
                  A topic is marked for review when you earned less than {Math.round(d.thresholds.weak_topic_ratio * 100)}% of its marks over at least {d.thresholds.weak_topic_min_questions} questions. It is a prompt to look again, not a verdict.
                </Definition>
              </div>
            )}
          </section>
        </div>
      )}
    </LoadBoundary>
  );
}
