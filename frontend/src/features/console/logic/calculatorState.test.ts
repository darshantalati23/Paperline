import { describe, expect, it } from 'vitest';
import { calcReducer, initialCalc, type CalcAction, type CalcState } from './calculatorState';

/** Press a sequence of actions; strings are shorthand for typing that text key by key. */
function run(...steps: Array<CalcAction | string>): CalcState {
  let s = initialCalc;
  for (const step of steps) {
    if (typeof step === 'string') for (const ch of step) s = calcReducer(s, { type: 'insert', text: ch });
    else s = calcReducer(s, step);
  }
  return s;
}
const EQ: CalcAction = { type: 'eval' };

describe('calculator keys: arithmetic', () => {
  it('evaluates with = and shows the result', () => {
    const s = run('12+30', EQ);
    expect(s.out).toEqual({ text: '42', error: false });
    expect(s.expr).toBe('42');
  });
  it('typing a digit after = starts a new calculation, an operator continues it', () => {
    expect(run('2+3', EQ, '4').expr).toBe('4');
    expect(run('2+3', EQ, '×2', EQ).out.text).toBe('10');
  });
  it('clear and backspace', () => {
    expect(run('123', { type: 'back' }).expr).toBe('12');
    const c = run('9×9', EQ, { type: 'clear' });
    expect(c.expr).toBe('');
    expect(c.out.text).toBe('0');
  });
  it('percent, square, power, parentheses', () => {
    expect(run('50%', EQ).out.text).toBe('0.5');
    expect(run('7^2', EQ).out.text).toBe('49');
    expect(run('2^10', EQ).out.text).toBe('1024');
    expect(run('(1+2)×(3+4)', EQ).out.text).toBe('21');
  });
  it('square root key inserts sqrt(', () => {
    const s = run({ type: 'insert', text: 'sqrt(' }, '81)', EQ);
    expect(s.out.text).toBe('9');
  });
});

describe('calculator keys: memory', () => {
  it('M+ adds the evaluated expression and MR recalls it', () => {
    const s = run('5×4', { type: 'mplus' });
    expect(s.memory).toBe(20);
    expect(run('5×4', { type: 'mplus' }, { type: 'clear' }, { type: 'mr' }, EQ).out.text).toBe('20');
  });
  it('M- subtracts, M+ accumulates', () => {
    let s = run('10', { type: 'mplus' }, { type: 'clear' }, '3', { type: 'mplus' });
    expect(s.memory).toBe(13);
    s = calcReducer(calcReducer(s, { type: 'clear' }), { type: 'insert', text: '5' });
    s = calcReducer(s, { type: 'mminus' });
    expect(s.memory).toBe(8);
  });
  it('MC clears memory', () => {
    const s = run('7', { type: 'mplus' }, { type: 'mc' });
    expect(s.memory).toBe(0);
    expect(calcReducer(calcReducer(s, { type: 'clear' }), { type: 'mr' }).expr).toBe('0');
  });
  it('MR appends inside an expression and wraps negatives', () => {
    const neg = run('4', { type: 'mminus' });
    expect(neg.memory).toBe(-4);
    const s = run('4', { type: 'mminus' }, { type: 'clear' }, '2×', { type: 'mr' }, EQ);
    expect(s.out.text).toBe('-8');
    expect(run('2×', { type: 'mr' }).expr).toBe('2×0');
  });
  it('MR after = replaces the shown result', () => {
    const s = run('9', { type: 'mplus' }, { type: 'clear' }, '1+1', EQ, { type: 'mr' });
    expect(s.expr).toBe('9');
  });
  it('M+ on an invalid expression shows the error and leaves memory alone', () => {
    const s = run('1/0', { type: 'mplus' });
    expect(s.memory).toBe(0);
    expect(s.out).toEqual({ text: 'Divide by zero', error: true });
  });
  it('M+ with an empty expression does nothing', () => {
    expect(run({ type: 'mplus' }).memory).toBe(0);
  });
  it('memory survives clear and evaluation', () => {
    const s = run('6', { type: 'mplus' }, { type: 'clear' }, '1+1', EQ);
    expect(s.memory).toBe(6);
  });
});

describe('calculator keys: scientific', () => {
  const sci = (expr: string, mode: 'deg' | 'rad' = 'deg') => run({ type: 'angle', mode }, { type: 'edit', text: expr }, EQ).out;
  it('trig in degrees and radians', () => {
    expect(sci('sin(30)')).toEqual({ text: '0.5', error: false });
    expect(sci('cos(60)').text).toBe('0.5');
    expect(sci('tan(45)').text).toBe('1');
    expect(sci('sin(π/6)', 'rad').text).toBe('0.5');
    expect(sci('cos(π)', 'rad').text).toBe('-1');
    expect(sci('tan(π/4)', 'rad').text).toBe('1');
  });
  it('inverse trig returns the angle in the current unit', () => {
    expect(sci('asin(1)').text).toBe('90');
    expect(sci('acos(0)').text).toBe('90');
    expect(sci('atan(1)').text).toBe('45');
    expect(sci('asin(1)', 'rad').text).toBe('1.57079632679');
  });
  it('logs, exp, powers and roots', () => {
    expect(sci('log(100)').text).toBe('2');
    expect(sci('ln(e^3)').text).toBe('3');
    expect(sci('exp(0)').text).toBe('1');
    expect(sci('2^0.5').text).toBe('1.41421356237');
    expect(sci('sqrt(2)^2').text).toBe('2');
    expect(sci('cbrt(27)').text).toBe('3');
    expect(sci('10^-2').text).toBe('0.01');
  });
  it('constants and factorial', () => {
    expect(sci('π', 'rad').text).toBe('3.14159265359');
    expect(sci('e').text).toBe('2.71828182846');
    expect(sci('2π').text).toBe('6.28318530718');
    expect(sci('5!').text).toBe('120');
    expect(sci('0!').text).toBe('1');
  });
  it('switching the angle mode changes the result', () => {
    expect(sci('sin(90)').text).toBe('1');
    expect(sci('sin(90)', 'rad').text).toBe('0.893996663601');
  });
});

describe('calculator keys: errors', () => {
  const err = (e: string) => run({ type: 'edit', text: e }, EQ).out;
  it('divide by zero', () => {
    expect(err('1/0')).toEqual({ text: 'Divide by zero', error: true });
    expect(err('5/(3-3)').text).toBe('Divide by zero');
    expect(err('0/0').text).toBe('Divide by zero');
  });
  it('domain errors', () => {
    expect(err('sqrt(-4)').text).toBe('Domain');
    expect(err('log(0)').text).toBe('Domain');
    expect(err('ln(-1)').text).toBe('Domain');
    expect(err('asin(2)').text).toBe('Domain');
    expect(err('acos(-3)').text).toBe('Domain');
    expect(err('tan(90)').text).toBe('Undefined');
    expect(err('(-8)^(1/3)').text).toBe('Math error');
  });
  it('syntax errors', () => {
    expect(err('2+').text).toBe('Incomplete expression');
    expect(err('(2+3').text).toBe('Missing )');
    expect(err('2)').text).toBe('Unexpected symbol');
    expect(err('2 $ 3').text).toBe('Unexpected "$"');
    expect(err('1.2.3').text).toBe('Bad number');
    expect(err('2 3').text).toBe('Missing operator');
    expect(err('3.5!').text).toBe('Invalid factorial');
    expect(err('foo(2)').text).toBe('Unknown "foo"');
    expect(err('9^999').text).toBe('Math error');
  });
  it('an error keeps the expression editable and does not enter "result" mode', () => {
    const s = run({ type: 'edit', text: '1/0' }, EQ);
    expect(s.expr).toBe('1/0');
    expect(s.justEvaluated).toBe(false);
    expect(run({ type: 'edit', text: '1/0' }, EQ, { type: 'clear' }).out).toEqual({ text: '0', error: false });
  });
});
