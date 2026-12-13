import { describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import {
  errorDetails,
  errorMessage,
  formatBytes,
  formatDate,
  formatDateTime,
  formatInteger,
  formatRelativeTime,
  locale,
  t,
} from "./index";

const instant = new Date("2026-11-25T10:00:00Z");
const serverSentence = "server-sentence";

function apiError(code: string): ApiError {
  return new ApiError(400, {
    code,
    message: serverSentence,
    retryable: false,
  });
}

describe("the en-US catalogue", () => {
  it("formats a date and a date-time with Intl", () => {
    expect(formatDate(instant)).toBe(
      new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeZone: "UTC" }).format(instant),
    );
    expect(formatDateTime(instant)).toBe(
      new Intl.DateTimeFormat(locale, {
        dateStyle: "medium",
        timeStyle: "short",
        timeZone: "UTC",
      }).format(instant),
    );
  });

  it("formats a relative time with Intl", () => {
    const now = instant;
    const past = new Date(instant.getTime() - 24 * 60 * 60 * 1000);
    const relative = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });

    expect(formatRelativeTime(past, now)).toBe(relative.format(-1, "day"));
    expect(formatRelativeTime(now, now)).toBe(relative.format(0, "second"));
  });

  it("formats bytes in every binary unit", () => {
    const bytes = new Intl.NumberFormat(locale, { maximumFractionDigits: 0 });
    const binary = new Intl.NumberFormat(locale, {
      minimumFractionDigits: 1,
      maximumFractionDigits: 1,
    });

    expect(formatBytes(512)).toBe(`${bytes.format(512)} B`);
    expect(formatBytes(1024)).toBe(`${binary.format(1)} KiB`);
    expect(formatBytes(1024 ** 2)).toBe(`${binary.format(1)} MiB`);
    expect(formatBytes(1024 ** 3)).toBe(`${binary.format(1)} GiB`);
  });

  it("formats integers and pluralises a count", () => {
    expect(formatInteger(1_234_567)).toBe(new Intl.NumberFormat(locale).format(1_234_567));
    expect(formatInteger(7_000_000_000, "compact")).toBe(
      new Intl.NumberFormat(locale, {
        notation: "compact",
        maximumFractionDigits: 1,
      }).format(7_000_000_000),
    );
    expect(t.add.resultCount(1)).toBe(`${formatInteger(1)} ${t.add.resultSingular}`);
    expect(t.add.resultCount(2)).toBe(`${formatInteger(2)} ${t.add.resultPlural}`);
  });

  it("maps every known API code to the catalogue", () => {
    for (const [code, message] of Object.entries(t.errors.byCode)) {
      expect(errorMessage(apiError(code))).toBe(message);
    }
  });

  it("maps unknown, network and unexpected errors, and keeps the sentence as a detail", () => {
    const unknown = apiError("unexpected_status");
    expect(errorMessage(unknown)).toBe(t.errors.unknown);
    expect(errorDetails(unknown)).toBe(serverSentence);
    expect(errorMessage(new TypeError("network-refused"))).toBe(t.errors.network);
    expect(errorMessage(new Error("unreadable-answer"))).toBe(t.errors.unexpected);
    expect(errorMessage("not-an-error")).toBe(t.errors.unknown);
  });
});
