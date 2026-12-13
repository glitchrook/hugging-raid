import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Badge } from "./Badge";

describe("Badge", () => {
  it("renders every state variant", () => {
    const variants = [
      "complete",
      "in_progress",
      "incomplete",
      "partial",
      "neutral",
      "unknown",
      "update",
      "warning",
    ] as const;
    render(
      <>
        {variants.map((variant) => (
          <Badge key={variant} variant={variant}>
            {variant}
          </Badge>
        ))}
      </>,
    );

    for (const variant of variants) {
      const expected = variant === "in_progress" ? "in-progress" : variant;
      expect(screen.getByText(variant)).toHaveClass(`badge--${expected}`);
    }
  });
});
