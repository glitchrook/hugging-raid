import { vi, type Mock } from "vitest";

export type FetchHandler = (init?: RequestInit) => Response;

export type RecordedRequest = {
  method: string;
  url: URL;
  body: unknown;
};

/**
 * Mock the one transport openapi-fetch uses, by exact path and query.
 *
 * Every answer is created per call, because a Response body can be read once.
 */
export function mockApi(handlers: Record<string, FetchHandler>) {
  const requests: RecordedRequest[] = [];
  mockFetch(async (input: RequestInfo | URL, init?: RequestInit) => {
    const raw = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
    const url = new URL(raw, "http://localhost/");
    const method = (
      init?.method ?? (typeof input !== "string" && !(input instanceof URL) ? input.method : "GET")
    ).toUpperCase();
    let bodyText: string | null = typeof init?.body === "string" ? init.body : null;
    if (bodyText === null && input instanceof Request) {
      bodyText = await input.clone().text();
    }
    let body: unknown = null;
    if (bodyText !== null) {
      try {
        body = JSON.parse(bodyText);
      } catch {
        body = bodyText;
      }
    }
    requests.push({ method, url, body });
    const handler = handlers[`${method} ${url.pathname}${url.search}`];
    if (handler === undefined) {
      return jsonResponse(
        {
          error: {
            code: "not_found",
            message: `no test handler for ${method} ${url.pathname}`,
            retryable: false,
          },
        },
        404,
      );
    }
    return handler(init);
  });
  return requests;
}

/** Replace the stable test fetch implementation and return its mock. */
export function mockFetch(
  handler: (input: RequestInfo | URL, init?: RequestInit) => Promise<Response>,
): Mock {
  const mock = globalThis.fetch as Mock;
  mock.mockReset();
  mock.mockImplementation(handler);
  return mock;
}

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

export function errorResponse(
  status: number,
  message: string,
  retryable = status >= 500,
  code = codeForStatus(status),
): Response {
  return jsonResponse(
    {
      error: { code, message, retryable },
    },
    status,
  );
}

function codeForStatus(status: number): string {
  const codes: Record<number, string> = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    422: "unprocessable_entity",
    429: "too_many_requests",
    500: "internal_server_error",
    503: "service_unavailable",
  };
  return codes[status] ?? "unexpected_response";
}

type EventListenerForTest = (event: Event) => void;

export class FakeEventSource {
  static instances: FakeEventSource[] = [];

  readonly url: string;
  readonly close = vi.fn();
  private readonly listeners = new Map<string, EventListenerForTest[]>();

  constructor(url: string) {
    this.url = url;
    FakeEventSource.instances.push(this);
  }

  addEventListener(type: string, listener: EventListenerForTest): void {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
  }

  emitJob(job: unknown): void {
    this.emit("job", JSON.stringify(job));
  }

  emitDone(done: unknown): void {
    this.emit("done", JSON.stringify(done));
  }

  emitError(): void {
    this.emit("error", "");
  }

  private emit(type: string, data: string): void {
    const event = type === "error" ? new Event("error") : new MessageEvent(type, { data });
    for (const listener of this.listeners.get(type) ?? []) {
      listener(event);
    }
  }
}

export function stubEventSource(): FakeEventSource[] {
  FakeEventSource.instances = [];
  vi.stubGlobal("EventSource", FakeEventSource);
  return FakeEventSource.instances;
}

export function resetWindowLocation(): void {
  window.location.hash = "";
}

type ChangeListener = () => void;

/** What the stubbed `matchMedia` hands out; `matches` is the system's answer now. */
export type MatchMediaQueryStub = {
  matches: boolean;
  media: string;
  addEventListener(type: string, listener: ChangeListener): void;
  removeEventListener(type: string, listener: ChangeListener): void;
};

export type MatchMediaStub = {
  query: MatchMediaQueryStub;
  /** The system preference changes, and every listener hears it. */
  change(matches: boolean): void;
};

/** jsdom has no matchMedia. Give it one whose answer a test can flip. */
export function stubMatchMedia(matches: boolean): MatchMediaStub {
  const listeners = new Set<ChangeListener>();
  const query: MatchMediaQueryStub = {
    matches,
    media: "(prefers-color-scheme: dark)",
    addEventListener(_type, listener) {
      listeners.add(listener);
    },
    removeEventListener(_type, listener) {
      listeners.delete(listener);
    },
  };
  vi.stubGlobal(
    "matchMedia",
    vi.fn(() => query),
  );
  return {
    query,
    change(next) {
      query.matches = next;
      for (const listener of listeners) {
        listener();
      }
    },
  };
}
