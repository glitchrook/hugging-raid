import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { formatBytes, t } from "../../i18n";
import { StorageBar } from "./StorageBar";

const GIB = 1024 ** 3;

function fills(): HTMLElement[] {
  return Array.from(document.querySelectorAll<HTMLElement>(".storage-fill"));
}

describe("StorageBar", () => {
  it("divides the disk into the archive, everything else, and what is free", () => {
    render(<StorageBar archived={2 * GIB} free={5 * GIB} total={10 * GIB} />);

    expect(screen.getByRole("img")).toHaveAttribute(
      "aria-label",
      t.library.storageLabel(
        formatBytes(2 * GIB),
        formatBytes(3 * GIB),
        formatBytes(5 * GIB),
        formatBytes(10 * GIB),
      ),
    );
    expect(fills().map((fill) => fill.style.width)).toEqual(["20%", "30%", "50%"]);
  });

  it("covers only the archive and the free space when the disk's size is unknown", () => {
    render(<StorageBar archived={2 * GIB} free={2 * GIB} total={undefined} />);

    expect(fills().map((fill) => fill.style.width)).toEqual(["50%", "0%", "50%"]);
  });

  it("never shows a negative rest when the figures do not add up", () => {
    // A share whose free space is counted on another disk than the models.
    render(<StorageBar archived={8 * GIB} free={4 * GIB} total={10 * GIB} />);

    expect(fills().map((fill) => fill.style.width)).toEqual(["80%", "0%", "40%"]);
    expect(screen.getByRole("img")).toHaveAttribute(
      "aria-label",
      expect.stringContaining(`Other data on the disk: ${formatBytes(0)}`),
    );
  });

  it("is empty, and says so, when there is nothing to measure", () => {
    render(<StorageBar archived={0} free={0} total={0} />);

    expect(fills().map((fill) => fill.style.width)).toEqual(["0%", "0%", "0%"]);
    expect(screen.getByRole("img")).toHaveTextContent(
      t.library.storageShort(formatBytes(0), formatBytes(0)),
    );
    expect(document.querySelector(".storage-text")).not.toHaveClass("mono");
  });
});
