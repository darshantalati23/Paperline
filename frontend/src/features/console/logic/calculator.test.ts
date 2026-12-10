import { describe, expect, it } from 'vitest';
import { CalcError, calculate, evaluate, formatResult } from './calculator';

const ev = (s: string, a: 'deg' | 'rad' = 'deg') => evaluate(s, a);

describe('calculator evaluator', () => {
  it('respects precedence and associativity', () => {
    expect(ev('2+3*4')).toBe(14);
    expect(ev('(2+3)*4')).toBe(20);
    expect(ev('10-4-3')).toBe(3);
    expect(ev('2^3^2')).toBe(512); // right associative
    expect(ev('-2^2')).toBe(-4);
    expect(ev('2^-1')).toBe(0.5);
    expect(ev('8/4/2')).toBe(1);
  });
  it('supports unicode operators, percent and factorial', () => {
    expect(ev('6×7')).toBe(42);
    expect(ev('9÷3')).toBe(3);
    expect(ev('50%')).toBe(0.5);
    expect(ev('5!')).toBe(120);
  });
  it('supports implicit multiplication and constants', () => {
    expect(ev('2(3+4)')).toBe(14);
    expect(ev('2π')).toBeCloseTo(2 * Math.PI);
    expect(ev('e^1')).toBeCloseTo(Math.E);
    expect(ev('3sin(90)')).toBe(3);
  });
  it('trig honours degrees and radians', () => {
    expect(ev('sin(30)')).toBeCloseTo(0.5);
    expect(ev('cos(60)')).toBeCloseTo(0.5);
    expect(ev('sin(180)')).toBe(0);
    expect(ev('sin(π/2)', 'rad')).toBeCloseTo(1);
    expect(ev('atan(1)')).toBeCloseTo(45);
    expect(() => ev('tan(90)')).toThrow(CalcError);
  });
  it('log, ln, sqrt', () => {
    expect(ev('log(1000)')).toBeCloseTo(3);
    expect(ev('ln(e)')).toBeCloseTo(1);
    expect(ev('sqrt(16)')).toBe(4);
    expect(ev('√9')).toBe(3);
    expect(() => ev('sqrt(-1)')).toThrow(CalcError);
    expect(() => ev('log(0)')).toThrow(CalcError);
  });
  it('reports errors instead of executing arbitrary code', () => {
    expect(() => ev('')).toThrow(CalcError);
    expect(() => ev('1/0')).toThrow(CalcError);
    expect(() => ev('2+')).toThrow(CalcError);
    expect(() => ev('(2+3')).toThrow(CalcError);
    expect(() => ev('alert(1)')).toThrow(CalcError);
    expect(() => ev('process.exit()')).toThrow(CalcError);
    expect(() => ev('2 $ 3')).toThrow(CalcError);
    expect(calculate('1/0', 'deg')).toEqual({ ok: false, text: 'Divide by zero' });
  });
  it('formats float noise away', () => {
    expect(formatResult(0.1 + 0.2)).toBe('0.3');
    expect(formatResult(1e21)).toContain('e');
    expect(calculate('0.1+0.2', 'deg')).toMatchObject({ ok: true, text: '0.3' });
  });
});
