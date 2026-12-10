import { useMemo } from 'react';
import type { QuestionType } from '@/lib/types';
import { useResource } from '@/lib/useResource';
import { examApi } from '../client';
import type { TargetNode } from '../types';

export interface ExamQuestion {
  key: string;
  number: number;
  title: string;
  type: QuestionType;
}

function walk(node: TargetNode, out: ExamQuestion[]) {
  for (const item of node.items) out.push({ key: item.question.id, number: out.length + 1, title: item.question.title, type: item.question.type });
  for (const sub of node.subsections ?? []) walk(sub, out);
}

/** The exam's questions in paper order (question key = question id) and a label lookup. */
export function useExamQuestions(examId: string) {
  const tree = useResource(() => examApi.tree(examId), [examId]);
  const questions = useMemo(() => {
    const out: ExamQuestion[] = [];
    for (const s of tree.data?.sections ?? []) walk(s, out);
    return out;
  }, [tree.data]);
  const byKey = useMemo(() => new Map(questions.map((q) => [q.key, q])), [questions]);
  const label = (key: string) => {
    const q = byKey.get(key);
    return q ? `Q${q.number}. ${q.title}` : key ? `Question ${key.slice(0, 8)}` : '(whole attempt)';
  };
  return { questions, byKey, label, loading: tree.loading, error: tree.error, reload: tree.reload };
}

export const KIND_LABEL: Record<string, string> = {
  replace_key: 'New answer key',
  accept_answers: 'Accept additional answers',
  numeric_tolerance: 'Numeric tolerance',
  award_full: 'Award full marks',
  drop: 'Drop the question',
  marking_params: 'Change marking parameters',
  reset: 'Remove all overrides',
};

export const CLASS_LABEL: Record<string, string> = {
  correct: 'correct', partial: 'partly correct', incorrect: 'incorrect', unanswered: 'unanswered', dropped: 'dropped', error: 'error',
};
