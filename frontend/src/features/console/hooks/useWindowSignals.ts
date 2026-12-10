import { useEffect, useRef } from 'react';
import type { TelemetryKind } from '../types';

type LogFn = (kind: TelemetryKind, extra?: { question_key?: string; payload?: Record<string, unknown> }) => void;

/**
 * Window focus (`focus_lost` / `focus_gained`) and, only when the exam's integrity policy asks for
 * fullscreen to be recorded, `fullscreen_exit` / `fullscreen_enter`. The console never requests or
 * forces fullscreen; it only reports what the student does.
 */
export function useWindowSignals(opts: { enabled: boolean; logFullscreen: boolean; log: LogFn; getQuestionKey: () => string | null }) {
  const { enabled, logFullscreen } = opts;
  const latest = useRef(opts);
  useEffect(() => {
    latest.current = opts;
  });

  useEffect(() => {
    if (!enabled) return;
    let focused = typeof document.hasFocus === 'function' ? document.hasFocus() : true;
    let full = !!document.fullscreenElement;
    const extra = () => {
      const q = latest.current.getQuestionKey();
      return q ? { question_key: q } : {};
    };
    const onBlur = () => {
      if (!focused) return;
      focused = false;
      latest.current.log('focus_lost', extra());
    };
    const onFocus = () => {
      if (focused) return;
      focused = true;
      latest.current.log('focus_gained', extra());
    };
    const onFullscreen = () => {
      const now = !!document.fullscreenElement;
      if (now === full) return;
      full = now;
      latest.current.log(now ? 'fullscreen_enter' : 'fullscreen_exit', extra());
    };
    window.addEventListener('blur', onBlur);
    window.addEventListener('focus', onFocus);
    if (logFullscreen) document.addEventListener('fullscreenchange', onFullscreen);
    return () => {
      window.removeEventListener('blur', onBlur);
      window.removeEventListener('focus', onFocus);
      document.removeEventListener('fullscreenchange', onFullscreen);
    };
  }, [enabled, logFullscreen]);
}
