import { VERIFICATION_LABELS, type Verification } from './bankApi';

const CLASS: Record<Verification, string> = {
  verified: 'tag-success',
  needs_review: 'tag-warning',
  unverified: '',
};

/** Verification state as text plus a tick / dot, never colour alone. */
export function VerificationBadge({ status, className = '' }: { status: Verification | undefined; className?: string }) {
  const s: Verification = status ?? 'unverified';
  const mark = s === 'verified' ? '✓ ' : s === 'needs_review' ? '! ' : '';
  return <span className={`tag ${CLASS[s]} ${className}`}>{mark}{VERIFICATION_LABELS[s]}</span>;
}
