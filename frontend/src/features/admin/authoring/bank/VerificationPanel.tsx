/** Verification controls shown beside the standalone question editor. */
import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { formatDateTime } from '@/lib/format';
import { SOURCE_LABELS, bankApi, type BankRow } from './bankApi';
import { VerificationBadge } from './VerificationBadge';
import { VerifyDialog } from './VerifyDialog';

export function VerificationPanel({ questionId, revision }: { questionId: string; revision: number | undefined }) {
  const [row, setRow] = useState<BankRow | null>(null);
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState(false);

  const load = () => bankApi.get(questionId).then((r) => { setRow(r); setFailed(false); }, () => setFailed(true));
  // Reload after each save: editing a verified question resets it to "needs review" on the server.
  useEffect(() => { void load(); }, [questionId, revision]); // eslint-disable-line react-hooks/exhaustive-deps

  if (failed && !row) return null;
  const v = row?.verification;
  return (
    <section className="panel p-4" aria-labelledby="verification-heading">
      <h2 id="verification-heading" className="mb-3 text-base">Verification</h2>
      {!row || !v ? <p className="text-sm text-mute">Loading…</p> : (
        <>
          <p className="flex flex-wrap items-center gap-2 text-sm">
            <VerificationBadge status={v.status} />
            <span className="text-mute">{SOURCE_LABELS[row.source]}</span>
          </p>
          {v.status === 'verified' && v.verified_by && <p className="mt-2 text-xs text-soft">By {v.verified_by}{v.verified_at ? `, ${formatDateTime(v.verified_at)}` : ''}</p>}
          {v.status === 'needs_review' && <p className="mt-2 text-xs text-soft">The question was changed after it was verified, or a reviewer flagged it. Check the key and solution, then verify it again.</p>}
          {v.note && <p className="mt-2 whitespace-pre-wrap text-sm">{v.note}</p>}
          {row.possible_duplicates?.length ? (
            <div className="notice notice-warning mt-3 text-sm" role="note">
              <strong>Possible duplicate.</strong> The text and options match
              {' '}{row.possible_duplicates.map((d, i) => (
                <span key={d.id}>{i > 0 && ', '}<Link to={`/admin/questions/${d.id}`}>{d.title || d.external_id || 'another question'}</Link>{d.is_archived ? ' (archived)' : ''}</span>
              ))}.
            </div>
          ) : null}
          <button type="button" className="btn btn-sm mt-3" onClick={() => setOpen(true)}>Set verification status…</button>
        </>
      )}
      <VerifyDialog
        question={open && row ? { id: row.id, title: row.title, status: row.verification_status, note: row.verification?.note ?? '' } : null}
        onClose={() => setOpen(false)}
        onDone={() => { setOpen(false); void load(); }}
      />
    </section>
  );
}
