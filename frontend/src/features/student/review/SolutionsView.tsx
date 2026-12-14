import { useEffect, useMemo, useState } from 'react';
import { Link, useLocation } from 'react-router';
import { PrintHeader } from '@/components/PrintHeader';
import { EmptyState, ErrorNotice, Loading } from '@/components/ui';
import type { Appeal } from '../analyticsTypes';
import { analyticsApi, studentApi, type Review } from '../api';
import { useLoad } from '../hooks';
import { NotReleased, PendingReviewNotice } from '../results/common';
import { SOLUTION_FILTERS, filterAvailable, matchesFilter, toSubject, type SolutionFilter } from '../results/derive';
import { CLASSIFICATION_LABEL } from '../labels';
import { FilterBar, Navigator, type NavItem } from './Navigator';
import { QuestionCard } from './QuestionCard';

/**
 * Question-wise review, used both as the "Solutions" tab and as the stand-alone
 * `/results/:id/review` page. Question content and the release-aware fields come
 * from `review`; time classes, revisits and bookmarks come from the analytics
 * `questions` endpoint (optional: the page works without it).
 */
export function SolutionsView({ attemptId, standalone = false }: { attemptId: string; standalone?: boolean }) {
  const review = useLoad((s) => studentApi.review(attemptId, s), [attemptId]);
  const analytics = useLoad((s) => analyticsApi.questions(attemptId, s).catch(() => null), [attemptId]);
  const appealsLoad = useLoad((s) => studentApi.appeals(attemptId, s).catch(() => ({ appeals: [] as Appeal[] })), [attemptId]);
  const [filter, setFilter] = useState<SolutionFilter>('all');
  const [saved, setSaved] = useState<Set<string>>(new Set());
  const [created, setCreated] = useState<Appeal[]>([]);
  const location = useLocation();

  const data = review.data;
  const aq = analytics.data;
  const byKey = useMemo(() => new Map((aq?.questions ?? []).map((q) => [q.key, q])), [aq]);
  const haveResponses = !!data?.questions.some((q) => q.response);
  const haveAnalytics = !!aq;

  const subjects = useMemo(
    () => new Map((data?.questions ?? []).map((q) => [q.key, toSubject(q, byKey.get(q.key), saved.has(q.key))])),
    [data, byKey, saved],
  );
  const counts = useMemo(
    () => Object.fromEntries(SOLUTION_FILTERS.map((f) => [f.id, [...subjects.values()].filter((s) => matchesFilter(s, f.id)).length])) as Record<SolutionFilter, number>,
    [subjects],
  );
  const visible = useMemo(
    () => new Set([...subjects].filter(([, s]) => matchesFilter(s, filter)).map(([k]) => k)),
    [subjects, filter],
  );

  // Links from other tabs point at `#q-<key>`; scroll there once the cards exist.
  useEffect(() => {
    if (!data || !location.hash.startsWith('#q-')) return;
    const el = document.getElementById(location.hash.slice(1));
    if (el) {
      el.scrollIntoView({ block: 'start' });
      el.focus({ preventScroll: true });
    }
  }, [data, location.hash]);

  if (review.loading && !data) return <Loading label="Loading questions and solutions…" />;
  if (review.apiError?.code === 'solutions_not_released') {
    return (
      <div className="notice notice-info" role="status">
        <p className="font-medium">Solutions have not been released yet.</p>
        <p className="mt-1">
          Questions, correct answers and solutions are shown here once the administrators release them. This is often later than
          scores, for example after the examination has closed for everyone.
        </p>
      </div>
    );
  }
  if (review.apiError?.code === 'results_not_released') return <NotReleased what="Your result" />;
  if (review.apiError?.code === 'result_pending_review') return <PendingReviewNotice message={review.apiError.message} />;
  if (!data) {
    return <ErrorNotice message={review.message ?? 'Could not load the questions.'} onRetry={review.reload} />;
  }

  const sectionTitle = new Map<string, string>();
  const subTitle = new Map<string, string>();
  for (const s of data.sections) {
    sectionTitle.set(s.id, s.title);
    for (const sub of s.subsections) subTitle.set(sub.id, sub.title);
  }
  const shown = data.questions.filter((q) => visible.has(q.key));
  const seenGroups = new Set<string>();
  let lastSection = '';
  let lastSub = '';
  const appealsFor = (key: string) => [...(appealsLoad.data?.appeals ?? []).filter((a) => !created.some((c) => c.id === a.id)), ...created].filter((a) => a.question_key === key);
  const items: NavItem[] = data.questions.map((q) => ({
    key: q.key,
    number: q.number,
    classification: byKey.get(q.key)?.result ?? q.classification,
    marked: !!(byKey.get(q.key)?.marked_for_review ?? q.response?.marked_for_review),
  }));
  const hidden = filterHidden(data, haveAnalytics, haveResponses);

  return (
    <div className="stu-review">
      <aside className="stu-review-aside stu-noprint" aria-label="Solution controls">
        {standalone && <p className="mb-1 text-sm"><Link to={`/results/${attemptId}`}>Back to result</Link></p>}
        <FilterBar counts={counts} filter={filter} onChange={setFilter} haveAnalytics={haveAnalytics} haveResponses={haveResponses} />
        <Navigator items={items} visible={visible} />
        <button type="button" className="btn btn-sm" onClick={() => window.print()}>Print solutions report</button>
      </aside>

      <div className="stu-review-main">
        {standalone && <PrintHeader report="Solutions report" />}
        <header className="mb-4">
          {standalone && <p className="eyebrow">Solutions</p>}
          {standalone && <h1>{data.attempt.exam_title}</h1>}
          <p className="mt-1 text-sm text-soft" role="status" aria-live="polite">
            Showing {shown.length} of {data.questions.length} questions.
            {filter !== 'all' && ' Filter: ' + SOLUTION_FILTERS.find((f) => f.id === filter)?.label + '.'}
          </p>
          <p className="stu-print-only mt-1 text-sm">
            {Object.entries(CLASSIFICATION_LABEL)
              .map(([id, label]) => ({ label, n: items.filter((i) => i.classification === id && visible.has(i.key)).length }))
              .filter((c) => c.n > 0)
              .map((c) => `${c.label}: ${c.n}`)
              .join(' · ')}
            {standalone && ' · Viewing time is not solving time.'}
          </p>
          {hidden.length > 0 && (
            <p className="mt-1 text-sm text-soft">Not released yet: {hidden.join('; ')}.</p>
          )}
          {!haveAnalytics && (
            <p className="mt-1 text-sm text-soft">Time, revisit and negative-marks filters appear once the detailed breakdown is released.</p>
          )}
        </header>

        {shown.length === 0 && (
          <EmptyState title="No questions match this filter">
            {filterAvailable(filter, haveAnalytics, haveResponses) ? 'Try another filter.' : ''}
            <div className="mt-2"><button type="button" className="btn btn-sm" onClick={() => setFilter('all')}>Show all questions</button></div>
          </EmptyState>
        )}

        {shown.map((q) => {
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
            <div key={q.key} className="stu-q-wrap">
              {heads}
              <QuestionCard
                attemptId={attemptId}
                q={q}
                group={q.group_id ? data.groups[q.group_id] : undefined}
                repeatedGroup={repeated}
                analytics={byKey.get(q.key)}
                classLabels={aq?.classification_labels}
                bookmarked={saved.has(q.key) || !!byKey.get(q.key)?.bookmarked}
                onBookmarked={(k) => setSaved((prev) => new Set(prev).add(k))}
                appeals={appealsFor(q.key)}
                onAppealCreated={(a) => setCreated((prev) => [...prev, a])}
              />
            </div>
          );
        })}
      </div>
    </div>
  );
}

function filterHidden(review: Review, haveAnalytics: boolean, haveResponses: boolean): string[] {
  const out: string[] = [];
  const v = review.visible;
  if (v) {
    if (!v.responses && !haveResponses) out.push('your answers and marks per question');
    if (!v.answers) out.push('correct answers and explanations');
    if (!v.solutions) out.push('worked solutions');
  }
  void haveAnalytics;
  return out;
}
