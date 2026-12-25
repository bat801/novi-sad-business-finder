import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ErrorBoundary } from "@/components/ErrorBoundary";

let shouldThrow = true;

function MaybeBomb() {
  if (shouldThrow) {
    throw new Error("render failed");
  }
  return <div>Recovered content</div>;
}

afterEach(() => {
  vi.restoreAllMocks();
  shouldThrow = true;
});

describe("ErrorBoundary", () => {
  it("renders a safe fallback and can retry rendering children", async () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const user = userEvent.setup();

    render(
      <ErrorBoundary>
        <MaybeBomb />
      </ErrorBoundary>,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(
      "Something went wrong while rendering this page",
    );
    expect(screen.queryByText("render failed")).not.toBeInTheDocument();
    expect(consoleError).toHaveBeenCalled();

    shouldThrow = false;
    await user.click(screen.getByRole("button", { name: /Try again/i }));
    expect(screen.getByText("Recovered content")).toBeInTheDocument();
  });
});
