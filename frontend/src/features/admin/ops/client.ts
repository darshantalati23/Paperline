/** Endpoint wrappers for the operations screens. */
import { api, ApiError, request } from '@/lib/api';
import { invalidateCatalogue } from '../authoring/catalogue';
import type {
  AttemptEvent, AttemptResult, CommitResult, ExamBrief, ExamResults, ImportJob, MonitorData,
  Params, Preset, ReleaseState, SampleQuestion, StrategyInfo, TargetTree, ValidationResult,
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

export const liveApi = {
  monitor: (id: string, signal?: AbortSignal) => api.get<MonitorData>(`/api/admin/exams/${id}/monitor`, signal),
  close: (id: string) =>
    api.post<{ status: string; closed_at: string | null; finalised_attempts: number }>(`/api/admin/exams/${id}/close`),
  forceSubmit: (attemptId: string) =>
    api.post<{ attempt_id: string; status: string; submit_reason: string }>(`/api/admin/attempts/${attemptId}/force-submit`),
  events: (attemptId: string) =>
    api.get<{ attempt: { id: string; student: string; status: string }; events: AttemptEvent[] }>(
      `/api/admin/attempts/${attemptId}/events`,
    ),
  results: (id: string, signal?: AbortSignal) => api.get<ExamResults>(`/api/admin/exams/${id}/results`, signal),
  release: (id: string, body: { scores?: boolean; solutions?: boolean }) =>
    api.post<ReleaseState>(`/api/admin/exams/${id}/release`, body),
  csvUrl: (id: string) => `/api/admin/exams/${id}/results.csv`,
  attemptResult: (attemptId: string) => api.get<AttemptResult>(`/api/admin/attempts/${attemptId}/result`),
};
