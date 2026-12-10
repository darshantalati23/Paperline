import { useEffect } from 'react';
import type { Banner as BannerData } from '../hooks/useConsole';

/** Non-blocking notice (time warnings, rejected writes). Announced politely to assistive tech. */
export function Banner({ banner, onDismiss }: { banner: BannerData | null; onDismiss: () => void }) {
  useEffect(() => {
    if (!banner || banner.kind === 'error') return;
    const id = window.setTimeout(onDismiss, banner.kind === 'warning' ? 25_000 : 12_000);
    return () => window.clearTimeout(id);
  }, [banner, onDismiss]);

  // The live region is always mounted so that newly inserted text is announced.
  return (
    <div role="status" aria-live={banner?.kind === 'warning' || banner?.kind === 'error' ? 'assertive' : 'polite'}>
      {banner && (
        <div className={`cbt-banner is-${banner.kind}`}>
          <span className="cbt-banner-text">{banner.text}</span>
          <button type="button" onClick={onDismiss} aria-label="Dismiss message">Dismiss</button>
        </div>
      )}
    </div>
  );
}
