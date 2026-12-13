import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { IconButton } from "./IconButton";
import { PauseIcon } from "./icons";

describe("IconButton", () => {
  it("names itself from the label, not the icon", () => {
    render(<IconButton icon={<PauseIcon />} label="delete-model" />);

    const button = screen.getByRole("button", { name: "delete-model" });
    expect(button).toHaveAttribute("aria-label", "delete-model");
    expect(button).toHaveAttribute("title", "delete-model");
    expect(button.querySelector(".button-icon svg")).toHaveAttribute("aria-hidden", "true");
    expect(screen.queryByText("delete-model")).not.toBeInTheDocument();
  });

  it("can be disabled", () => {
    render(<IconButton icon={<PauseIcon />} label="pause-job" disabled />);

    expect(screen.getByRole("button", { name: "pause-job" })).toBeDisabled();
  });

  it("can be a link when the action navigates", () => {
    render(<IconButton icon={<PauseIcon />} label="open-library" href="#/library" />);

    const link = screen.getByRole("link", { name: "open-library" });
    expect(link).toHaveAttribute("href", "#/library");
    expect(link).toHaveAttribute("title", "open-library");
  });
});
