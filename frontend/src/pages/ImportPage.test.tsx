import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";
import { ImportPage } from "@/pages/ImportPage";
import type {
  ImportBatchDetail,
  ImportBatchSummary,
  ImportErrorsResponse,
  ImportRow,
  ImportSummary,
} from "@/types";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function makeMapping(overrides: Record<string, string | null> = {}): Record<string, string | null> {
  return {
    name: null,
    category: null,
    description: null,
    website: null,
    address: null,
    city: null,
    registration_number: null,
    tax_number: null,
    latitude: null,
    longitude: null,
    location_accuracy: null,
    email: null,
    emails: null,
    phone: null,
    phones: null,
    linkedin: null,
    facebook: null,
    instagram: null,
    source_url: null,
    source_record_id: null,
    ...overrides,
  };
}

function makeSummary(overrides: Partial<ImportSummary> = {}): ImportSummary {
  return {
    total_rows: 1,
    create_count: 0,
    update_count: 0,
    skip_count: 0,
    invalid_count: 0,
    failed_count: 0,
    duplicate_count: 0,
    warning_count: 0,
    missing_fields: { website: 0, email: 0, phone: 0, address: 0, coordinates: 0 },
    rows_with_missing_fields: 0,
    ...overrides,
  };
}

function makeRow(overrides: Partial<ImportRow> = {}): ImportRow {
  return {
    row_number: 1,
    action: "create",
    name: "Acme DOO",
    reason: null,
    matched_company_id: null,
    matched_company_name: null,
    match_type: null,
    duplicate_row_number: null,
    duplicate_matches: [],
    errors: [],
    warnings: [],
    missing_fields: [],
    changes: [],
    contacts_to_add: [],
    source_record_id: "import:abc:row:1",
    category: "it",
    ...overrides,
  };
}

function makeBatch(overrides: Partial<ImportBatchDetail> = {}): ImportBatchDetail {
  const summary = makeSummary();
  return {
    id: 7,
    filename: "companies.csv",
    format: "csv",
    file_size: 128,
    file_sha256: "abc",
    mode: "create_or_merge",
    status: "previewed",
    row_count: 1,
    create_count: 0,
    update_count: 0,
    skip_count: 0,
    invalid_count: 0,
    failed_count: 0,
    duplicate_count: 0,
    warning_count: 0,
    error_message: null,
    committed_at: null,
    created_at: "2026-12-20T10:00:00Z",
    updated_at: "2026-12-20T10:00:00Z",
    columns: ["Firma Naziv", "Web Stranica"],
    mapping: makeMapping(),
    preview: {
      mode: "create_or_merge",
      summary,
      missing_fields: summary.missing_fields,
      rows: [makeRow()],
      required_fields_unmapped: [],
      unmapped_columns: [],
      mapping_warnings: [],
    },
    result: null,
    ...overrides,
  };
}

const initialDetail = makeBatch({
  mode: "create_only",
  mapping: makeMapping(),
  preview: {
    mode: "create_only",
    summary: makeSummary({
      invalid_count: 1,
      missing_fields: { website: 1, email: 0, phone: 0, address: 0, coordinates: 0 },
      rows_with_missing_fields: 1,
    }),
    missing_fields: { website: 1, email: 0, phone: 0, address: 0, coordinates: 0 },
    rows: [
      makeRow({
        action: "invalid",
        name: "Acme DOO",
        reason: "Company name is required",
        category: null,
        errors: [{ field: "name", message: "Company name is required" }],
        missing_fields: ["website"],
      }),
    ],
    required_fields_unmapped: ["name"],
    unmapped_columns: ["Web Stranica"],
    mapping_warnings: [
      "Required field 'name' is not mapped to any column. Map a column to 'name' before committing.",
    ],
  },
});

const patchedRow = makeRow({
  action: "create",
  name: "Acme DOO",
  category: "it",
  missing_fields: ["website"],
  warnings: ["Possible duplicate of company #3 'Acme' (name, score 0.80); new record will be flagged for review"],
  contacts_to_add: [
    { contact_type: "email", value: "office@acme.rs", normalized_value: "office@acme.rs" },
  ],
});

const patchedDetail = makeBatch({
  mode: "create_only",
  updated_at: "2026-12-20T10:02:00Z",
  mapping: makeMapping({ name: "Firma Naziv" }),
  preview: {
    mode: "create_only",
    summary: makeSummary({
      create_count: 1,
      duplicate_count: 1,
      warning_count: 1,
      missing_fields: { website: 1, email: 0, phone: 0, address: 0, coordinates: 0 },
      rows_with_missing_fields: 1,
    }),
    missing_fields: { website: 1, email: 0, phone: 0, address: 0, coordinates: 0 },
    rows: [patchedRow],
    required_fields_unmapped: [],
    unmapped_columns: [],
    mapping_warnings: [],
  },
});

const committedDetail: ImportBatchDetail = makeBatch({
  id: 7,
  status: "committed",
  mode: "create_only",
  updated_at: "2026-12-20T10:03:00Z",
  committed_at: "2026-12-20T10:03:00Z",
  mapping: makeMapping({ name: "Firma Naziv" }),
  preview: patchedDetail.preview,
  result: {
    committed_at: "2026-12-20T10:03:00Z",
    mode: "create_only",
    summary: patchedDetail.preview.summary,
    missing_fields: patchedDetail.preview.missing_fields,
    rows: [{ ...patchedRow, company_id: 42 }],
    created_company_ids: [42],
    updated_company_ids: [],
  },
});

function summaryFromDetail(detail: ImportBatchDetail): ImportBatchSummary {
  const { columns: _columns, mapping: _mapping, preview: _preview, result: _result, ...summary } =
    detail;
  return summary;
}

let fetchMock: Mock;

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/import"]}>
        <ImportPage />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function fetchCall(urlPart: string, method?: string) {
  return fetchMock.mock.calls.find((call) => {
    const url = String(call[0]);
    const init = call[1] as RequestInit | undefined;
    const actualMethod = (init?.method ?? "GET").toUpperCase();
    return url.includes(urlPart) && (!method || actualMethod === method.toUpperCase());
  });
}

beforeEach(() => {
  fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = (init?.method ?? "GET").toUpperCase();

    if (url.includes("/api/imports/preview") && method === "POST") {
      return jsonResponse(initialDetail, 201);
    }
    if (url.includes("/api/imports/7/errors.csv")) {
      return new Response("row_number,action,name\n1,invalid,Acme DOO\n", {
        status: 200,
        headers: {
          "Content-Type": "text/csv; charset=utf-8",
          "Content-Disposition": 'attachment; filename="import-7-errors.csv"',
        },
      });
    }
    if (url.includes("/api/imports/7/errors")) {
      const report: ImportErrorsResponse = {
        batch_id: 7,
        filename: "companies.csv",
        status: "committed",
        include_warnings: true,
        total_rows: 1,
        item_count: 1,
        items: [
          {
            row_number: 1,
            action: "create",
            name: "Acme DOO",
            reason: null,
            matched_company_id: null,
            errors: [],
            warnings: patchedRow.warnings,
            missing_fields: ["website"],
            raw: { "Firma Naziv": "Acme DOO" },
          },
        ],
      };
      return jsonResponse(report);
    }
    if (url.endsWith("/api/imports/7/commit") && method === "POST") {
      return jsonResponse(committedDetail);
    }
    if (url.endsWith("/api/imports/7") && method === "PATCH") {
      return jsonResponse(patchedDetail);
    }
    if (url.endsWith("/api/imports/7") && method === "GET") {
      return jsonResponse(patchedDetail);
    }
    if (url.includes("/api/imports?") && method === "GET") {
      return jsonResponse({ items: [], total: 0, page: 1, page_size: 20, pages: 0 });
    }
    return jsonResponse({ error: { code: "not_found", message: "Not found" } }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("ImportPage", () => {
  it("uploads a file, remaps a missing name, commits and downloads the error report", async () => {
    const user = userEvent.setup();
    renderPage();

    expect(await screen.findByText(/No imports yet/i)).toBeInTheDocument();

    const file = new File(["Firma Naziv\nAcme DOO\n"], "companies.csv", { type: "text/csv" });
    await user.upload(screen.getByLabelText(/csv, json or xlsx file/i), file);
    await user.selectOptions(screen.getByLabelText(/^import mode$/i), "create_only");
    await user.click(screen.getByRole("button", { name: /preview import/i }));

    expect(await screen.findByText(/Required fields are not mapped/i)).toBeInTheDocument();
    expect(screen.getByText(/Missing key fields/i)).toBeInTheDocument();
    expect(screen.getByText(/Website: 1 row\(s\)/i)).toBeInTheDocument();
    const commitButton = screen.getByRole("button", { name: /commit import/i });
    expect(commitButton).toBeDisabled();

    const previewCall = fetchCall("/api/imports/preview", "POST");
    expect(previewCall).toBeTruthy();
    const formData = (previewCall?.[1] as RequestInit | undefined)?.body as FormData;
    expect(formData).toBeInstanceOf(FormData);
    expect((formData.get("file") as File).name).toBe("companies.csv");
    expect(formData.get("mode")).toBe("create_only");

    const mappingSelect = screen.getByLabelText(/company name/i);
    await user.selectOptions(mappingSelect, "Firma Naziv");
    await user.click(screen.getByRole("button", { name: /apply mapping & re-evaluate/i }));

    expect(await screen.findByText(/Mapping updated\. Preview re-evaluated/i)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByText(/Required fields are not mapped/i)).not.toBeInTheDocument();
    });
    const patchCall = fetchCall("/api/imports/7", "PATCH");
    expect(patchCall).toBeTruthy();
    const patchBody = JSON.parse(String((patchCall?.[1] as RequestInit).body)) as {
      mapping: Record<string, string | null>;
      mode: string;
    };
    expect(patchBody.mapping.name).toBe("Firma Naziv");
    expect(patchBody.mapping.email).toBeNull();
    expect(patchBody.mode).toBe("create_only");

    const table = await screen.findByRole("table");
    expect(within(table).getByText("Acme DOO")).toBeInTheDocument();
    expect(within(table).getByText(/office@acme\.rs/)).toBeInTheDocument();
    expect(within(table).getByText(/Possible duplicate of company #3/)).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /commit import/i })).toBeEnabled();
    });

    await user.click(screen.getByRole("button", { name: /commit import/i }));
    expect(await screen.findByText(/Import committed: 1 created/)).toBeInTheDocument();
    const commitCall = fetchCall("/api/imports/7/commit", "POST");
    expect(commitCall).toBeTruthy();
    const companyLink = await screen.findByRole("link", { name: "Company #42" });
    expect(companyLink).toHaveAttribute("href", "/companies/42");
    expect(screen.getByText(/This batch is committed/i)).toBeInTheDocument();

    const createObjectURL = vi.fn(() => "blob:import-errors");
    const revokeObjectURL = vi.fn();
    Object.defineProperty(URL, "createObjectURL", {
      value: createObjectURL,
      configurable: true,
      writable: true,
    });
    Object.defineProperty(URL, "revokeObjectURL", {
      value: revokeObjectURL,
      configurable: true,
      writable: true,
    });
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});

    await user.click(screen.getByRole("button", { name: /download error report \(csv\)/i }));
    await waitFor(() => {
      expect(clickSpy).toHaveBeenCalledTimes(1);
    });
    expect(fetchCall("/api/imports/7/errors.csv?include_warnings=true")).toBeTruthy();
    expect(createObjectURL).toHaveBeenCalledTimes(1);
    expect(revokeObjectURL).toHaveBeenCalledTimes(1);

    await user.click(screen.getByLabelText(/include warnings in report/i));
    await user.click(screen.getByRole("button", { name: /download error report \(csv\)/i }));
    await waitFor(() => {
      expect(fetchCall("/api/imports/7/errors.csv?include_warnings=false")).toBeTruthy();
    });
    expect(clickSpy).toHaveBeenCalledTimes(2);
  });

  it("opens a committed batch from history and shows the JSON row report", async () => {
    const committedSummary = summaryFromDetail(committedDetail);
    const committedWithId = { ...committedSummary, id: 9, filename: "legacy.csv" };
    const committedBatch: ImportBatchDetail = {
      ...committedDetail,
      id: 9,
      filename: "legacy.csv",
    };
    const errorsReport: ImportErrorsResponse = {
      batch_id: 9,
      filename: "legacy.csv",
      status: "committed",
      include_warnings: true,
      total_rows: 1,
      item_count: 1,
      items: [
        {
          row_number: 1,
          action: "create",
          name: "Acme DOO",
          reason: null,
          matched_company_id: null,
          errors: [],
          warnings: patchedRow.warnings,
          missing_fields: ["website"],
          raw: { "Firma Naziv": "Acme DOO" },
        },
      ],
    };

    fetchMock.mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.includes("/api/imports/9/errors")) {
        return jsonResponse(errorsReport);
      }
      if (url.endsWith("/api/imports/9") && method === "GET") {
        return jsonResponse(committedBatch);
      }
      if (url.includes("/api/imports?") && method === "GET") {
        return jsonResponse({
          items: [committedWithId],
          total: 1,
          page: 1,
          page_size: 20,
          pages: 1,
        });
      }
      return jsonResponse({ error: { code: "not_found", message: "Not found" } }, 404);
    });

    const user = userEvent.setup();
    renderPage();

    const historyButton = await screen.findByRole("button", { name: /legacy\.csv/i });
    await user.click(historyButton);

    expect(await screen.findByText("Import committed")).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Company #42" })).toHaveAttribute(
      "href",
      "/companies/42",
    );
    expect(screen.queryByRole("button", { name: /commit import/i })).not.toBeInTheDocument();
    expect(screen.getByText(/This batch is committed/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/company name/i)).toBeDisabled();

    await user.click(screen.getByRole("button", { name: /view json report/i }));
    expect(await screen.findByText(/"item_count": 1/)).toBeInTheDocument();
    expect(screen.getByText(/1 report item\(s\) across 1 row\(s\)/i)).toBeInTheDocument();
  });
});
