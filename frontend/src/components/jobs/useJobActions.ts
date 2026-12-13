import { useCallback, useState } from "react";
import { cancelJob } from "../../api/endpoints";
import { markPausing, unmarkPausing } from "../../jobs/store";
import type { JobEntry } from "../../jobs/store";

type UseJobActionsProps = {
  entry: JobEntry;
};

/** The job block's one request: the pause. Every other action is on the row. */
export function useJobActions({ entry }: UseJobActionsProps) {
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<unknown>(null);

  const pause = useCallback(() => {
    setBusy(true);
    setActionError(null);
    void (async () => {
      // Said at once (see `markPausing`): the job stops at its next tick.
      markPausing(entry.repoId);
      try {
        await cancelJob(entry.repoId);
      } catch (error) {
        unmarkPausing(entry.repoId);
        setActionError(error);
      } finally {
        setBusy(false);
      }
    })();
  }, [entry.repoId]);

  return { busy, actionError, pause };
}
