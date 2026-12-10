import { EmptyState, ErrorNotice, Loading, PageHeader } from '@/components/ui';
import { userTimeZone } from '@/lib/format';
import { studentApi, type Availability, type CatalogueExam } from '../api';
import { useLoad, useServerNow } from '../hooks';
import { ExamRow } from './ExamRow';

interface Group {
  title: string;
  hint: string;
  states: Availability[];
  quiet?: boolean;
}

// Order reflects what the student most likely needs next.
const GROUPS: Group[] = [
  { title: 'In progress', hint: 'Attempts you have started and not yet submitted.', states: ['in_progress'] },
  { title: 'Available now', hint: 'You can start these today.', states: ['available'] },
  { title: 'Upcoming', hint: 'Not open yet.', states: ['upcoming'] },
  { title: 'Completed', hint: 'Submitted attempts.', states: ['completed'] },
  { title: 'Missed or closed', hint: 'No longer open for a new attempt.', states: ['missed', 'closed'], quiet: true },
];

export function CataloguePage() {
  const { data, loading, message, reload } = useLoad((signal) => studentApi.catalogue(signal), []);
  const now = useServerNow(data?.server_now);

  return (
    <div className="stu-page">
      <PageHeader
        title="Examinations"
        description={`Times are shown in your timezone (${userTimeZone}).`}
      />
      {loading && !data && <Loading label="Loading examinations…" />}
      {message && <ErrorNotice message={message} onRetry={reload} />}
      {data && data.exams.length === 0 && (
        <EmptyState title="No examinations yet">Published examinations will be listed here.</EmptyState>
      )}
      {data &&
        GROUPS.map((group) => {
          const exams: CatalogueExam[] = data.exams.filter((e) => group.states.includes(e.availability));
          if (exams.length === 0) return null;
          const headingId = `group-${group.states[0]}`;
          return (
            <section key={group.title} aria-labelledby={headingId} className={`stu-group ${group.quiet ? 'stu-group-quiet' : ''}`}>
              <div className="stu-group-head">
                <h2 id={headingId}>
                  {group.title} <span className="stu-count tabular">{exams.length}</span>
                </h2>
                <p className="text-sm text-mute">{group.hint}</p>
              </div>
              <ul className="stu-list">
                {exams.map((exam) => (
                  <ExamRow key={exam.id} exam={exam} now={now} />
                ))}
              </ul>
            </section>
          );
        })}
    </div>
  );
}
