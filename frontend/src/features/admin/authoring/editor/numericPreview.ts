/**
 * Exact (BigInt) preview of what a significant-figure or decimal-place rule accepts, mirroring the
 * server (`apps/grading/numbers.py`): half away from zero, or truncation toward zero. Display only;
 * grading always happens on the server.
 */

interface Dec {
  negative: boolean;
  /** |value| = digits / 10^scale */
  digits: bigint;
  scale: number;
}

function parseDecimal(text: string): Dec | null {
  const m = /^([+-]?)(\d*)(?:\.(\d*))?$/.exec(text.trim());
  if (!m || (!m[2] && !m[3])) return null;
  const frac = m[3] ?? '';
  return { negative: m[1] === '-', digits: BigInt(`${m[2] || '0'}${frac}`), scale: frac.length };
}

const pow10 = (n: number) => 10n ** BigInt(n);

/** digits * 10^exp10, rounded to an integer multiple of 1 using `mode`; returns BigInt */
function divRound(numerator: bigint, shift: number, mode: 'half_up' | 'truncate'): bigint {
  if (shift <= 0) return numerator * pow10(-shift);
  const q = numerator / pow10(shift);
  const r = numerator % pow10(shift);
  return mode === 'half_up' && r * 2n >= pow10(shift) ? q + 1n : q;
}

/** Plain decimal text for m * 10^q with at least `minDecimals` digits after the point. */
function format(negative: boolean, m: bigint, q: number): string {
  let body: string;
  if (q >= 0) body = m.toString() + '0'.repeat(q);
  else {
    const s = m.toString().padStart(-q + 1, '0');
    body = `${s.slice(0, s.length + q)}.${s.slice(s.length + q)}`;
  }
  return negative && m !== 0n ? `-${body}` : body;
}

/** Significant figures of typed text, with the server's conventions (see docs/v2/grading.md). */
export function countSignificantFigures(text: string): number {
  const body = text.trim().replace(/^[+-]/, '');
  const [integer, fraction] = body.split('.') as [string, string | undefined];
  let digits = (integer + (fraction ?? '')).replace(/^0+/, '');
  if (!digits) return fraction !== undefined ? Math.max(1, fraction.length) : 1;
  if (fraction === undefined) digits = digits.replace(/0+$/, '') || '0';
  return digits.length;
}

export function roundToSignificant(value: string, figures: number): string | null {
  const d = parseDecimal(value);
  if (!d || !Number.isInteger(figures) || figures < 1) return null;
  if (d.digits === 0n) return '0';
  const e = d.digits.toString().length - 1 - d.scale; // floor(log10(|value|))
  const q = e - figures + 1;
  const m = divRound(d.digits, d.scale + q, 'half_up');
  return format(d.negative, m, q);
}

export function roundToPlaces(value: string, places: number, mode: 'half_up' | 'truncate'): string | null {
  const d = parseDecimal(value);
  if (!d || !Number.isInteger(places) || places < 0) return null;
  const m = divRound(d.digits, d.scale - places, mode);
  return format(d.negative, m, -places);
}
