import { ApiError } from "../api/client";
import { enUS } from "./en-US";

export const locale = "en-US";

type Messages = typeof enUS;

/** The catalogue call sites use. A second locale replaces this object. */
export const t: Messages = enUS;

const dateFormatter = new Intl.DateTimeFormat(locale, {
  dateStyle: "medium",
  timeZone: "UTC",
});

const dateTimeFormatter = new Intl.DateTimeFormat(locale, {
  dateStyle: "medium",
  timeStyle: "short",
  timeZone: "UTC",
});

const timeFormatter = new Intl.DateTimeFormat(locale, {
  hour: "numeric",
  minute: "2-digit",
  timeZone: "UTC",
});

const relativeTimeFormatter = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });

const integerFormatters = {
  standard: new Intl.NumberFormat(locale),
  compact: new Intl.NumberFormat(locale, {
    notation: "compact",
    maximumFractionDigits: 1,
  }),
} as const;

const byteFormatters = {
  bytes: new Intl.NumberFormat(locale, { maximumFractionDigits: 0 }),
  binary: new Intl.NumberFormat(locale, {
    minimumFractionDigits: 1,
    maximumFractionDigits: 1,
  }),
} as const;

const byteUnits = ["B", "KiB", "MiB", "GiB", "TiB", "PiB"] as const;

export type IntegerNotation = keyof typeof integerFormatters;
export type DateInput = Date | string | number | null | undefined;

/** A date on its own, in the UI locale and UTC. */
export function formatDate(value: DateInput): string {
  const date = toDate(value);
  return date === null ? t.states.unknown : dateFormatter.format(date);
}

/** A date and time, in the UI locale and UTC. */
export function formatDateTime(value: DateInput): string {
  const date = toDate(value);
  return date === null ? t.states.unknown : dateTimeFormatter.format(date);
}

/**
 * A time of day in the UI locale, such as `2:32 PM`, on a clock that is
 * `utcOffsetMinutes` ahead of UTC. The server states the offset of the zone
 * it means (the container's own), so the browser's zone is never assumed.
 */
export function formatTime(value: DateInput, utcOffsetMinutes = 0): string {
  const date = toDate(value);
  if (date === null) {
    return t.states.unknown;
  }
  const onThatClock = new Date(date.getTime() + utcOffsetMinutes * 60_000);
  return timeFormatter.format(onThatClock);
}

/** A past or future moment in the units people read. */
export function formatRelativeTime(value: DateInput, now: DateInput = new Date()): string {
  const date = toDate(value);
  const reference = toDate(now);
  if (date === null || reference === null) {
    return t.states.unknown;
  }

  const seconds = (date.getTime() - reference.getTime()) / 1000;
  const absoluteSeconds = Math.abs(seconds);
  if (absoluteSeconds < 60) {
    return relativeTimeFormatter.format(Math.round(seconds), "second");
  }

  const divisions: Array<[Intl.RelativeTimeFormatUnit, number]> = [
    ["minute", 60],
    ["hour", 60 * 60],
    ["day", 24 * 60 * 60],
    ["week", 7 * 24 * 60 * 60],
    ["month", 30 * 24 * 60 * 60],
    ["quarter", 91 * 24 * 60 * 60],
    ["year", 365 * 24 * 60 * 60],
  ];
  let unit: Intl.RelativeTimeFormatUnit = "minute";
  let unitSeconds = 60;
  for (const [candidateUnit, candidateSeconds] of divisions) {
    if (absoluteSeconds >= candidateSeconds) {
      unit = candidateUnit;
      unitSeconds = candidateSeconds;
    }
  }
  return relativeTimeFormatter.format(Math.round(seconds / unitSeconds), unit);
}

/** A byte count in binary units, with one decimal from KiB upwards. */
export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) {
    return t.states.unknown;
  }
  if (bytes < 1024) {
    return `${byteFormatters.bytes.format(bytes)} ${byteUnits[0]}`;
  }

  let value = bytes;
  let unit = 0;
  while (value >= 1024 && unit < byteUnits.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${byteFormatters.binary.format(value)} ${byteUnits[unit]}`;
}

/** An integer, standard or in the compact form model cards need. */
export function formatInteger(value: number, notation: IntegerNotation = "standard"): string {
  if (!Number.isFinite(value) || value < 0) {
    return t.states.unknown;
  }
  return integerFormatters[notation].format(value);
}

/** The catalogue message for an error, never the server's own sentence. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    return error.body.code in t.errors.byCode
      ? t.errors.byCode[error.body.code as ErrorCode]
      : t.errors.unknown;
  }
  if (error instanceof TypeError) {
    return t.errors.network;
  }
  if (error instanceof Error) {
    return t.errors.unexpected;
  }
  return t.errors.unknown;
}

/** The server's sentence, for the Details disclosure only. */
export function errorDetails(error: unknown): string | null {
  return error instanceof ApiError ? error.body.message : null;
}

type ErrorCode = keyof typeof t.errors.byCode;

function toDate(value: DateInput): Date | null {
  if (value === null || value === undefined) {
    return null;
  }
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}
