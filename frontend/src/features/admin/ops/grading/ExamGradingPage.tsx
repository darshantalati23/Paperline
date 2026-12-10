/** /admin/exams/:examId/grading — grading issues, regrades, grade-run history and appeals. */
import { useState } from 'react';
import { useParams } from 'react-router';
import { AdminPage } from '@/app/layouts';
import { ErrorNotice, Loading } from '@/components/ui';
import { useResource } from '@/lib/useResource';
import { ExamTabs } from '../../shared/ExamTabs';
import { examApi, gradingOpsApi } from '../client';
import { AppealsPanel } from './AppealsPanel';
import { IssuesPanel } from './IssuesPanel';
import { RegradeBuilder } from './RegradeBuilder';
import { GradeHistoryDrawer, RunHistory } from './RunHistory';
import { useExamQuestions } from './questions';

type Section = 'regrade' | 'history' | 'appeals';

export function ExamGradingPage() {
  const { examId = '' } = useParams();
  const exam = useResource(() => examApi.get(examId), [examId]);
  const issues = useResource(() => gradingOpsApi.issues(examId), [examId]);
  const runs = useResource(() => gradingOpsApi.runs(examId), [examId]);
  const appealsCount = useResource(() => gradingOpsApi.appeals(examId), [examId]);
  const { questions, label, loading: qLoading, error: qError } = useExamQuestions(examId);
  const [section, setSection] = useState<Section>('regrade');
  const [history, setHistory] = useState<{ id: string; student: string } | null>(null);

  const refresh = () => { void issues.reload(); void runs.reload(); void appealsCount.reload(); void exam.reload(); };
  const open = appealsCount.data ? appealsCount.data.counts.open + appealsCount.data.counts.under_review : 0;
  const tabs: { id: Section; label: string }[] = [
    { id: 'regrade', label: 'Regrade' },
    { id: 'history', label: `Grade runs${runs.data ? ` (${runs.data.runs.length})` : ''}` },
    { id: 'appeals', label: `Appeals${appealsCount.data ? ` (${open} open)` : ''}` },
  ];

  return (
    <>
      <ExamTabs examId={examId} title={exam.data?.title ?? 'Examination'} status={exam.data?.status} />
      <AdminPage wide>
        <div className="ops-stack">
          {issues.error && <ErrorNotice message={issues.error} onRetry={() => void issues.reload()} />}
          {issues.loading && !issues.data ? <Loading /> : issues.data && <IssuesPanel examId={examId} issues={issues.data} label={label} onChanged={refresh} />}

          <nav className="ops-subnav" aria-label="Grading sections">
            {tabs.map((t) => (
              <button key={t.id} type="button" className="ops-subnav-btn" aria-current={section === t.id ? 'page' : undefined} onClick={() => setSection(t.id)}>{t.label}</button>
            ))}
          </nav>

          {qError && <ErrorNotice message={qError} />}
          {section === 'regrade' && (qLoading && questions.length === 0 ? <Loading /> : (
            <RegradeBuilder
              examId={examId} questions={questions} label={label} effective={runs.data?.effective_adjustments ?? []}
              onApplied={refresh} onHistory={(id, student) => setHistory({ id, student })}
            />
          ))}
          {section === 'history' && (runs.error ? <ErrorNotice message={runs.error} onRetry={() => void runs.reload()} /> : !runs.data ? <Loading /> : (
            <RunHistory examId={examId} runs={runs.data} label={label} onHistory={(id, student) => setHistory({ id, student })} />
          ))}
          {section === 'appeals' && <AppealsPanel examId={examId} runs={runs.data} label={label} onChanged={refresh} />}
        </div>
      </AdminPage>
      <GradeHistoryDrawer attemptId={history?.id ?? null} student={history?.student ?? ''} label={label} onClose={() => setHistory(null)} />
    </>
  );
}
