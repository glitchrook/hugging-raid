import { beforeEach, describe, expect, it } from "vitest";
import { getBackendHealthSnapshot, resetBackendHealthStore } from "../backendHealth";
import { jsonResponse, mockFetch } from "../testSupport";
import { ApiError, client, unwrap } from "./client";

beforeEach(() => {
  resetBackendHealthStore();
});

async function failingCall(status: number): Promise<ApiError> {
  mockFetch(() =>
    Promise.resolve(
      jsonResponse(
        { error: { code: "service_unavailable", message: "server-sentence", retryable: true } },
        status,
      ),
    ),
  );
  try {
    await unwrap(client.GET("/api/health"));
  } catch (error) {
    return error as ApiError;
  }
  throw new Error("the call should have failed");
}

describe("unwrap and backend reachability", () => {
  it("marks a thrown fetch unreachable and throws an ApiError", async () => {
    mockFetch(() => Promise.reject(new TypeError("network down")));
    let error: unknown;

    try {
      await unwrap(client.GET("/api/health"));
    } catch (thrown) {
      error = thrown;
    }

    expect(error).toBeInstanceOf(ApiError);
    expect(error).not.toBeInstanceOf(TypeError);
    expect((error as ApiError).status).toBe(0);
    expect((error as ApiError).body).toEqual({
      code: "network",
      message: "network down",
      retryable: true,
    });
    expect(getBackendHealthSnapshot().unreachable).toBe(true);
  });

  it.each([502, 503, 504])(
    "does not mark %i in the backend's own envelope as an unreachable backend",
    async (status) => {
      const error = await failingCall(status);

      expect(error.status).toBe(status);
      expect(getBackendHealthSnapshot().unreachable).toBe(false);
    },
  );

  it.each([502, 503, 504])(
    "marks %i from a proxy, without the envelope, unreachable",
    async (status) => {
      mockFetch(() => Promise.resolve(new Response("<html>bad gateway</html>", { status })));

      const error = await unwrap(client.GET("/api/health")).catch(
        (thrown: unknown) => thrown as ApiError,
      );

      expect(error).toBeInstanceOf(ApiError);
      expect(getBackendHealthSnapshot().unreachable).toBe(true);
    },
  );

  it.each([404, 500])("does not mark %i as an unreachable backend", async (status) => {
    const error = await failingCall(status);

    expect(error.status).toBe(status);
    expect(getBackendHealthSnapshot().unreachable).toBe(false);
  });

  it("marks the backend reachable again after a 2xx answer", async () => {
    mockFetch(() => Promise.reject(new TypeError("network down")));
    await unwrap(client.GET("/api/health")).catch(() => undefined);
    expect(getBackendHealthSnapshot().unreachable).toBe(true);

    mockFetch(() => Promise.resolve(jsonResponse({ status: "ok", version: "9" })));
    await unwrap(client.GET("/api/health"));

    expect(getBackendHealthSnapshot().unreachable).toBe(false);
  });
});
