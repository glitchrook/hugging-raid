import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { t } from "../../i18n";
import { Button } from "./Button";
import { Notice } from "./Notice";

describe("Notice", () => {
  it("renders every variant", () => {
    const variants = ["info", "success", "warning", "danger"] as const;
    render(
      <>
        {variants.map((variant) => (
          <Notice key={variant} variant={variant} message={variant} />
        ))}
      </>,
    );

    for (const variant of variants) {
      expect(screen.getByText(variant).parentElement).toHaveClass(`notice--${variant}`);
    }
  });

  it("carries a title and action, and every notice is polite", () => {
    render(
      <Notice
        variant="danger"
        title={t.library.unavailableTitle}
        message={t.errors.byCode.not_found}
        action={<Button type="button">{t.states.retry}</Button>}
      />,
    );

    expect(screen.getByRole("status")).toHaveTextContent(t.library.unavailableTitle);
    expect(screen.getByRole("status")).toHaveAttribute("aria-live", "polite");
    expect(screen.getByRole("button", { name: t.states.retry })).toBeInTheDocument();
  });
});
