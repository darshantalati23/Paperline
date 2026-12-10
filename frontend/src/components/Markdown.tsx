import { memo, useState } from 'react';
import { createPortal } from 'react-dom';
import ReactMarkdown, { defaultUrlTransform } from 'react-markdown';
import rehypeKatex from 'rehype-katex';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import { Dialog } from './Dialog';

/**
 * Sanitised Markdown + LaTeX renderer used for every piece of authored
 * content (questions, options, passages, solutions, instructions).
 *
 * Safety: react-markdown never renders raw HTML (no rehype-raw), so authored
 * `<script>` or event-handler attributes are shown as text, and URLs pass
 * through `defaultUrlTransform`, which drops `javascript:` and similar
 * schemes. Images use the private `asset:<uuid>` scheme, rewritten to the
 * permission-checked `/api/assets/<uuid>` endpoint.
 */

const ASSET_RE = /^asset:([0-9a-fA-F-]{36})$/;

export function assetUrl(src: string): string {
  const match = ASSET_RE.exec(src);
  return match ? `/api/assets/${match[1]}` : src;
}

function transformUrl(url: string): string {
  const match = ASSET_RE.exec(url);
  if (match) return `/api/assets/${match[1]}`;
  return defaultUrlTransform(url);
}

/** Image that opens a zoomable view when activated (click or keyboard). */
export function ZoomableImage({ src, alt }: { src: string; alt: string }) {
  const [open, setOpen] = useState(false);
  const [zoom, setZoom] = useState(1);
  return (
    <>
      <button
        type="button"
        className="pl-zoom-trigger"
        onClick={() => {
          setZoom(1);
          setOpen(true);
        }}
        aria-label={alt ? `Enlarge image: ${alt}` : 'Enlarge image'}
      >
        <img src={src} alt={alt} loading="lazy" />
      </button>
      {/* Portalled to <body>: the trigger sits inside a Markdown <p>, where a
          <dialog> element would be invalid DOM nesting. */}
      {createPortal(
        <Dialog open={open} onClose={() => setOpen(false)} title={alt || 'Image'} width={1100}>
          <div className="flex items-center gap-2 pb-2">
            <button type="button" className="btn btn-sm" onClick={() => setZoom((z) => Math.max(0.5, z - 0.25))}>
              Zoom out
            </button>
            <span className="tabular text-sm text-soft" aria-live="polite">
              {Math.round(zoom * 100)}%
            </span>
            <button type="button" className="btn btn-sm" onClick={() => setZoom((z) => Math.min(4, z + 0.25))}>
              Zoom in
            </button>
            <button type="button" className="btn btn-sm btn-quiet" onClick={() => setZoom(1)}>
              Fit
            </button>
          </div>
          <div className="pl-zoom-stage">
            <img
              src={src}
              alt={alt}
              style={zoom === 1 ? { maxWidth: '100%' } : { width: `${zoom * 100}%`, maxWidth: 'none' }}
            />
          </div>
        </Dialog>,
        document.body,
      )}
    </>
  );
}

export const Markdown = memo(function Markdown({
  source,
  className = '',
  inline = false,
}: {
  source: string | null | undefined;
  className?: string;
  /** Render a single paragraph inline (option labels, table cells). */
  inline?: boolean;
}) {
  if (!source) return null;
  return (
    <div className={`md ${inline ? 'md-inline' : ''} ${className}`}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkMath]}
        rehypePlugins={[[rehypeKatex, { throwOnError: false, strict: 'ignore' }]]}
        urlTransform={transformUrl}
        components={{
          img: ({ src, alt }) => <ZoomableImage src={typeof src === 'string' ? src : ''} alt={alt ?? ''} />,
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noopener noreferrer">
              {children}
            </a>
          ),
        }}
      >
        {source}
      </ReactMarkdown>
    </div>
  );
});
