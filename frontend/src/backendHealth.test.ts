import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  getBackendHealthSnapshot,
  markBackendReachable,
  markBackendUnreachable,
  resetBackendHealthStore,
  subscribeToBackendHealth,
  useBackendHealth,
  useBackendUnreachable,
} from "./backendHealth";

beforeEach(() => {
  resetBackendHealthStore();
});

describe("the backend health store", () => {
  it("moves from reachable to unreachable and back", () => {
    const health = renderHook(() => useBackendHealth());
    const unreachable = renderHook(() => useBackendUnreachable());

    expect(health.result.current).toEqual({ unreachable: false, revision: 0 });
    expect(unreachable.result.current).toBe(false);

    act(() => {
      markBackendUnreachable();
    });
    expect(health.result.current.unreachable).toBe(true);
    expect(unreachable.result.current).toBe(true);

    act(() => {
      markBackendReachable();
    });
    expect(health.result.current.unreachable).toBe(false);
    expect(unreachable.result.current).toBe(false);
  });

  it("gives every repeated failure a new announcement revision", () => {
    act(() => {
      markBackendUnreachable();
      markBackendUnreachable();
    });

    expect(getBackendHealthSnapshot()).toEqual({ unreachable: true, revision: 2 });
  });

  it("does not publish a reachable state that is already current", () => {
    const listener = vi.fn();
    const unsubscribe = subscribeToBackendHealth(listener);

    act(() => {
      markBackendReachable();
    });
    expect(listener).not.toHaveBeenCalled();

    unsubscribe();
  });
});
