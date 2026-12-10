import { useMemo } from 'react';
import { useParams } from 'react-router';
import { PreviewApi } from './api/previewApi';
import { RemoteApi } from './api/consoleApi';
import { ConsoleRoot } from './ConsoleRoot';

/** Route /attempt/:attemptId — the live student console. */
export function AttemptConsolePage() {
  const { attemptId = '' } = useParams();
  const api = useMemo(() => new RemoteApi(attemptId), [attemptId]);
  return <ConsoleRoot key={attemptId} api={api} />;
}

/** Route /admin/exams/:examId/preview — same console, all state local. */
export function PreviewConsolePage() {
  const { examId = '' } = useParams();
  const api = useMemo(() => new PreviewApi(examId), [examId]);
  return <ConsoleRoot key={examId} api={api} />;
}
