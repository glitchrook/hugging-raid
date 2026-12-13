import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError } from "../../api/client";
import { getUpdateCheckProgress, startUpdateCheck } from "../../api/endpoints";
import type { CheckProgress } from "../../api/endpoints";

const pollIntervalMs = 1_000;

export type UpdateCheckController = {
  progress: CheckProgress | null;
  running: boolean;
  error: unknown;
  start: (dirNames: string[] | null) => Promise<void>;
};

/**
 * Start and poll the one background upstream check.
 *
 * A 409 means another check is already running, so the hook reads that check's
 * progress instead of reporting a failure. The interval is cleared whenever
 * `running` becomes false, or when the component that owns the hook goes away.
 */
export function useUpdateCheck(onComplete?: () => void): UpdateCheckController {
  const [progress, setProgress] = useState<CheckProgress | null>(null);
  const [error, setError] = useState<unknown>(null);
  const runIdRef = useRef(0);
  const completedRunRef = useRef<number | null>(null);
  const onCompleteRef = useRef(onComplete);

  useEffect(() => {
    onCompleteRef.current = onComplete;
  }, [onComplete]);

  const start = useCallback(async (dirNames: string[] | null) => {
    const runId = ++runIdRef.current;
    setError(null);
    setProgress(null);
    try {
      const started = await startUpdateCheck(dirNames);
      if (runIdRef.current === runId) {
        setProgress(started);
      }
    } catch (startError) {
      if (!(startError instanceof ApiError) || startError.status !== 409) {
        if (runIdRef.current === runId) {
          setError(startError);
        }
        return;
      }
      try {
        const current = await getUpdateCheckProgress();
        if (runIdRef.current === runId) {
          setProgress(current);
        }
      } catch (pollError) {
        if (runIdRef.current === runId) {
          setError(pollError);
        }
      }
    }
  }, []);

  useEffect(() => {
    if (progress?.running !== true) {
      return;
    }
    const interval = window.setInterval(() => {
      void getUpdateCheckProgress().then(
        (next) => {
          setProgress(next);
        },
        (pollError: unknown) => {
          setError(pollError);
        },
      );
    }, pollIntervalMs);
    return () => window.clearInterval(interval);
  }, [progress?.running]);

  useEffect(() => {
    if (progress === null || progress.running) {
      return;
    }
    if (completedRunRef.current === runIdRef.current) {
      return;
    }
    completedRunRef.current = runIdRef.current;
    onCompleteRef.current?.();
  }, [progress]);

  return { progress, running: progress?.running === true, error, start };
}
