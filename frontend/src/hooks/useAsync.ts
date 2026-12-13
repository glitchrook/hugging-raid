import { useCallback, useEffect, useRef, useState } from "react";

export type AsyncResult<T> = {
  loading: boolean;
  ready: boolean;
  data: T | null;
  error: unknown;
  reload: () => void;
};

export type UseAsyncOptions = {
  /**
   * Keep the data that is already there while the next answer is fetched, and
   * keep it if that answer fails. For something read again on a timer, as the
   * Library is: without it every read emptied the screen for a moment, which
   * unmounted everything on it (owner, 2026-12-09: the page jumped back to
   * the top, and a form being typed in was lost). While such a read runs,
   * `loading` is true and `ready` stays true.
   */
  keepPrevious?: boolean;
};

/**
 * Run one loader and expose its state. Change the reload key to run it again;
 * the loader itself may be recreated without starting another request.
 */
export function useAsync<T>(
  loader: () => Promise<T>,
  reloadKey?: unknown,
  { keepPrevious = false }: UseAsyncOptions = {},
): AsyncResult<T> {
  const [state, setState] = useState<Omit<AsyncResult<T>, "reload">>(() => ({
    loading: true,
    ready: false,
    data: null,
    error: null,
  }));
  const alive = useRef(true);
  const runIdRef = useRef(0);
  const loaderRef = useRef(loader);

  const run = useCallback(() => {
    const runId = ++runIdRef.current;
    const currentLoader = loaderRef.current;
    let pending: Promise<T>;
    try {
      pending = currentLoader();
    } catch (error) {
      pending = Promise.reject(error);
    }
    void Promise.resolve().then(() => {
      const isCurrent = () => alive.current && runIdRef.current === runId;
      if (isCurrent()) {
        setState((previous) =>
          keepPrevious && previous.ready
            ? { ...previous, loading: true, error: null }
            : { loading: true, ready: false, data: null, error: null },
        );
      }
      // Attached even for a run that was superseded before this microtask ran:
      // a late rejection must be handled here, never left to the host.
      void pending.then(
        (data) => {
          if (isCurrent()) {
            setState({ loading: false, ready: true, data, error: null });
          }
        },
        (error: unknown) => {
          if (isCurrent()) {
            setState((previous) =>
              keepPrevious && previous.ready
                ? { ...previous, loading: false, error }
                : { loading: false, ready: false, data: null, error },
            );
          }
        },
      );
    });
  }, [keepPrevious]);

  useEffect(() => {
    loaderRef.current = loader;
  }, [loader]);

  useEffect(() => {
    alive.current = true;
    run();
    return () => {
      alive.current = false;
    };
  }, [reloadKey, run]);

  const reload = useCallback(() => {
    run();
  }, [run]);

  return { ...state, reload };
}
