import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useAsync } from "./useAsync";

function deferred() {
  let resolve!: (value: string) => void;
  let reject!: (reason: unknown) => void;
  const promise = new Promise<string>((done, fail) => {
    resolve = done;
    reject = fail;
  });
  return { promise, resolve, reject };
}

describe("useAsync", () => {
  it("starts loading and becomes ready with the data", async () => {
    let resolve!: (value: string) => void;
    const loader = vi.fn(
      () =>
        new Promise<string>((pending) => {
          resolve = pending;
        }),
    );
    const { result } = renderHook(() => useAsync(loader));

    expect(result.current.loading).toBe(true);
    expect(result.current.ready).toBe(false);
    expect(result.current.data).toBeNull();
    expect(result.current.error).toBeNull();

    await act(async () => {
      resolve("archive");
    });

    expect(result.current).toMatchObject({
      loading: false,
      ready: true,
      data: "archive",
      error: null,
    });
  });

  it("becomes error when the loader rejects", async () => {
    const error = new Error("network down");
    const { result } = renderHook(() => useAsync(() => Promise.reject(error)));

    await act(async () => {
      await Promise.resolve();
    });

    expect(result.current).toMatchObject({
      loading: false,
      ready: false,
      data: null,
      error,
    });
  });

  it("reloads with the same loader", async () => {
    let answer = "first";
    const loader = vi.fn(() => Promise.resolve(answer));
    const { result } = renderHook(() => useAsync(loader));
    await act(async () => {
      await Promise.resolve();
    });
    answer = "second";

    await act(async () => {
      result.current.reload();
    });

    expect(loader).toHaveBeenCalledTimes(2);
    expect(result.current.ready).toBe(true);
    expect(result.current.data).toBe("second");
  });

  it("keeps the new result when an old run resolves late", async () => {
    const first = deferred();
    const second = deferred();
    const loader = vi
      .fn()
      .mockImplementationOnce(() => first.promise)
      .mockImplementationOnce(() => second.promise);
    const { result, rerender } = renderHook(
      ({ query }: { query: string }) => useAsync(loader, query),
      { initialProps: { query: "old" } },
    );

    rerender({ query: "new" });
    await act(async () => {
      await Promise.resolve();
    });
    await act(async () => {
      second.resolve("new");
      await second.promise;
    });
    expect(result.current).toMatchObject({ loading: false, ready: true, data: "new" });

    await act(async () => {
      first.resolve("old");
      await first.promise;
    });

    expect(result.current).toMatchObject({
      loading: false,
      ready: true,
      data: "new",
      error: null,
    });
  });

  it("ignores an old run's error after a new run succeeds", async () => {
    const first = deferred();
    const second = deferred();
    const loader = vi
      .fn()
      .mockImplementationOnce(() => first.promise)
      .mockImplementationOnce(() => second.promise);
    const { result, rerender } = renderHook(
      ({ query }: { query: string }) => useAsync(loader, query),
      { initialProps: { query: "old" } },
    );

    rerender({ query: "new" });
    await act(async () => {
      await Promise.resolve();
    });
    await act(async () => {
      second.resolve("new");
      await second.promise;
    });
    // No catch outside the hook: if the hook did not attach its own handler to
    // the superseded run, this rejection would be unhandled and the run fails.
    await act(async () => {
      first.reject(new Error("late failure"));
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(result.current).toMatchObject({
      loading: false,
      ready: true,
      data: "new",
      error: null,
    });
  });

  it("sets nothing after unmount", async () => {
    const errorSpy = vi.spyOn(console, "error").mockImplementation(() => {});
    let resolve!: (value: string) => void;
    const loader = () =>
      new Promise<string>((pending) => {
        resolve = pending;
      });
    const { unmount } = renderHook(() => useAsync(loader));
    unmount();

    await act(async () => {
      resolve("late");
    });

    expect(errorSpy).not.toHaveBeenCalled();
  });
});

describe("useAsync with keepPrevious", () => {
  function rendering() {
    const answers: ReturnType<typeof deferred>[] = [];
    const loader = vi.fn(() => {
      const answer = deferred();
      answers.push(answer);
      return answer.promise;
    });
    const rendered = renderHook(() => useAsync(loader, 0, { keepPrevious: true }));
    return { ...rendered, loader, answers };
  }

  it("keeps what is there, and ready, while the next answer is fetched", async () => {
    const { result, answers, rerender } = rendering();
    await act(async () => {});
    answers[0].resolve("first");
    await act(async () => {});

    rerender();
    result.current.reload();
    await act(async () => {});

    // Loading, but nothing was taken off the screen.
    expect(result.current).toMatchObject({ loading: true, ready: true, data: "first" });
    answers[1].resolve("second");
    await act(async () => {});

    expect(result.current).toMatchObject({ loading: false, ready: true, data: "second" });
  });

  it("keeps what is there when the next answer fails, and says so in error", async () => {
    const { result, answers } = rendering();
    await act(async () => {});
    answers[0].resolve("first");
    await act(async () => {});
    result.current.reload();
    await act(async () => {});

    await act(async () => {
      answers[1].reject(new Error("offline"));
    });

    expect(result.current).toMatchObject({ loading: false, ready: true, data: "first" });
    expect(result.current.error).toEqual(new Error("offline"));
  });

  it("is still empty and not ready when the first read fails", async () => {
    const { result, answers } = rendering();
    await act(async () => {});
    await act(async () => {
      answers[0].reject(new Error("offline"));
    });

    expect(result.current).toMatchObject({ loading: false, ready: false, data: null });
    expect(result.current.error).toEqual(new Error("offline"));
  });
});
