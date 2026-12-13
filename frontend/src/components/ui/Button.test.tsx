import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Button } from "./Button";
import { PlusIcon } from "./icons";

describe("Button", () => {
  it("renders every variant and size on one button class", () => {
    const variants = ["primary", "secondary", "danger", "ghost"] as const;
    const sizes = ["sm", "md", "lg"] as const;
    const { container } = render(
      <>
        {variants.map((variant) => (
          <Button key={variant} variant={variant}>
            {variant}
          </Button>
        ))}
        {sizes.map((size) => (
          <Button key={size} size={size}>
            {size}
          </Button>
        ))}
      </>,
    );

    for (const variant of variants) {
      expect(screen.getByRole("button", { name: variant })).toHaveClass(`button--${variant}`);
    }
    for (const size of sizes) {
      expect(screen.getByRole("button", { name: size })).toHaveClass(`button--${size}`);
    }
    expect(container.querySelectorAll(".button")).toHaveLength(7);
  });

  it("is a button that does not submit by default and can be disabled", () => {
    const onClick = vi.fn();
    render(
      <Button disabled onClick={onClick}>
        control-save
      </Button>,
    );

    const button = screen.getByRole("button", { name: "control-save" });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute("type", "button");
    expect(onClick).not.toHaveBeenCalled();
  });

  it("is a link when href is given", () => {
    render(<Button href="#/library">control-back</Button>);

    const link = screen.getByRole("link", { name: "control-back" });
    expect(link).toHaveAttribute("href", "#/library");
    expect(link).not.toHaveAttribute("disabled");
  });

  it("renders a leading decorative icon beside its label", () => {
    render(
      <Button icon={<PlusIcon />} href="#/add">
        control-add
      </Button>,
    );

    const link = screen.getByRole("link", { name: "control-add" });
    const icon = link.querySelector(".button-icon svg");
    expect(icon).not.toBeNull();
    expect(icon).toHaveAttribute("aria-hidden", "true");
    expect(screen.getByText("control-add")).toBeInTheDocument();
  });
});
