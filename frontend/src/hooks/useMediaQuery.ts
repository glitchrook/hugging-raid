import { useCallback, useMemo, useSyncExternalStore } from "react";

const noMatch = () => false;

/** One CSS media query as React state, with a safe no-match fallback. */
export function useMediaQuery(query: string): boolean {
  const media = useMemo(() => {
    if (typeof window === "undefined" || window.matchMedia === undefined) {
      return null;
    }
    return window.matchMedia(query);
  }, [query]);
  const subscribe = useCallback(
    (listener: () => void) => {
      if (media === null) {
        return () => undefined;
      }
      media.addEventListener("change", listener);
      return () => media.removeEventListener("change", listener);
    },
    [media],
  );
  const getSnapshot = useCallback(() => media?.matches ?? false, [media]);

  return useSyncExternalStore(subscribe, getSnapshot, noMatch);
}
