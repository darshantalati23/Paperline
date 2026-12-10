/** Endpoint wrappers for the operations screens. */
import { api, ApiError, request } from '@/lib/api';
import { invalidateCatalogue } from '../authoring/catalogue';
import type {
  Adjustment, Announcement, AnalyticsSummary, Appeal, AppealList, AppealStatus, AttemptEvent, AttemptGradeHistory,
  AttemptResult, AttemptTiming, CommitResult, ExamBrief, ExamResults, GradeRuns, GradingIssues, ImportJob, IncidentsData,
  ItemAnalysis, MonitorData, Params, Preset, QuestionDetail, RegradePreview, ReleaseBody, ReleaseState, RetryResult,
  SampleQuestion, StrategyInfo, TargetTree, ValidationResult,
} from './types';

const G = '/api/admin/grading';
const I = '/api/admin/imports';

export const gradingApi = {
  strategies: () => api.get<{ strategies: StrategyInfo[] }>(`${G}/strategies`).then((r) => r.strategies),
  presets: () => api.get<{ presets: Preset[] }>(`${G}/presets`).then((r) => r.presets),
  preset: (key: string) => api.get<Preset>(`${G}/presets/${encodeURIComponent(key)}`),
  // Every mutation drops the builder's cached preset catalogue (see authoring/catalogue.ts).
  create: (body: { key: string; name: string; description: string; strategy: string; params: Params; notes: string }) =>
    api.post<Preset>(`${G}/presets`, body).finally(invalidateCatalogue),
  addVersion: (key: string, body: { strategy: string; params: Params; notes: string }) =>
    api.post<Preset>(`${G}/presets/${encodeURIComponent(key)}/versions`, body).finally(invalidateCatalogue),
  patch: (key: string, body: { name?: string; description?: string; archived?: boolean }) =>
    api.patch<Preset>(`${G}/presets/${encodeURIComponent(key)}`, body).finally(invalidateCatalogue),
  validate: (strategy: string, params: Params, sample: SampleQuestion | null, signal?: AbortSignal) =>
    request<ValidationResult>(`${G}/validate`, {
      method: 'POST',
      signal,
      body: {
        strategy,
        params,
        ...(sample
          ? {
              sample: {
                type: sample.type,
                definition: { options: sample.options.map((id) => ({ id, content_md: id.toUpperCase() })) },
                answer_key: { correct: sample.correct },
              },
            }
          : {}),
      },
    }),
};

/** Markdown endpoints answer text/markdown, which `api` does not parse. */
export async function fetchText(path: string): Promise<string> {
  const response = await fetch(path, { credentials: 'same-origin' });
  if (!response.ok) {
    let message = response.statusText;
    try {
      message = (await response.json()).error?.message ?? message;
    } catch {
      /* not JSON */
    }
    throw new ApiError(response.status, { code: `http_${response.status}`, message });
  }
  return response.text();
}

export const importApi = {
  jobs: () => api.get<{ results: ImportJob[] }>(`${I}/jobs`).then((r) => r.results),
  job: (id: string) => api.get<ImportJob>(`${I}/jobs/${id}`),
  upload: (file: File) => {
    const form = new FormData();
    form.append('file', file);
    return api.upload<ImportJob>(`${I}/upload`, form);
  },
  discard: (id: string) => api.del<void>(`${I}/jobs/${id}`),
  // A commit can add grading presets to the library.
  commit: (id: string, body: unknown) => api.post<CommitResult>(`${I}/jobs/${id}/commit`, body).finally(invalidateCatalogue),
  schemas: () => api.get<{ format_version: string; schemas: Record<string, unknown> }>(`${I}/schemas`),
  spec: () => fetchText(`${I}/spec`),
  prompt: (opts: { verify: boolean; title: string; notes: string }) => {
    const q = new URLSearchParams({ verify_solutions: opts.verify ? '1' : '0' });
    if (opts.title.trim()) q.set('exam_title', opts.title.trim());
    if (opts.notes.trim()) q.set('notes', opts.notes.trim());
    return fetchText(`${I}/prompt?${q}`);
  },
  sampleUrl: `${I}/sample.zip`,
};

export const examApi = {
  get: (id: string) => api.get<ExamBrief>(`/api/admin/exams/${id}`),
  drafts: () => api.get<{ results: ExamBrief[] }>('/api/admin/exams?status=draft').then((r) => r.results),
  tree: (id: string) => api.get<TargetTree>(`/api/admin/exams/${id}/tree`),
};

const A = '/api/admin';

export const liveApi = {
  monitor: (id: string, signal?: AbortSignal, status?: string) =>
    api.get<MonitorData>(`${A}/exams/${id}/monitor${status ? `?status=${encodeURIComponent(status)}` : ''}`, signal),
  close: (id: string) =>
    api.post<{ status: string; closed_at: string | null; finalised_attempts: number }>(`${A}/exams/${id}/close`),
  forceSubmit: (attemptId: string) =>
    api.post<{ attempt_id: string; status: string; submit_reason: string }>(`${A}/attempts/${attemptId}/force-submit`),
  bulkForceSubmit: (examId: string, attemptIds: string[]) =>
    api.post<{ submitted: { attempt_id: string; status: string; submit_reason: string }[]; skipped: { attempt_id: string; reason: string }[] }>(
      `${A}/exams/${examId}/force-submit`, { attempt_ids: attemptIds }),
  timing: (attemptId: string) => api.get<AttemptTiming>(`${A}/attempts/${attemptId}/timing`),
  pause: (attemptId: string, reason: string) => api.post<AttemptTiming>(`${A}/attempts/${attemptId}/pause`, { reason }),
  resume: (attemptId: string, reason: string) => api.post<AttemptTiming>(`${A}/attempts/${attemptId}/resume`, { reason }),
  adjustDeadline: (attemptId: string, body: { extra_seconds?: number; deadline_at?: string; reason: string }) =>
    api.post<AttemptTiming>(`${A}/attempts/${attemptId}/adjust-deadline`, body),
  announcements: (examId: string) => api.get<{ announcements: Announcement[] }>(`${A}/exams/${examId}/announcements`),
  announce: (examId: string, message: string) => api.post<Announcement>(`${A}/exams/${examId}/announcements`, { message }),
  incidents: (examId: string, attemptId?: string) =>
    api.get<IncidentsData>(`${A}/exams/${examId}/incidents${attemptId ? `?attempt_id=${attemptId}` : ''}`),
  events: (attemptId: string) =>
    api.get<{ attempt: { id: string; student: string; status: string }; events: AttemptEvent[] }>(
      `${A}/attempts/${attemptId}/events`,
    ),
  results: (id: string, signal?: AbortSignal) => api.get<ExamResults>(`${A}/exams/${id}/results`, signal),
  releaseState: (id: string) => api.get<ReleaseState>(`${A}/exams/${id}/release`),
  release: (id: string, body: ReleaseBody | { scores?: boolean; solutions?: boolean }) =>
    api.post<ReleaseState>(`${A}/exams/${id}/release`, body),
  csvUrl: (id: string) => `${A}/exams/${id}/results.csv`,
  attemptResult: (attemptId: string) => api.get<AttemptResult>(`${A}/attempts/${attemptId}/result`),
};

export const gradingOpsApi = {
  issues: (examId: string) => api.get<GradingIssues>(`${A}/exams/${examId}/grading-issues`),
  retryAll: (examId: string, reason?: string) => api.post<RetryResult>(`${A}/exams/${examId}/regrade-errors`, { reason: reason ?? '' }),
  retryAttempt: (attemptId: string, reason?: string) => api.post<RetryResult>(`${A}/attempts/${attemptId}/retry-grading`, { reason: reason ?? '' }),
  runs: (examId: string) => api.get<GradeRuns>(`${A}/exams/${examId}/grade-runs`),
  history: (attemptId: string) => api.get<AttemptGradeHistory>(`${A}/attempts/${attemptId}/grade-history`),
  preview: (examId: string, adjustments: Adjustment[], reason: string) =>
    api.post<RegradePreview>(`${A}/exams/${examId}/regrade/preview`, { adjustments, reason }),
  apply: (examId: string, adjustments: Adjustment[], reason: string, previewToken: string) =>
    api.post<{ run: GradeRuns['current_run']; summary: RegradePreview['summary']; preview_token: string }>(
      `${A}/exams/${examId}/regrade/apply`, { adjustments, reason, preview_token: previewToken }),
  appeals: (examId: string, status?: string) =>
    api.get<AppealList>(`${A}/exams/${examId}/appeals${status ? `?status=${status}` : ''}`),
  updateAppeal: (id: string, body: { status?: AppealStatus; admin_response?: string; regrade_run_id?: string | null }) =>
    api.patch<Appeal>(`${A}/appeals/${id}`, body),
  question: (id: string) => api.get<QuestionDetail>(`${A}/questions/${id}`),
};

export const analyticsApi = {
  summary: (examId: string, passMark?: string, signal?: AbortSignal) =>
    api.get<AnalyticsSummary>(`${A}/analytics/exams/${examId}/summary${passMark ? `?pass_mark=${encodeURIComponent(passMark)}` : ''}`, signal),
  items: (examId: string, signal?: AbortSignal) => api.get<ItemAnalysis>(`${A}/analytics/exams/${examId}/items`, signal),
  itemsCsvUrl: (examId: string) => `${A}/analytics/exams/${examId}/items.csv`,
};
