import { STATE_LABELS } from '../logic/questionState';
import type { QuestionStateName } from '../types';

/** Legend swatch. Shape differs per state so colour is never the only cue. */
export function StateMarker({ state, children }: { state: QuestionStateName; children?: React.ReactNode }) {
  return (
    <span className={`cbt-st cbt-st--${state}`} aria-hidden="true" title={STATE_LABELS[state]}>
      {children}
    </span>
  );
}
