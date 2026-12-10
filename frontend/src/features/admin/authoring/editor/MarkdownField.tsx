/**
 * Markdown textarea with image upload and a live preview (KaTeX included).
 * Images are uploaded as private assets; the returned `![](asset:uuid)`
 * snippet is inserted at the cursor. Pasting an image does the same.
 */
import { useId, useRef, useState } from 'react';
import { errorMessage } from '@/lib/api';
import { Markdown } from '@/components/Markdown';
import { uploadImage } from '../client';
import { Icon, ICONS } from './common';

export function MarkdownField({
  label,
  value,
  onChange,
  rows = 5,
  hint,
  compact = false,
  placeholder,
  invalid,
  showLabel = true,
}: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  rows?: number;
  hint?: string;
  compact?: boolean;
  placeholder?: string;
  invalid?: boolean;
  showLabel?: boolean;
}) {
  const id = useId();
  const area = useRef<HTMLTextAreaElement>(null);
  const file = useRef<HTMLInputElement>(null);
  const [preview, setPreview] = useState(!compact);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const insert = (snippet: string) => {
    const el = area.current;
    const start = el?.selectionStart ?? value.length;
    const end = el?.selectionEnd ?? value.length;
    const next = value.slice(0, start) + snippet + value.slice(end);
    onChange(next);
    requestAnimationFrame(() => {
      el?.focus();
      el?.setSelectionRange(start + snippet.length, start + snippet.length);
    });
  };

  const upload = async (f: File) => {
    setBusy(true);
    setError(null);
    try {
      const asset = await uploadImage(f);
      insert(`\n${asset.markdown}\n`);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="field">
      <label className={showLabel ? 'field-label' : 'sr-only'} htmlFor={id}>{label}</label>
      <div className="au-mdbox">
        <textarea
          ref={area}
          id={id}
          className="textarea mono"
          style={{ minHeight: compact ? 56 : 96 }}
          rows={rows}
          value={value}
          placeholder={placeholder}
          aria-invalid={invalid || undefined}
          onChange={(e) => onChange(e.target.value)}
          onPaste={(e) => {
            const img = Array.from(e.clipboardData.files).find((f) => f.type.startsWith('image/'));
            if (img) {
              e.preventDefault();
              void upload(img);
            }
          }}
        />
        <div className="au-mdbar">
          <input
            ref={file}
            type="file"
            accept="image/png,image/jpeg,image/gif,image/webp"
            className="sr-only"
            tabIndex={-1}
            aria-label={`Upload image for ${label}`}
            onChange={(e) => {
              const f = e.target.files?.[0];
              e.target.value = '';
              if (f) void upload(f);
            }}
          />
          <button type="button" className="btn btn-sm btn-quiet" disabled={busy} onClick={() => file.current?.click()}>
            <Icon d={ICONS.image} /> {busy ? 'Uploading…' : 'Insert image'}
          </button>
          <button type="button" className="btn btn-sm btn-quiet" aria-pressed={preview} onClick={() => setPreview((p) => !p)}>
            {preview ? 'Hide preview' : 'Preview'}
          </button>
          <span className="text-xs text-mute ml-auto">Markdown and LaTeX ($x^2$)</span>
        </div>
        {preview && (
          <div className="au-preview" aria-label={`${label} preview`}>
            {value.trim() ? <Markdown source={value} /> : <span className="text-xs text-mute">Nothing to preview yet.</span>}
          </div>
        )}
      </div>
      {hint && <span className="field-hint">{hint}</span>}
      {error && <span className="field-error" role="alert">{error}</span>}
    </div>
  );
}
