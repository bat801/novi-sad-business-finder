import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { Pagination } from "@/components/Pagination";

describe("Pagination", () => {
  it("shows range and page indicator and triggers page changes", () => {
    const onPageChange = vi.fn();
    render(
      <Pagination
        page={2}
        pages={3}
        total={60}
        pageSize={25}
        onPageChange={onPageChange}
        onPageSizeChange={vi.fn()}
      />,
    );
    expect(screen.getByText(/Showing/)).toHaveTextContent("Showing 26–50 of 60");
    expect(screen.getByText(/Page/)).toHaveTextContent("Page 2 of 3");

    fireEvent.click(screen.getByRole("button", { name: "Next page" }));
    expect(onPageChange).toHaveBeenCalledWith(3);

    fireEvent.click(screen.getByRole("button", { name: "Previous page" }));
    expect(onPageChange).toHaveBeenCalledWith(1);
  });

  it("disables navigation at the edges and reports page-size changes", () => {
    const onPageChange = vi.fn();
    const onPageSizeChange = vi.fn();
    render(
      <Pagination
        page={1}
        pages={1}
        total={3}
        pageSize={25}
        onPageChange={onPageChange}
        onPageSizeChange={onPageSizeChange}
      />,
    );
    expect(screen.getByRole("button", { name: "Previous page" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
    expect(screen.getByText(/Showing/)).toHaveTextContent("Showing 1–3 of 3");

    fireEvent.change(screen.getByLabelText("Items per page"), { target: { value: "50" } });
    expect(onPageSizeChange).toHaveBeenCalledWith(50);
  });

  it("handles an empty result set", () => {
    render(
      <Pagination page={1} pages={0} total={0} pageSize={25} onPageChange={vi.fn()} />,
    );
    expect(screen.getByText(/Showing/)).toHaveTextContent("Showing 0–0 of 0");
    expect(screen.getByText(/Page/)).toHaveTextContent("Page 1 of 1");
    expect(screen.getByRole("button", { name: "Next page" })).toBeDisabled();
  });
});
