import { useState } from 'react';
import { ApiError, errorMessage } from '@/lib/api';
import { formatDateTime } from '@/lib/format';
import { liveApi } from '../client';
import type { ReleaseState } from '../types';

/** Scores and solutions are released independently; solutions need the examination to be over. */
export function ReleaseControls({ examId, state, onChange }: { examId: string; state: ReleaseState; onChange: (s: ReleaseState) => void }) {
  const [busy, setBusy] = useState<'scores' | 'solutions' | null>(null);
  const [errors, setErrors] = useState<{ scores?: string; solutions?: string }>({});

  const toggle = async (what: 'scores' | 'solutions') => {
    const next = !(what === 'scores' ? state.scores_released : state.solutions_released);
    setBusy(what);
    setErrors({});
    try {
      onChange(await liveApi.release(examId, { [what]: next }));
    } catch (err) {
      const text = err instanceof ApiError && err.code === 'exam_still_running' ? err.message : errorMessage(err);
      setErrors({ [what]: text });
    } finally {
      setBusy(null);
    }
  };

  const row = (what: 'scores' | 'solutions', title: string, desc: string, released: boolean, at: string | null) => (
    <div className="ops-release">
      <div>
        <h3>{title}</h3>
        <p className="text-sm text-soft">{desc}</p>
        <p className="mt-1 text-sm">
          {released ? <span className="tag tag-success">Released</span> : <span className="tag">Not released</span>}{' '}
          {released && <span className="text-soft">since {formatDateTime(at)}</span>}
        </p>
        {errors[what] && <div className="notice notice-danger mt-2" role="alert">{errors[what]}</div>}
      </div>
      <button type="button" className={`btn ${released ? '' : 'btn-primary'}`} disabled={busy !== null} onClick={() => void toggle(what)}>
        {busy === what ? 'Working…' : released ? `Withdraw ${what}` : `Release ${what}`}
      </button>
    </div>
  );

  return (
    <section aria-labelledby="release-title" className="ops-block">
      <h2 id="release-title" className="text-lg">Release to students</h2>
      <div className="ops-release-grid">
        {row('scores', 'Scores', 'Students see their score, counts, rank and analytics.', state.scores_released, state.scores_released_at)}
        {row('solutions', 'Solutions', 'Students see every question with the answer key and solution. Only possible once nobody can still attempt the examination.', state.solutions_released, state.solutions_released_at)}
      </div>
    </section>
  );
}
