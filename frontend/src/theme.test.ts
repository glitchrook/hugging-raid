import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  applyTheme,
  currentTheme,
  initialTheme,
  setTheme,
  storedTheme,
  THEME_STORAGE_KEY,
} from "./theme";
import { stubMatchMedia } from "./testSupport";

const sourceRoot = dirname(fileURLToPath(import.meta.url));

/** Run the script index.html carries, the one a reload runs before the bundle. */
function runInlineThemeScript(): void {
  const html = readFileSync(join(sourceRoot, "..", "index.html"), "utf-8");
  const match = /<script>\s*([\s\S]*?)\s*<\/script>/.exec(html);
  if (match === null) {
    throw new Error("index.html has no inline script");
  }
  new Function(match[1])();
}

beforeEach(() => {
  document.documentElement.removeAttribute("data-theme");
  window.localStorage.removeItem(THEME_STORAGE_KEY);
});

afterEach(() => {
  document.documentElement.removeAttribute("data-theme");
  window.localStorage.removeItem(THEME_STORAGE_KEY);
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("the initial theme", () => {
  it("follows the system when nothing is stored", () => {
    stubMatchMedia(true);
    expect(initialTheme()).toBe("dark");
  });

  it("prefers light when the system does, or cannot say", () => {
    stubMatchMedia(false);
    expect(initialTheme()).toBe("light");
  });

  it("lets a stored choice win over the system", () => {
    stubMatchMedia(true);
    window.localStorage.setItem(THEME_STORAGE_KEY, "light");
    expect(initialTheme()).toBe("light");
  });

  it("falls back to the system for a stored value that is not a theme", () => {
    stubMatchMedia(false);
    window.localStorage.setItem(THEME_STORAGE_KEY, "sepia");
    expect(storedTheme()).toBeNull();
    expect(initialTheme()).toBe("light");
  });

  it("falls back to the system when storage refuses to answer", () => {
    stubMatchMedia(true);
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new Error("Storage is not available");
    });
    expect(storedTheme()).toBeNull();
    expect(initialTheme()).toBe("dark");
  });
});

describe("the inline script in index.html", () => {
  it("sets the attribute from the stored choice, as a reload does", () => {
    stubMatchMedia(false);
    window.localStorage.setItem(THEME_STORAGE_KEY, "dark");
    runInlineThemeScript();
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
  });

  it("sets the attribute from the system when nothing is stored", () => {
    stubMatchMedia(true);
    runInlineThemeScript();
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
  });

  it("ignores a stored value that is not a theme", () => {
    stubMatchMedia(false);
    window.localStorage.setItem(THEME_STORAGE_KEY, "sepia");
    runInlineThemeScript();
    expect(document.documentElement).toHaveAttribute("data-theme", "light");
  });

  it("works without matchMedia", () => {
    window.localStorage.setItem(THEME_STORAGE_KEY, "dark");
    runInlineThemeScript();
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
  });
});

describe("the theme in force", () => {
  it("reads the attribute, and the initial theme when it is missing", () => {
    stubMatchMedia(true);
    expect(currentTheme()).toBe("dark");
    act(() => applyTheme("light"));
    expect(currentTheme()).toBe("light");
  });

  it("applies a theme without storing it", () => {
    act(() => applyTheme("dark"));
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
    expect(storedTheme()).toBeNull();
  });

  it("sets the attribute and remembers the choice", () => {
    stubMatchMedia(false);
    act(() => setTheme("dark"));
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
    expect(currentTheme()).toBe("dark");
    expect(initialTheme()).toBe("dark");
  });

  it("still applies the choice when storage refuses to keep it", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("QuotaExceededError");
    });
    act(() => setTheme("dark"));
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
    expect(storedTheme()).toBeNull();
  });
});
