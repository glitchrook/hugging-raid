import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ModelCard, ModelDetail } from "./api/endpoints";
import { App } from "./App";
import { Field } from "./components/ui/Field";
import { TextInput } from "./components/ui/TextInput";
import { t } from "./i18n";
import { resetJobStore } from "./jobs/store";
import { jsonResponse, mockApi, resetWindowLocation, stubEventSource } from "./testSupport";

const revision = "1234567890abcdef1234567890abcdef12345678";
const model: ModelCard = {
  archived_at: "2026-11-25T10:00:00Z",
  dir_name: "org--model",
  format: ["gguf"],
  license: "apache-2.0",
  parameter_count: null,
  partial: true,
  quantization: ["q4_k_m"],
  repo_id: "org/model",
  requested_revision: "main",
  revision,
  runtime: ["llama.cpp"],
  state: "in_progress",
  tags: [],
  total_size: 1024,
};

const detail: ModelDetail = {
  archived_at: "2026-11-25T10:00:00Z",
  dir_name: "org--model",
  files: [],
  format: [],
  hub: { gated: false, tags: [], card: {} },
  job: null,
  license: null,
  parameter_count: null,
  partial: false,
  path: "/models/org--model",
  quantization: [],
  repo_id: "org/model",
  requested_revision: "main",
  revision,
  runtime: [],
  state: "complete",
  tags: [],
  tool: { version: "0.1.0", huggingface_hub: "2.4.0" },
  total_size: 0,
  upstream_files: [],
};

const routes = ["#/library", "#/models/org--model", "#/add", "#/settings", "#/jobs/org%2Fmodel"];

function mockEveryRoute() {
  return mockApi({
    "GET /api/health": () => jsonResponse({ status: "ok", version: "9" }),
    "GET /api/models": () => jsonResponse({ models: [model], skipped: [], free_space: 1024 }),
    "GET /api/models/org--model": () => jsonResponse(detail),
  });
}

beforeEach(() => {
  stubEventSource();
  resetJobStore();
});

afterEach(() => {
  resetWindowLocation();
  resetJobStore();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("the hand-written accessibility rules", () => {
  it("has one main, with the landmarks in order", async () => {
    window.location.hash = "#/library";
    mockEveryRoute();
    const { container } = render(<App />);
    await screen.findByRole("heading", { name: t.library.title });

    expect(document.querySelectorAll("main")).toHaveLength(1);
    const banner = screen.getByRole("banner");
    const main = screen.getByRole("main");
    // No dock (owner, 2026-12-09): the main area is the last landmark.
    expect(screen.queryByRole("contentinfo")).toBeNull();
    expect(banner.compareDocumentPosition(main) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(container.querySelector("main")?.previousElementSibling?.tagName).toBe("HEADER");
  });

  it("names every icon button on every route", async () => {
    for (const hash of routes) {
      window.location.hash = hash;
      mockEveryRoute();
      const { container, unmount } = render(<App />);
      await waitFor(() => {
        expect(container.querySelectorAll("button.icon-button").length).toBeGreaterThan(0);
      });
      const iconButtons = container.querySelectorAll("button.icon-button");
      expect(iconButtons.length).toBeGreaterThan(0);
      for (const button of iconButtons) {
        const name = button.getAttribute("aria-label") ?? button.textContent?.trim() ?? "";
        expect(name).not.toBe("");
        expect(button).toHaveAccessibleName(name);
      }
      unmount();
    }
  });

  it("has no header status and announces an unreachable backend in the toast", async () => {
    mockApi({
      "GET /api/models": () => {
        throw new TypeError("network down");
      },
    });
    render(<App />);

    const title = await screen.findByText(t.backend.unreachableTitle);
    const toast = title.closest(".toast");
    expect(toast).not.toBeNull();
    expect(toast).toHaveAttribute("role", "status");
    expect(toast).toHaveAttribute("aria-live", "polite");

    const banner = screen.getByRole("banner");
    expect(banner.querySelector(".status-indicator")).toBeNull();
    expect(screen.queryByTestId("backend-status")).not.toBeInTheDocument();
  });

  it("wires a field's hint and error to its control", () => {
    render(
      <Field
        label={t.add.searchLabel}
        hint={t.add.typeToSearch}
        error={t.errors.unknown}
        control={(control) => <TextInput {...control} />}
      />,
    );

    const input = screen.getByLabelText(t.add.searchLabel);
    expect(input).toHaveAccessibleDescription(`${t.add.typeToSearch} ${t.errors.unknown}`);
    expect(input).toHaveAttribute("aria-invalid", "true");
  });

  it("gives both tables accessible names and scoped headers", async () => {
    mockEveryRoute();
    window.location.hash = "#/library";
    const { unmount } = render(<App />);
    const library = await screen.findByRole("table", { name: t.library.table.caption });
    for (const header of within(library).getAllByRole("columnheader")) {
      expect(header).toHaveAttribute("scope", "col");
    }
    unmount();

    window.location.hash = "#/models/org--model";
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: t.detail.showFiles }));
    const fileTable = await screen.findByRole("table", { name: t.detail.filesCaption });
    for (const header of within(fileTable).getAllByRole("columnheader")) {
      expect(header).toHaveAttribute("scope", "col");
    }
  });
});
