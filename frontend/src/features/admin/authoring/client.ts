/** Typed wrappers around the admin authoring endpoints. */
import { api } from '@/lib/api';
import type {
  Accommodation,
  UserTemplate,
  Exam,
  ExamTemplate,
  PaperReport,
  PassageGroup,
  Preset,
  Question,
  QuestionBrief,
  StrategyInfo,
  Tree,
  ValidationResult,
  EditableFields,
} from './types';

export const examApi = {
  list: () => api.get<{ results: Exam[] }>('/api/admin/exams').then((r) => r.results),
  get: (id: string) => api.get<Exam>(`/api/admin/exams/${id}`),
  create: (title: string, template: string) => api.post<Exam>('/api/admin/exams', { title, template }),
  patch: (id: string, body: Record<string, unknown>) => api.patch<Exam>(`/api/admin/exams/${id}`, body),
  remove: (id: string) => api.del<void>(`/api/admin/exams/${id}`),
  duplicate: (id: string) => api.post<Exam>(`/api/admin/exams/${id}/duplicate`),
  templates: () => api.get<{ templates: ExamTemplate[] }>('/api/admin/exams/templates').then((r) => r.templates),
  tree: (id: string) => api.get<Tree>(`/api/admin/exams/${id}/tree`),
  summary: (id: string) => api.get<PaperReport>(`/api/admin/exams/${id}/summary`),
  publish: (id: string) => api.post<{ exam: Exam; version: number }>(`/api/admin/exams/${id}/publish`),
  unpublish: (id: string) => api.post<{ exam: Exam }>(`/api/admin/exams/${id}/unpublish`),
  saveAsTemplate: (id: string, name: string, description: string) =>
    api.post<UserTemplate>(`/api/admin/exams/${id}/save-as-template`, { name, description }),
  userTemplates: () => api.get<{ templates: UserTemplate[] }>('/api/admin/exam-templates').then((r) => r.templates),
  deleteTemplate: (id: string) => api.del<void>(`/api/admin/exam-templates/${id.replace(/^user:/, '')}`),
};

export interface AccommodationInput {
  email?: string;
  user_id?: string;
  extra_seconds?: number;
  note?: string;
}

export const accommodationApi = {
  list: (examId: string) =>
    api.get<{ results: Accommodation[] }>(`/api/admin/exams/${examId}/accommodations`).then((r) => r.results),
  create: (examId: string, body: AccommodationInput) => api.post<Accommodation>(`/api/admin/exams/${examId}/accommodations`, body),
  patch: (examId: string, id: string, body: { extra_seconds?: number; note?: string }) =>
    api.patch<Accommodation>(`/api/admin/exams/${examId}/accommodations/${id}`, body),
  remove: (examId: string, id: string) => api.del<void>(`/api/admin/exams/${examId}/accommodations/${id}`),
};

export type ItemBulkAction = 'move' | 'remove' | 'pin' | 'unpin' | 'set_variant';

export interface LayoutPayload {
  sections: { id: string; items: string[]; subsections: { id: string; items: string[] }[] }[];
}

export const treeApi = {
  addNode: (examId: string, body: { kind?: string; parent_id?: string | null; title?: string }) =>
    api.post<Tree & { created_id: string }>(`/api/admin/exams/${examId}/nodes`, body),
  patchNode: (examId: string, nodeId: string, body: Record<string, unknown>) =>
    api.patch<Tree>(`/api/admin/exams/${examId}/nodes/${nodeId}`, body),
  deleteNode: (examId: string, nodeId: string) => api.del<Tree>(`/api/admin/exams/${examId}/nodes/${nodeId}`),
  layout: (examId: string, layout: LayoutPayload) => api.post<Tree>(`/api/admin/exams/${examId}/layout`, layout),
  addItems: (examId: string, nodeId: string, questionIds: string[]) =>
    api.post<Tree>(`/api/admin/exams/${examId}/items`, { node_id: nodeId, question_ids: questionIds }),
  patchItem: (examId: string, itemId: string, body: { pin_position?: boolean; variant_key?: string }) =>
    api.patch<Tree>(`/api/admin/exams/${examId}/items/${itemId}`, body),
  removeItem: (examId: string, itemId: string) => api.del<Tree>(`/api/admin/exams/${examId}/items/${itemId}`),
  bulkItems: (examId: string, body: { item_ids: string[]; action: ItemBulkAction; node_id?: string; variant_key?: string }) =>
    api.post<{ action: string; count: number; tree: Tree }>(`/api/admin/exams/${examId}/items/bulk`, body),
  duplicateItems: (examId: string, itemIds: string[]) =>
    api.post<{ created_item_ids: string[]; tree: Tree }>(`/api/admin/exams/${examId}/items/duplicate`, { item_ids: itemIds }),
  createQuestion: (examId: string, nodeId: string, fields: Partial<EditableFields> & { type: string }) =>
    api.post<{ question: Question; tree: Tree }>(`/api/admin/exams/${examId}/questions`, { node_id: nodeId, ...fields }),
};

export interface BankQuery {
  q?: string;
  type?: string;
  difficulty?: string;
  topic?: string;
  preset?: string;
  exclude_exam?: string;
  archived?: boolean;
  limit?: number;
  offset?: number;
}

export const questionApi = {
  list: (query: BankQuery, signal?: AbortSignal) => {
    const params = new URLSearchParams();
    for (const [k, v] of Object.entries(query)) {
      if (v === undefined || v === '' || v === false) continue;
      params.set(k, v === true ? '1' : String(v));
    }
    return api.get<{ count: number; results: QuestionBrief[] }>(`/api/admin/questions?${params}`, signal);
  },
  get: (id: string) => api.get<Question>(`/api/admin/questions/${id}`),
  create: (fields: Partial<EditableFields> & { type: string }) => api.post<Question>('/api/admin/questions', fields),
  patch: (id: string, body: Record<string, unknown>) => api.patch<Question>(`/api/admin/questions/${id}`, body),
  remove: (id: string) => api.del<void>(`/api/admin/questions/${id}`),
  duplicate: (id: string) => api.post<Question>(`/api/admin/questions/${id}/duplicate`),
  validate: (body: Record<string, unknown>) => api.post<ValidationResult>('/api/admin/questions/validate', body),
  topics: () => api.get<{ topics: string[] }>('/api/admin/topics').then((r) => r.topics),
  groups: () => api.get<{ results: PassageGroup[] }>('/api/admin/groups').then((r) => r.results),
  createGroup: (body: { title: string; content_md: string }) => api.post<PassageGroup>('/api/admin/groups', body),
  patchGroup: (id: string, body: Partial<{ title: string; content_md: string }>) =>
    api.patch<PassageGroup>(`/api/admin/groups/${id}`, body),
};

export const gradingApi = {
  strategies: () => api.get<{ strategies: StrategyInfo[] }>('/api/admin/grading/strategies').then((r) => r.strategies),
  presets: () => api.get<{ presets: Preset[] }>('/api/admin/grading/presets').then((r) => r.presets),
};

export interface UploadedAsset {
  id: string;
  url: string;
  markdown: string;
  original_name: string;
}

export function uploadImage(file: File): Promise<UploadedAsset> {
  const form = new FormData();
  form.append('file', file);
  return api.upload<UploadedAsset>('/api/admin/assets', form);
}
