import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { t } from "../../i18n";
import { Field } from "./Field";
import { TextInput } from "./TextInput";

describe("Field", () => {
  it("labels its control and wires no description when there is none", () => {
    render(<Field label={t.add.searchLabel} control={(control) => <TextInput {...control} />} />);

    const input = screen.getByLabelText(t.add.searchLabel);
    expect(input).toHaveAttribute("id");
    expect(input).not.toHaveAttribute("aria-describedby");
    expect(input).not.toHaveAttribute("aria-invalid");
  });

  it("describes the control with its hint and error, and marks it invalid", () => {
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
    expect(screen.getByText(t.errors.unknown)).toBeInTheDocument();
  });

  it("gives every field its own ids", () => {
    render(
      <>
        <Field label="field-1" control={(control) => <TextInput {...control} />} />
        <Field label="field-2" control={(control) => <TextInput {...control} />} />
      </>,
    );

    const first = screen.getByLabelText("field-1");
    const second = screen.getByLabelText("field-2");
    expect(first.getAttribute("id")).not.toBe(second.getAttribute("id"));
  });
});
