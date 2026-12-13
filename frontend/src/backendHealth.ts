import { useSyncExternalStore } from "react";

type Listener = () => void;

export type BackendHealthSnapshot = {
  unreachable: boolean;
  /** One number per announcement, so a repeated failure can replace its toast. */
  revision: number;
};

let listeners = new Set<Listener>();
let snapshot: BackendHealthSnapshot = { unreachable: false, revision: 0 };

function publish(next: BackendHealthSnapshot): void {
  snapshot = next;
  for (const listener of listeners) {
    listener();
  }
}

/** The transport could not reach the backend, or a proxy in front of it is dead. */
export function markBackendUnreachable(): void {
  publish({ unreachable: true, revision: snapshot.revision + 1 });
}

/** Any successful API answer proves the backend is serving again. */
export function markBackendReachable(): void {
  if (!snapshot.unreachable) {
    return;
  }
  publish({ unreachable: false, revision: snapshot.revision + 1 });
}

/** The external-store half React reads through useSyncExternalStore. */
export function subscribeToBackendHealth(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function getBackendHealthSnapshot(): BackendHealthSnapshot {
  return snapshot;
}

export function useBackendHealth(): BackendHealthSnapshot {
  return useSyncExternalStore(
    subscribeToBackendHealth,
    getBackendHealthSnapshot,
    getBackendHealthSnapshot,
  );
}

export function useBackendUnreachable(): boolean {
  return useBackendHealth().unreachable;
}

/** Reset module state between tests. */
export function resetBackendHealthStore(): void {
  listeners = new Set();
  snapshot = { unreachable: false, revision: 0 };
}
