import createClient from "openapi-fetch";
import type { components, paths } from "./schema";
import { markBackendReachable, markBackendUnreachable } from "../backendHealth";

/**
 * The backend's one error body, as the OpenAPI schema defines it. Every
 * non-2xx answer is `{"error": ErrorBody}` (AGENTS.md, "API").
 */
export type ErrorBody = components["schemas"]["ErrorBody"];

/** The body of a failed API call, plus the HTTP status it arrived with. */
export class ApiError extends Error {
  readonly status: number;
  readonly body: ErrorBody;

  constructor(status: number, body: ErrorBody) {
    super(body.message);
    this.name = "ApiError";
    this.status = status;
    this.body = body;
  }
}

/**
 * The configured client for the whole app. `baseUrl` is empty on purpose: every
 * request keeps the page's own origin, in the dev server (which proxies `/api`)
 * and in the image alike, so mutating requests stay same-origin as the API
 * requires and no CORS is ever needed.
 */
export const client = createClient<paths>({ baseUrl: "" });

/** What every `client.GET/POST/...` call resolves to, by openapi-fetch's shape. */
type ApiResult<T> = {
  data?: T;
  error?: unknown;
  response: Response;
};

/** A proxy answering for a backend that is not there. */
const proxyFailureStatuses = new Set([502, 503, 504]);

/**
 * Turn one API call into its data, or into the backend's error envelope.
 *
 * openapi-fetch never throws for an HTTP error; it hands the parsed body back
 * in `error`. This helper closes that gap for the app: a non-2xx answer becomes
 * an `ApiError` carrying the envelope's `{ code, message, retryable }`, and a
 * body that is not the envelope (a proxy's HTML, say) becomes one that says so.
 */
export async function unwrap<T>(result: Promise<ApiResult<T>>): Promise<T> {
  let settled: ApiResult<T>;
  try {
    settled = await result;
  } catch (error) {
    if (error instanceof TypeError) {
      markBackendUnreachable();
      throw networkError(error);
    }
    throw error;
  }
  const { data, error, response } = settled;
  if (!response.ok) {
    // The backend itself answers a Hub failure with a 502 in its own error
    // envelope: that is the Hub being unreachable, not the backend. Only an
    // answer that is not the envelope comes from a proxy in front of a dead
    // backend.
    if (proxyFailureStatuses.has(response.status) && !isErrorEnvelope(error)) {
      markBackendUnreachable();
    }
    throw errorFrom(response.status, error);
  }
  markBackendReachable();
  if (data === undefined) {
    throw new ApiError(response.status, unexpected(response.status, "without a body"));
  }
  return data;
}

/** A failed fetch is still an `ApiError`, so no raw `TypeError` reaches a notice. */
function networkError(error: unknown): ApiError {
  return new ApiError(0, {
    code: "network",
    message: error instanceof Error ? error.message : "the backend could not be reached",
    retryable: true,
  });
}

/** Build the `ApiError` for a non-2xx answer, envelope or not. */
function errorFrom(status: number, body: unknown): ApiError {
  if (isErrorEnvelope(body)) {
    return new ApiError(status, body.error);
  }
  return new ApiError(status, unexpected(status, "without its error envelope"));
}

/** The complete error body: `{"error": {code, message, retryable}}`. */
function isErrorEnvelope(value: unknown): value is { error: ErrorBody } {
  return (
    typeof value === "object" && value !== null && isErrorBody((value as { error?: unknown }).error)
  );
}

/** The envelope's body, with its three required properties of the right type. */
function isErrorBody(value: unknown): value is ErrorBody {
  return (
    typeof value === "object" &&
    value !== null &&
    typeof (value as { code?: unknown }).code === "string" &&
    typeof (value as { message?: unknown }).message === "string" &&
    typeof (value as { retryable?: unknown }).retryable === "boolean"
  );
}

/** What the app throws when the answer does not follow the API's own contract. */
function unexpected(status: number, detail: string): ErrorBody {
  return {
    code: "unexpected_response",
    message: `the API answered ${status} ${detail}`,
    // The backend's own rule: retryable from 500 upwards.
    retryable: status >= 500,
  };
}
