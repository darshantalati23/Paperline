import { useMemo, useState } from 'react';
import { Link, useParams } from 'react-router';
import { EmptyState, ErrorNotice, Loading } from '@/components/ui';
import { studentApi } from '../api';
import { useLoad } from '../hooks';
import { FilterBar, Navigator, matches, type Filter } from './Navigator';
import { QuestionCard } from './QuestionCard';

export function ReviewPage() {
  const { attemptId = '' } = useParams();
  const { data: review, loading, message, apiError, reload } = useLoad((s) => studentApi.review(attemptId, s), [attemptId]);
  const [filter, setFilter] = useState<Filter>('all');

  const visible = useMemo(
    () => new Set((review?.questions ?? []).filter((q) => matches(q, filter)).map((q) => q.key)),
    [review, filter],
  );

  if (loading && !review) return <Loading label="Loading review…" />;
  if (apiError?.code === 'solutions_not_released') {
    return (
      <div className="stu-doc">
        <p className="mb-2 text-sm"><Link to={`/results/${attemptId}`}>Back to result</Link></p>
        <h1>Review</h1>
        <div className="notice notice-info mt-3" role="status">
          <p className="font-medium">Solutions have not been released yet.</p>
          <p className="mt-1">
            Questions, correct answers and solutions are shown here once the administrators release them. This is often
            later than scores, for example after the examination has closed for everyone.
          </p>
        </div>
      </div>
    );
  }
  if (apiError?.code === 'results_not_released') {
    return <div className="stu-doc"><ErrorNotice message="Results have not been released yet." /></div>;
  }
  if (!review) {
    return (
      <div className="stu-doc">
        <ErrorNotice message={message ?? 'Could not load the review.'} onRetry={reload} />
        <p className="mt-3 text-sm"><Link to="/results">All results</Link></p>
      </div>
    );
  }

  const sectionTitle = new Map<string, string>();
  const subTitle = new Map<string, string>();
  for (const s of review.sections) {
    sectionTitle.set(s.id, s.title);
    for (const sub of s.subsections) subTitle.set(sub.id, sub.title);
  }
  const shownQuestions = review.questions.filter((q) => visible.has(q.key));
  const seenGroups = new Set<string>();
  let lastSection = '';
  let lastSub = '';

  return (
    <div className="stu-review">
      <aside className="stu-review-aside" aria-label="Review controls">
        <p className="mb-1 text-sm"><Link to={`/results/${attemptId}`}>Back to result</Link></p>
        <FilterBar questions={review.questions} filter={filter} onChange={setFilter} />
        <Navigator questions={review.questions} visible={visible} />
      </aside>

      <div className="stu-review-main">
        <header className="mb-4">
          <p className="eyebrow">Review</p>
          <h1>{review.attempt.exam_title}</h1>
          <p className="mt-1 text-sm text-soft" role="status" aria-live="polite">
            Showing {shownQuestions.length} of {review.questions.length} questions.
          </p>
        </header>

        {shownQuestions.length === 0 && <EmptyState title="No questions match this filter" />}

        {shownQuestions.map((q) => {
          const heads: React.ReactNode[] = [];
          if (q.section_id !== lastSection) {
            heads.push(<h2 key={`s-${q.section_id}`} className="stu-sec-head">{sectionTitle.get(q.section_id) ?? 'Section'}</h2>);
            lastSection = q.section_id;
            lastSub = '';
          }
          if (q.subsection_id && q.subsection_id !== lastSub) {
            heads.push(<p key={`u-${q.subsection_id}`} className="stu-sub-head">{subTitle.get(q.subsection_id)}</p>);
            lastSub = q.subsection_id;
          }
          const repeated = q.group_id != null && seenGroups.has(q.group_id);
          if (q.group_id) seenGroups.add(q.group_id);
          return (
            <div key={q.key}>
              {heads}
              <QuestionCard q={q} group={q.group_id ? review.groups[q.group_id] : undefined} repeatedGroup={repeated} />
            </div>
          );
        })}
      </div>
    </div>
  );
}
