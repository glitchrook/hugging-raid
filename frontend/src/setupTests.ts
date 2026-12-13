import "@testing-library/jest-dom/vitest";

import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

const defaultResponse = () =>
  Promise.resolve(new Response("{}", { headers: { "Content-Type": "application/json" } }));
const testFetch = vi.fn(defaultResponse);

// openapi-fetch captures `fetch` when the generated client module is loaded.
// A stable mock function lets every test replace its implementation without
// losing that captured reference.
globalThis.fetch = testFetch;

// Without Vitest globals, React Testing Library does not register its own
// afterEach; unmount every rendered component between tests.
afterEach(async () => {
  cleanup();
  const { resetBackendHealthStore } = await import("./backendHealth");
  resetBackendHealthStore();
  const { resetJobStore } = await import("./jobs/store");
  resetJobStore();
  testFetch.mockReset();
  testFetch.mockImplementation(defaultResponse);
});

/**
 * jsdom's Request implementation requires an absolute URL, while the app and
 * openapi-fetch deliberately use origin-relative URLs. Give tests a Request
 * that resolves the app's own paths against the test origin.
 */
class OriginRelativeRequest extends Request {
  constructor(input: RequestInfo | URL, init?: RequestInit) {
    super(
      typeof input === "string" && input.startsWith("/") ? `http://localhost${input}` : input,
      init,
    );
  }
}

globalThis.Request = OriginRelativeRequest as typeof Request;
