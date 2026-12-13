import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { t } from "../../i18n";
import { Button } from "./Button";
import { EmptyState } from "./EmptyState";

describe("EmptyState", () => {
  it("renders its icon, title, body and one action", () => {
    render(
      <EmptyState
        icon={<span>□</span>}
        title={t.library.empty.title}
        body={t.library.empty.body}
        action={<Button href="#/add">Use the action</Button>}
      />,
    );

    expect(screen.getByRole("heading", { name: t.library.empty.title })).toBeInTheDocument();
    expect(screen.getByText(t.library.empty.body)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Use the action" })).toBeInTheDocument();
    expect(screen.getByText("□")).toBeInTheDocument();
  });
});
