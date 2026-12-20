import { useEffect, useRef } from "react";
import { isWaitingKind, useJobs } from "../jobs/store";

/**
 * Calls `onFinished` once for each job the store sees reach a terminal state
 * (complete, failed or paused), so the archive scan behind the Library can
 * run again: a row drawn while its job ran still says "unknown" for everything
 * the manifest holds, and the manifest is written only when the job ends.
 */
export function useFinishedJobs(onFinished: () => void): void {
  const { jobs } = useJobs();
  const seen = useRef<Set<string>>(new Set());

  useEffect(() => {
    for (const entry of jobs) {
      const finished =
        entry.kind === "complete" ||
        entry.kind === "failed" ||
        entry.kind === "paused" ||
        isWaitingKind(entry.kind);
      if (finished && !seen.current.has(entry.repoId)) {
        seen.current.add(entry.repoId);
        onFinished();
      }
    }
  }, [jobs, onFinished]);
}
