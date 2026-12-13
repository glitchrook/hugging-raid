import { render, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import { t } from "./i18n";
import { jsonResponse, mockApi, resetWindowLocation } from "./testSupport";

afterEach(() => {
  resetWindowLocation();
  vi.restoreAllMocks();
});

beforeEach(() => {
  window.location.hash = "#/add";
});

describe("the shell's regions on odd routes", () => {
  it.each(["#/nonsense", "#/jobs/", "#/models/"])(
    "shows the library pane for %s, which is not a route of its own",
    async (hash) => {
      window.location.hash = hash;
      mockApi({
        "GET /api/models": () => jsonResponse({ models: [], skipped: [], free_space: 1 }),
      });

      const { container } = render(<App />);
      const library = container.querySelector<HTMLElement>(".pane-library");
      expect(library).not.toBeNull();

      expect(
        await within(library as HTMLElement).findByRole("heading", { name: t.library.title }),
      ).toBeInTheDocument();
      expect(container.querySelector(".pane-full")).toBeNull();
    },
  );
});
