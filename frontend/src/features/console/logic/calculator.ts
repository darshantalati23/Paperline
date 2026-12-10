/**
 * Calculator expression evaluator: tokenizer + recursive-descent parser.
 * Deliberately NOT `eval` / `new Function`: the input is arbitrary text typed
 * by a candidate and must never reach the JavaScript engine.
 *
 * Grammar (lowest to highest precedence):
 *   expr    := term (('+' | '-') term)*
 *   term    := unary (('*' | '/' | implicit) unary)*      implicit: 2π, 2(3), 3sin(30)
 *   unary   := ('+' | '-') unary | power
 *   power   := postfix ('^' unary)?                       right-associative, so -2^2 = -4
 *   postfix := primary ('!' | '%')*
 *   primary := number | const | func '(' expr ')' | '(' expr ')' | 'sqrt' primary
 */

export type AngleMode = 'deg' | 'rad';

export class CalcError extends Error {}

type Token =
  | { t: 'num'; v: number }
  | { t: 'op'; v: '+' | '-' | '*' | '/' | '^' | '!' | '%' }
  | { t: 'lp' }
  | { t: 'rp' }
  | { t: 'id'; v: string };

const FUNCTIONS = new Set([
  'sin', 'cos', 'tan', 'asin', 'acos', 'atan', 'sqrt', 'cbrt', 'log', 'ln', 'exp', 'abs',
]);
const CONSTANTS: Record<string, number> = { pi: Math.PI, e: Math.E };

export function tokenize(src: string): Token[] {
  const out: Token[] = [];
  let i = 0;
  const s = src
    .replace(/×|·/g, '*')
    .replace(/÷/g, '/')
    .replace(/−|–/g, '-')
    .replace(/π/g, ' pi ')
    .replace(/√/g, ' sqrt ');
  while (i < s.length) {
    const c = s[i];
    if (c === ' ') { i++; continue; }
    if (/[0-9.]/.test(c)) {
      const m = /^(\d+\.?\d*|\.\d+)(e[+-]?\d+)?/i.exec(s.slice(i));
      if (!m) throw new CalcError('Bad number');
      // "2e" followed by a letter would be Euler's number, not an exponent: the regex only
      // takes the exponent when digits follow, so "2e" stays "2" then identifier "e".
      out.push({ t: 'num', v: parseFloat(m[0]) });
      i += m[0].length;
      // "1.2.3" is a typo, not 1.2 times .3.
      if (s[i] === '.') throw new CalcError('Bad number');
      continue;
    }
    if ('+-*/^!%'.includes(c)) { out.push({ t: 'op', v: c as '+' }); i++; continue; }
    if (c === '(') { out.push({ t: 'lp' }); i++; continue; }
    if (c === ')') { out.push({ t: 'rp' }); i++; continue; }
    if (/[a-z]/i.test(c)) {
      const m = /^[a-z]+/i.exec(s.slice(i))!;
      out.push({ t: 'id', v: m[0].toLowerCase() });
      i += m[0].length;
      continue;
    }
    throw new CalcError(`Unexpected "${c}"`);
  }
  return out;
}

function factorial(n: number): number {
  if (!Number.isInteger(n) || n < 0 || n > 170) throw new CalcError('Invalid factorial');
  let r = 1;
  for (let k = 2; k <= n; k++) r *= k;
  return r;
}

export function evaluate(src: string, angle: AngleMode = 'deg'): number {
  const tokens = tokenize(src);
  if (tokens.length === 0) throw new CalcError('Empty');
  let pos = 0;
  const peek = () => tokens[pos];
  const toRad = (x: number) => (angle === 'deg' ? (x * Math.PI) / 180 : x);
  const fromRad = (x: number) => (angle === 'deg' ? (x * 180) / Math.PI : x);

  function callFn(name: string, x: number): number {
    switch (name) {
      case 'sin': return cleanTrig(Math.sin(toRad(x)));
      case 'cos': return cleanTrig(Math.cos(toRad(x)));
      case 'tan': {
        // tan(90°) is a pole; report it rather than return 1.6e16.
        if (angle === 'deg' && Math.abs(((x % 180) + 180) % 180 - 90) < 1e-9) throw new CalcError('Undefined');
        return cleanTrig(Math.tan(toRad(x)));
      }
      case 'asin': if (Math.abs(x) > 1) throw new CalcError('Domain'); return fromRad(Math.asin(x));
      case 'acos': if (Math.abs(x) > 1) throw new CalcError('Domain'); return fromRad(Math.acos(x));
      case 'atan': return fromRad(Math.atan(x));
      case 'sqrt': if (x < 0) throw new CalcError('Domain'); return Math.sqrt(x);
      case 'cbrt': return Math.cbrt(x);
      case 'log': if (x <= 0) throw new CalcError('Domain'); return Math.log10(x);
      case 'ln': if (x <= 0) throw new CalcError('Domain'); return Math.log(x);
      case 'exp': return Math.exp(x);
      case 'abs': return Math.abs(x);
      default: throw new CalcError(`Unknown function ${name}`);
    }
  }

  function parseExpr(): number {
    let v = parseTerm();
    for (;;) {
      const t = peek();
      if (t?.t === 'op' && (t.v === '+' || t.v === '-')) {
        pos++;
        const r = parseTerm();
        v = t.v === '+' ? v + r : v - r;
      } else return v;
    }
  }

  function startsOperand(t: Token | undefined): boolean {
    return !!t && (t.t === 'num' || t.t === 'lp' || t.t === 'id');
  }

  function parseTerm(): number {
    let v = parseUnary();
    for (;;) {
      const t = peek();
      if (t?.t === 'op' && (t.v === '*' || t.v === '/')) {
        pos++;
        const r = parseUnary();
        if (t.v === '/') {
          if (r === 0) throw new CalcError('Divide by zero');
          v /= r;
        } else v *= r;
      } else if (startsOperand(t)) {
        // implicit multiplication: 2π, 2(3), 3sin(30) - but not two bare numbers ("2 3")
        if (tokens[pos - 1]?.t === 'num' && t!.t === 'num') throw new CalcError('Missing operator');
        v *= parseUnary();
      } else return v;
    }
  }

  function parseUnary(): number {
    const t = peek();
    if (t?.t === 'op' && (t.v === '+' || t.v === '-')) {
      pos++;
      const v = parseUnary();
      return t.v === '-' ? -v : v;
    }
    return parsePower();
  }

  function parsePower(): number {
    const base = parsePostfix();
    const t = peek();
    if (t?.t === 'op' && t.v === '^') {
      pos++;
      const exp = parseUnary();
      const r = Math.pow(base, exp);
      if (!Number.isFinite(r)) throw new CalcError('Math error');
      return r;
    }
    return base;
  }

  function parsePostfix(): number {
    let v = parsePrimary();
    for (;;) {
      const t = peek();
      if (t?.t === 'op' && t.v === '!') { pos++; v = factorial(v); }
      else if (t?.t === 'op' && t.v === '%') { pos++; v /= 100; }
      else return v;
    }
  }

  function parsePrimary(): number {
    const t = tokens[pos++];
    if (!t) throw new CalcError('Incomplete expression');
    if (t.t === 'num') return t.v;
    if (t.t === 'lp') {
      const v = parseExpr();
      if (tokens[pos]?.t !== 'rp') throw new CalcError('Missing )');
      pos++;
      return v;
    }
    if (t.t === 'id') {
      if (t.v in CONSTANTS) return CONSTANTS[t.v];
      if (FUNCTIONS.has(t.v)) {
        // function argument: parenthesised, or a bare primary ("sqrt 9", "sin30")
        if (tokens[pos]?.t === 'lp') {
          pos++;
          const arg = parseExpr();
          if (tokens[pos]?.t !== 'rp') throw new CalcError('Missing )');
          pos++;
          return callFn(t.v, arg);
        }
        return callFn(t.v, parsePower());
      }
      throw new CalcError(`Unknown "${t.v}"`);
    }
    throw new CalcError('Unexpected symbol');
  }

  const result = parseExpr();
  if (pos < tokens.length) throw new CalcError('Unexpected symbol');
  if (!Number.isFinite(result)) throw new CalcError('Math error');
  return result;
}

/** sin(180°) should show 0, not 1.2e-16. */
function cleanTrig(x: number): number {
  return Math.abs(x) < 1e-12 ? 0 : x;
}

/** Display with at most 12 significant digits and no float noise (0.1+0.2 -> 0.3). */
export function formatResult(n: number): string {
  if (Object.is(n, -0)) return '0';
  const abs = Math.abs(n);
  if (abs !== 0 && (abs >= 1e15 || abs < 1e-9)) return n.toExponential(8).replace(/\.?0+e/, 'e');
  return String(parseFloat(n.toPrecision(12)));
}

/** Evaluate and format; returns an error label rather than throwing. */
export function calculate(src: string, angle: AngleMode): { ok: true; text: string; value: number } | { ok: false; text: string } {
  try {
    const value = evaluate(src, angle);
    return { ok: true, text: formatResult(value), value };
  } catch (err) {
    return { ok: false, text: err instanceof CalcError ? err.message : 'Error' };
  }
}
