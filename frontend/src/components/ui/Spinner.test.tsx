import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { t } from "../../i18n";
import { Spinner } from "./Spinner";

describe("Spinner", () => {
  it("announces what it is waiting for", () => {
    render(<Spinner label={t.library.loading} />);

    expect(screen.getByRole("status")).toHaveTextContent(t.library.loading);
    expect(document.querySelector(".spinner-mark")).toHaveAttribute("aria-hidden", "true");
  });
});
