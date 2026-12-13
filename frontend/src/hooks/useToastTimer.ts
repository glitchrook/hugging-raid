import { useCallback, useEffect, useRef } from "react";

type Timer = ReturnType<typeof setTimeout>;

/** About how long a toast stays when nobody is reading or using it. */
export const toastDurationMs = 8000;

/**
 * Hide a toast after a pause, restarting the clock whenever it stops being
 * paused. The component only supplies the pause state; it owns no timers.
 */
export function useToastTimer(onExpire: () => void, paused: boolean): void {
  const timer = useRef<Timer | null>(null);

  const clear = useCallback(() => {
    if (timer.current !== null) {
      clearTimeout(timer.current);
      timer.current = null;
    }
  }, []);

  useEffect(() => {
    if (paused) {
      clear();
      return clear;
    }
    clear();
    timer.current = setTimeout(() => {
      timer.current = null;
      onExpire();
    }, toastDurationMs);
    return clear;
  }, [clear, onExpire, paused]);
}
