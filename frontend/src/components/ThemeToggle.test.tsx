import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { t } from "../i18n";
import { applyTheme, setTheme, storedTheme, THEME_STORAGE_KEY } from "../theme";
import { stubMatchMedia } from "../testSupport";
import { ThemeToggle } from "./ThemeToggle";

beforeEach(() => {
  window.localStorage.removeItem(THEME_STORAGE_KEY);
  act(() => applyTheme("light"));
});

afterEach(() => {
  window.localStorage.removeItem(THEME_STORAGE_KEY);
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("the theme toggle", () => {
  it("is one named icon button, pressed while the dark theme is in force", () => {
    render(<ThemeToggle />);
    expect(screen.getAllByRole("button")).toHaveLength(1);
    const button = screen.getByRole("button", { name: t.shell.switchToDarkTheme });
    expect(button).toHaveAttribute("aria-pressed", "false");
    expect(button).toHaveAttribute("title", t.shell.switchToDarkTheme);
    expect(button.querySelector("svg")).toHaveAttribute("aria-hidden", "true");
    const lightIcon = button.querySelector("svg")?.innerHTML;
    act(() => applyTheme("dark"));
    expect(button).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: t.shell.switchToLightTheme })).toBe(button);
    expect(button).toHaveAttribute("title", t.shell.switchToLightTheme);
    expect(button.querySelector("svg")?.innerHTML).not.toBe(lightIcon);
  });

  it("reads the theme in force on first render", () => {
    act(() => applyTheme("dark"));
    render(<ThemeToggle />);
    expect(screen.getByRole("button", { name: t.shell.switchToLightTheme })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
  });

  it("flips the attribute and persists the choice", () => {
    render(<ThemeToggle />);
    const button = screen.getByRole("button", { name: t.shell.switchToDarkTheme });
    fireEvent.click(button);
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("dark");
    expect(button).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: t.shell.switchToLightTheme })).toBe(button);
    fireEvent.click(button);
    expect(document.documentElement).toHaveAttribute("data-theme", "light");
    expect(window.localStorage.getItem(THEME_STORAGE_KEY)).toBe("light");
    expect(button).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", { name: t.shell.switchToDarkTheme })).toBe(button);
  });

  it("keeps every toggle in step through the one attribute", () => {
    render(
      <>
        <ThemeToggle />
        <ThemeToggle />
      </>,
    );
    const [first, second] = screen.getAllByRole("button", {
      name: t.shell.switchToDarkTheme,
    });
    fireEvent.click(first);
    expect(second).toHaveAttribute("aria-pressed", "true");
  });

  it("follows the system while nothing is stored", () => {
    const media = stubMatchMedia(false);
    render(<ThemeToggle />);
    expect(screen.getByRole("button", { name: t.shell.switchToDarkTheme })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    act(() => media.change(true));
    expect(screen.getByRole("button", { name: t.shell.switchToLightTheme })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(document.documentElement).toHaveAttribute("data-theme", "dark");
    expect(storedTheme()).toBeNull();
  });

  it("stops following the system once a choice is stored", () => {
    const media = stubMatchMedia(false);
    act(() => setTheme("light"));
    render(<ThemeToggle />);
    act(() => media.change(true));
    expect(screen.getByRole("button", { name: t.shell.switchToDarkTheme })).toHaveAttribute(
      "aria-pressed",
      "false",
    );
    expect(document.documentElement).toHaveAttribute("data-theme", "light");
  });

  it("stops listening to the system when the last toggle goes", () => {
    const media = stubMatchMedia(false);
    const stop = vi.spyOn(media.query, "removeEventListener");
    const view = render(<ThemeToggle />);
    expect(stop).not.toHaveBeenCalled();
    view.unmount();
    expect(stop).toHaveBeenCalledTimes(1);
  });
});
