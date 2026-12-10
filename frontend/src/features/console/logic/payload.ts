/** Helpers for response payloads: normalisation, equality, local numeric validation. */
import type { ResponsePayload } from '@/lib/types';

const DECIMAL_RE = /^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/;
const INTEGER_RE = /^[+-]?\d+$/;

/** Returns an error message, or null when the text is an acceptable numeric entry (blank is acceptable = no answer). */
export function validateNumeric(text: string, integerOnly: boolean): string | null {
  const t = text.trim();
  if (t === '') return null;
  if (integerOnly) return INTEGER_RE.test(t) ? null : 'Enter a whole number (digits only, optional minus sign).';
  return DECIMAL_RE.test(t) ? null : 'Enter a number such as 12, -3.5 or 2.5e-3.';
}

/** Mirrors the server: blank values and empty selections mean "no answer" (null). */
export function normalizePayload(p: ResponsePayload | undefined): ResponsePayload {
  if (p == null) return null;
  const o = p as Record<string, unknown>;
  if ('selected' in o) {
    const s = o.selected;
    if (Array.isArray(s)) return s.length ? { selected: [...s] as string[] } : null;
    return s ? { selected: s as string } : null;
  }
  if ('value' in o) {
    if (typeof o.value === 'boolean') return { value: o.value };
    const v = typeof o.value === 'string' ? o.value.trim() : '';
    return v ? { value: v } : null;
  }
  if ('pairs' in o) {
    const entries = Object.entries(o.pairs as Record<string, string>).filter(([, v]) => v);
    return entries.length ? { pairs: Object.fromEntries(entries) } : null;
  }
  if ('order' in o) {
    const order = o.order as string[];
    return order.length ? { order: [...order] } : null;
  }
  if ('values' in o) {
    const entries = Object.entries(o.values as Record<string, string>)
      .map(([k, v]) => [k, (v ?? '').trim()] as const)
      .filter(([, v]) => v);
    // Keep the full key set (blank fields as "") as the payload shape in the contract shows.
    if (!entries.length) return null;
    const all = Object.fromEntries(Object.entries(o.values as Record<string, string>).map(([k, v]) => [k, (v ?? '').trim()]));
    return { values: all };
  }
  return null;
}

/** Order-insensitive deep equality for the JSON payload shapes above. */
export function payloadEquals(a: ResponsePayload, b: ResponsePayload): boolean {
  return stable(normalizePayload(a)) === stable(normalizePayload(b));
}

function stable(v: unknown): string {
  if (v === null || v === undefined) return 'null';
  if (Array.isArray(v)) return `[${v.map(stable).join(',')}]`;
  if (typeof v === 'object') {
    const o = v as Record<string, unknown>;
    return `{${Object.keys(o).sort().map((k) => `${JSON.stringify(k)}:${stable(o[k])}`).join(',')}}`;
  }
  return JSON.stringify(v);
}

export function newOpId(): string {
  return crypto.randomUUID();
}
