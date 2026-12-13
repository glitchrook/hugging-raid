import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Library } from "./components/Library";
import { DEFAULT_SORT, DEFAULT_VIEW } from "./libraryView";
import { jsonResponse, mockApi } from "./testSupport";

const sourceRoot = dirname(fileURLToPath(import.meta.url));
const payload = "<img src=x onerror=alert(1)>";

describe("untrusted repository content", () => {
  it("is rendered as text, never as HTML", async () => {
    mockApi({
      "GET /api/models": () =>
        jsonResponse({
          models: [
            {
              dir_name: "org--model",
              repo_id: `org/${payload}`,
              state: "complete",
              revision: "1234567890abcdef",
              total_size: 1,
              format: [payload],
              quantization: [],
              runtime: [],
              license: payload,
              tags: [payload],
              parameter_count: null,
              partial: false,
            },
          ],
          skipped: [],
          free_space: 1,
        }),
    });

    render(<Library view={DEFAULT_VIEW} sort={DEFAULT_SORT} onNavigate={vi.fn()} />);

    expect(await screen.findByRole("link", { name: payload })).toBeInTheDocument();
    expect(screen.getByText("org")).toBeInTheDocument();
    expect(screen.getAllByText(payload).length).toBeGreaterThan(0);
    expect(document.querySelector("img")).toBeNull();
  });

  it("uses no raw HTML sink anywhere in the app source", () => {
    const files = [
      join(sourceRoot, "App.tsx"),
      join(sourceRoot, "components", "AddScreen.tsx"),
      join(sourceRoot, "components", "jobs", "JobBlock.tsx"),
      join(sourceRoot, "components", "Library.tsx"),
      join(sourceRoot, "components", "library", "ModelDetails.tsx"),
      join(sourceRoot, "jobs", "store.ts"),
    ];
    for (const file of files) {
      const source = readFileSync(file, "utf-8");
      expect(source, file).not.toContain("dangerouslySetInnerHTML");
      expect(source, file).not.toContain("innerHTML");
    }
  });
});
