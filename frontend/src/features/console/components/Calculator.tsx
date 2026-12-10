import { useReducer, useRef } from 'react';
import { calcReducer, initialCalc } from '../logic/calculatorState';

/**
 * Docked calculator. Input is parsed by our own evaluator (logic/calculator),
 * never by eval. Basic and scientific share one component; the scientific
 * variant adds a function pad and a degree/radian switch.
 */
type Btn = { label: string; insert?: string; action?: 'clear' | 'back' | 'eval' | 'mc' | 'mr' | 'mplus' | 'mminus'; cls?: string; aria?: string };

const BASIC: Btn[] = [
  { label: 'MC', action: 'mc', aria: 'Memory clear', cls: 'is-op' }, { label: 'MR', action: 'mr', aria: 'Memory recall', cls: 'is-op' },
  { label: 'M+', action: 'mplus', aria: 'Memory add', cls: 'is-op' }, { label: 'M−', action: 'mminus', aria: 'Memory subtract', cls: 'is-op' },
  { label: 'C', action: 'clear', aria: 'Clear all', cls: 'is-clear' }, { label: '⌫', action: 'back', aria: 'Backspace', cls: 'is-clear' },
  { label: '(', insert: '(' }, { label: ')', insert: ')' },
  { label: '7', insert: '7' }, { label: '8', insert: '8' }, { label: '9', insert: '9' }, { label: '÷', insert: '÷', cls: 'is-op', aria: 'Divide' },
  { label: '4', insert: '4' }, { label: '5', insert: '5' }, { label: '6', insert: '6' }, { label: '×', insert: '×', cls: 'is-op', aria: 'Multiply' },
  { label: '1', insert: '1' }, { label: '2', insert: '2' }, { label: '3', insert: '3' }, { label: '−', insert: '−', cls: 'is-op', aria: 'Subtract' },
  { label: '0', insert: '0' }, { label: '.', insert: '.' }, { label: '%', insert: '%', cls: 'is-op', aria: 'Percent' }, { label: '+', insert: '+', cls: 'is-op', aria: 'Add' },
  { label: '√', insert: 'sqrt(', cls: 'is-op', aria: 'Square root' }, { label: 'x²', insert: '^2', cls: 'is-op', aria: 'Square' },
  { label: 'xʸ', insert: '^', cls: 'is-op', aria: 'Power' }, { label: '=', action: 'eval', cls: 'is-eq', aria: 'Equals' },
];

const SCI: Btn[] = [
  { label: 'sin', insert: 'sin(' }, { label: 'cos', insert: 'cos(' }, { label: 'tan', insert: 'tan(' },
  { label: 'asin', insert: 'asin(', aria: 'Inverse sine' }, { label: 'acos', insert: 'acos(', aria: 'Inverse cosine' }, { label: 'atan', insert: 'atan(', aria: 'Inverse tangent' },
  { label: 'log', insert: 'log(', aria: 'Log base 10' }, { label: 'ln', insert: 'ln(', aria: 'Natural log' }, { label: 'eˣ', insert: 'exp(', aria: 'e to the power' },
  { label: 'π', insert: 'π', aria: 'Pi' }, { label: 'e', insert: 'e', aria: 'Euler number' }, { label: 'n!', insert: '!', aria: 'Factorial' },
];

export function Calculator({ variant, onClose }: { variant: 'basic' | 'scientific'; onClose: () => void }) {
  const [state, dispatch] = useReducer(calcReducer, initialCalc);
  const { expr, out, angle, memory } = state;
  const inputRef = useRef<HTMLInputElement>(null);

  function press(b: Btn) {
    switch (b.action) {
      case 'clear': dispatch({ type: 'clear' }); return;
      case 'back': dispatch({ type: 'back' }); return;
      case 'eval': dispatch({ type: 'eval' }); return;
      case 'mc': case 'mr': case 'mplus': case 'mminus': dispatch({ type: b.action }); return;
      default: break;
    }
    dispatch({ type: 'insert', text: b.insert ?? '' });
    inputRef.current?.focus();
  }

  const buttons = variant === 'scientific' ? [...SCI, ...BASIC] : BASIC;
  const cols = 4;

  return (
    <div className={`cbt-calc ${variant === 'scientific' ? 'is-sci' : ''}`} role="dialog" aria-label={`${variant === 'scientific' ? 'Scientific calculator' : 'Calculator'}`}>
      <div className="cbt-calc-head">
        <span>{variant === 'scientific' ? 'Scientific calculator' : 'Calculator'}{memory !== 0 && <span title="Value in memory"> · M</span>}</span>
        <button type="button" className="cbt-mini" onClick={onClose} aria-label="Close calculator">Close</button>
      </div>
      {variant === 'scientific' && (
        <div className="cbt-calc-mode" role="group" aria-label="Angle unit">
          <span>Angle:</span>
          {(['deg', 'rad'] as const).map((m) => (
            <button key={m} type="button" className="cbt-mini" aria-pressed={angle === m} style={angle === m ? { background: 'var(--color-cbt-blue)', color: '#fff' } : undefined} onClick={() => dispatch({ type: 'angle', mode: m })}>
              {m === 'deg' ? 'Degrees' : 'Radians'}
            </button>
          ))}
        </div>
      )}
      <div className="cbt-calc-screen">
        <input
          ref={inputRef}
          className="cbt-calc-expr"
          aria-label="Calculator expression"
          value={expr}
          inputMode="text"
          autoComplete="off"
          spellCheck={false}
          onChange={(e) => dispatch({ type: 'edit', text: e.target.value })}
          onKeyDown={(e) => {
            if (e.key === 'Enter') { e.preventDefault(); dispatch({ type: 'eval' }); }
            if (e.key === 'Escape') onClose();
          }}
        />
        <div className={`cbt-calc-out ${out.error ? 'is-error' : ''}`} aria-live="polite" role="status">{out.text}</div>
      </div>
      <div className="cbt-calc-grid" style={{ ['--cols' as string]: cols }}>
        {buttons.map((b, i) => (
          <button key={`${b.label}-${i}`} type="button" className={b.cls} aria-label={b.aria ?? b.label} onClick={() => press(b)}>
            {b.label}
          </button>
        ))}
      </div>
    </div>
  );
}
