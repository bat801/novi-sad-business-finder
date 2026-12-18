import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";
import { CreateCompanyModal } from "@/components/modals/CreateCompanyModal";
import type { CompanyDetail } from "@/types";

const createdCompany = {
  id: 12,
  name: "Alfa Softver",
  normalized_name: "alfa softver",
  category: "it",
  category_label: "IT",
  contacts: [],
  sources: [],
  verification_history: [],
} as unknown as CompanyDetail;

const conflictBody = {
  error: {
    code: "conflict",
    message: "A likely duplicate company already exists. Review the matches or resubmit with allow_duplicate=true.",
    details: {
      matches: [
        {
          company_id: 7,
          name: "Alfa Softver DOO",
          website: "https://alfa.rs",
          category: "it",
          score: 0.95,
          auto_merge: true,
          match_type: "website_domain",
          reasons: [{ type: "website_domain", weight: 0.95, detail: "Same website domain alfa.rs" }],
        },
      ],
    },
  },
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

let fetchMock: Mock;

function renderModal(handlers: {
  onClose?: () => void;
  onCreated?: (company: CompanyDetail) => void;
} = {}) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <CreateCompanyModal open onClose={handlers.onClose ?? vi.fn()} onCreated={handlers.onCreated} />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  fetchMock = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === "POST") {
      const body = JSON.parse(String(init.body)) as Record<string, unknown>;
      if (body.allow_duplicate === true) {
        return jsonResponse(createdCompany, 201);
      }
      return jsonResponse(conflictBody, 409);
    }
    return jsonResponse({}, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

function postedBodies(): Array<Record<string, unknown>> {
  return fetchMock.mock.calls
    .filter((call) => (call[1] as RequestInit | undefined)?.method === "POST")
    .map((call) => JSON.parse(String((call[1] as RequestInit).body)) as Record<string, unknown>);
}

describe("CreateCompanyModal", () => {
  it("requires a company name before calling the API", async () => {
    const user = userEvent.setup();
    renderModal();

    await user.click(screen.getByRole("button", { name: "Create company" }));
    expect(await screen.findByText("Company name is required.")).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows duplicate matches on 409 and supports allow_duplicate resubmission", async () => {
    const user = userEvent.setup();
    const onCreated = vi.fn();
    const onClose = vi.fn();
    renderModal({ onCreated, onClose });

    await user.type(screen.getByLabelText(/Company name/i), "Alfa Softver");
    await user.type(screen.getByLabelText("Emails"), "office@alfa.rs");
    await user.click(screen.getByRole("button", { name: "Create company" }));

    expect(await screen.findByText("Possible duplicate found")).toBeInTheDocument();
    const duplicateLink = screen.getByRole("link", { name: /Alfa Softver DOO/ });
    expect(duplicateLink).toHaveAttribute("href", "/companies/7");
    expect(screen.getByText(/Same website domain alfa\.rs/)).toBeInTheDocument();
    expect(onCreated).not.toHaveBeenCalled();

    const firstBodies = postedBodies();
    expect(firstBodies).toHaveLength(1);
    expect(firstBodies[0]).toMatchObject({
      name: "Alfa Softver",
      emails: ["office@alfa.rs"],
      verification_status: "unverified",
    });
    expect(firstBodies[0].allow_duplicate).toBeUndefined();

    await user.click(screen.getByRole("button", { name: "Create anyway" }));

    await waitFor(() => expect(onCreated).toHaveBeenCalledWith(createdCompany));
    expect(onClose).toHaveBeenCalled();
    const bodies = postedBodies();
    expect(bodies).toHaveLength(2);
    expect(bodies[1]).toMatchObject({
      name: "Alfa Softver",
      emails: ["office@alfa.rs"],
      allow_duplicate: true,
    });
  });

  it("rejects half-filled coordinates without calling the API", async () => {
    const user = userEvent.setup();
    renderModal();

    await user.type(screen.getByLabelText(/Company name/i), "Alfa Softver");
    await user.type(screen.getByLabelText("Latitude"), "45.2551");
    await user.click(screen.getByRole("button", { name: "Create company" }));

    expect(
      await screen.findByText("Provide both latitude and longitude, or leave both blank."),
    ).toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
