import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { t } from "../../i18n";
import { TextInput } from "./TextInput";

describe("TextInput", () => {
  it("renders an input with its type, value and id", () => {
    render(<TextInput id="token" type="password" value="secret" readOnly />);

    const input = screen.getByDisplayValue("secret");
    expect(input).toHaveAttribute("type", "password");
    expect(input).toHaveValue("secret");
    expect(input).toHaveAttribute("id", "token");
  });

  it("can be disabled", () => {
    render(<TextInput aria-label={t.add.searchLabel} disabled />);

    expect(screen.getByRole("textbox", { name: t.add.searchLabel })).toBeDisabled();
  });
});
