import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { t } from "../../i18n";
import { Select } from "./Select";

describe("Select", () => {
  it("renders a combobox with its options", () => {
    render(
      <Select aria-label={t.library.filters.state} value="complete" onChange={() => undefined}>
        <option value="all">{t.library.filters.all}</option>
        <option value="complete">{t.library.filters.complete}</option>
      </Select>,
    );

    const select = screen.getByRole("combobox", { name: t.library.filters.state });
    expect(select).toHaveValue("complete");
    expect(screen.getByRole("option", { name: t.library.filters.all })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: t.library.filters.complete })).toBeInTheDocument();
  });

  it("can be disabled", () => {
    render(
      <Select aria-label={t.library.filters.sort} disabled>
        <option value="name">{t.library.filters.name}</option>
      </Select>,
    );

    expect(screen.getByRole("combobox", { name: t.library.filters.sort })).toBeDisabled();
  });
});
