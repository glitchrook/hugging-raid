import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Checkbox } from "./Checkbox";

describe("Checkbox", () => {
  it("renders an accessible checkbox that can be disabled", () => {
    render(
      <label>
        <span>model.gguf</span>
        <Checkbox checked disabled onChange={() => undefined} />
      </label>,
    );

    const checkbox = screen.getByRole("checkbox", { name: "model.gguf" });
    expect(checkbox).toBeChecked();
    expect(checkbox).toBeDisabled();
    expect(checkbox).toHaveAttribute("type", "checkbox");
  });
});
