import type { PaperQuestion, ResponsePayload } from '@/lib/types';

export interface InputProps {
  question: PaperQuestion;
  payload: ResponsePayload;
  /** Locked answers (committed) and finished sections are read-only. */
  disabled: boolean;
  /** `debounceMs` > 0 coalesces keystrokes; selections save at once. */
  onChange: (payload: ResponsePayload, debounceMs?: number) => void;
}

export const TYPING_DEBOUNCE_MS = 600;
