import { describe, expect, it } from "vitest";
import {
  DEFAULT_FILTERS,
  DEFAULT_MAP_FILTERS,
  buildExportUrl,
  companyIdFromSearchParams,
  companyQueryString,
  countActiveFilters,
  countActiveMapFilters,
  extractDuplicateMatches,
  filtersFromSearchParams,
  filtersToSearchParams,
  mapFiltersFromCompanyFilters,
  mapFiltersFromSearchParams,
  mapFiltersToSearchParams,
  mapQueryString,
  mapUrlFromFilters,
  type CompanyFilterState,
  type MapFilterState,
} from "@/lib/query";

describe("filtersFromSearchParams", () => {
  it("returns defaults for empty or invalid params", () => {
    expect(filtersFromSearchParams("")).toEqual(DEFAULT_FILTERS);
    const parsed = filtersFromSearchParams(
      "category=retail&has_email=maybe&verification_status=bogus&sort_by=price&sort_order=sideways&page=0&page_size=7&min_quality=abc&max_quality=999",
    );
    expect(parsed.category).toBe("");
    expect(parsed.has_email).toBe("");
    expect(parsed.verification_status).toBe("");
    expect(parsed.sort_by).toBe("quality");
    expect(parsed.sort_order).toBe("desc");
    expect(parsed.page).toBe(1);
    expect(parsed.page_size).toBe(25);
    expect(parsed.min_quality).toBe("");
    expect(parsed.max_quality).toBe("100");
  });

  it("parses all supported parameters", () => {
    const params = new URLSearchParams({
      q: "  softver  ",
      category: "it",
      district_id: "3",
      source_id: "2",
      has_email: "true",
      has_phone: "false",
      has_website: "true",
      has_location: "false",
      verification_status: "verified",
      needs_review: "true",
      min_quality: "40",
      max_quality: "80",
      sort_by: "name",
      sort_order: "asc",
      page: "2",
      page_size: "50",
    });
    expect(filtersFromSearchParams(params)).toEqual({
      q: "softver",
      category: "it",
      district_id: "3",
      source_id: "2",
      has_email: "true",
      has_phone: "false",
      has_website: "true",
      has_location: "false",
      verification_status: "verified",
      needs_review: "true",
      min_quality: "40",
      max_quality: "80",
      sort_by: "name",
      sort_order: "asc",
      page: 2,
      page_size: 50,
    });
  });

  it("drops malformed ids and accepts category values", () => {
    const parsed = filtersFromSearchParams(
      new URLSearchParams({ category: "logistics", district_id: "abc", source_id: "-4" }),
    );
    expect(parsed.category).toBe("logistics");
    expect(parsed.district_id).toBe("");
    expect(parsed.source_id).toBe("");
  });

  it("swaps inverted quality ranges and clamps scores", () => {
    const swapped = filtersFromSearchParams("min_quality=90&max_quality=20");
    expect(swapped.min_quality).toBe("20");
    expect(swapped.max_quality).toBe("90");

    const clamped = filtersFromSearchParams("min_quality=-10&max_quality=250");
    expect(clamped.min_quality).toBe("0");
    expect(clamped.max_quality).toBe("100");

    const onlyMin = filtersFromSearchParams("min_quality=60");
    expect(onlyMin.min_quality).toBe("60");
    expect(onlyMin.max_quality).toBe("");
  });
});

describe("filtersToSearchParams", () => {
  const filters: CompanyFilterState = {
    ...DEFAULT_FILTERS,
    q: "  alfa  ",
    category: "it",
    district_id: "3",
    source_id: "2",
    has_email: "true",
    has_phone: "false",
    has_website: "true",
    has_location: "false",
    verification_status: "verified",
    needs_review: "true",
    min_quality: "40",
    max_quality: "80",
    sort_by: "name",
    sort_order: "asc",
    page: 3,
    page_size: 50,
  };

  it("round-trips through filtersFromSearchParams", () => {
    const params = filtersToSearchParams(filters);
    expect(params.get("q")).toBe("alfa");
    expect(params.get("category")).toBe("it");
    expect(params.get("has_phone")).toBe("false");
    expect(params.get("has_location")).toBe("false");
    expect(params.get("min_quality")).toBe("40");
    expect(params.get("max_quality")).toBe("80");
    expect(params.get("page")).toBe("3");
    expect(params.get("page_size")).toBe("50");
    expect(filtersFromSearchParams(params)).toEqual({ ...filters, q: "alfa" });
  });

  it("omits blank filters and keeps default paging and sort", () => {
    const params = filtersToSearchParams(DEFAULT_FILTERS);
    expect([...params.keys()]).toEqual(["sort_by", "sort_order", "page", "page_size"]);
    expect(params.toString()).toBe("sort_by=quality&sort_order=desc&page=1&page_size=25");
    expect(companyQueryString(DEFAULT_FILTERS)).toBe(params.toString());
  });

  it("supports export options with ids and without paging", () => {
    const params = filtersToSearchParams(filters, { paging: false, ids: [4, 9] });
    expect(params.has("page")).toBe(false);
    expect(params.has("page_size")).toBe(false);
    expect(params.get("ids")).toBe("4,9");

    const noSort = filtersToSearchParams(filters, { omitSort: true });
    expect(noSort.has("sort_by")).toBe(false);
    expect(noSort.has("sort_order")).toBe(false);
  });
});

describe("countActiveFilters", () => {
  it("ignores sort and paging defaults", () => {
    expect(countActiveFilters(DEFAULT_FILTERS)).toBe(0);
    expect(
      countActiveFilters({
        ...DEFAULT_FILTERS,
        sort_by: "name",
        sort_order: "asc",
        page: 4,
        page_size: 100,
      }),
    ).toBe(0);
  });

  it("counts q, tri-state filters and score bounds", () => {
    expect(
      countActiveFilters({
        ...DEFAULT_FILTERS,
        q: "x",
        has_email: "false",
        has_phone: "true",
        needs_review: "false",
        min_quality: "50",
      }),
    ).toBe(5);
  });
});

describe("buildExportUrl", () => {
  it("builds CSV and XLSX export URLs with filters and optional ids", () => {
    const filters: CompanyFilterState = {
      ...DEFAULT_FILTERS,
      category: "logistics",
      has_email: "true",
      page: 4,
    };
    const csv = buildExportUrl("csv", filters);
    expect(csv.startsWith("/api/export/companies.csv?")).toBe(true);
    const csvParams = new URLSearchParams(csv.split("?")[1]);
    expect(csvParams.get("category")).toBe("logistics");
    expect(csvParams.get("has_email")).toBe("true");
    expect(csvParams.has("page")).toBe(false);
    expect(csvParams.has("page_size")).toBe(false);
    expect(csvParams.has("ids")).toBe(false);

    const xlsx = buildExportUrl("xlsx", filters, [2, 5]);
    expect(xlsx.startsWith("/api/export/companies.xlsx?")).toBe(true);
    const xlsxParams = new URLSearchParams(xlsx.split("?")[1]);
    expect(xlsxParams.get("ids")).toBe("2,5");
    expect(xlsxParams.get("category")).toBe("logistics");
  });
});

describe("map filters", () => {
  const mapFilters: MapFilterState = {
    q: " alfa ",
    category: "it",
    district_id: "3",
    has_email: "true",
    has_website: "false",
    verification_status: "source_confirmed",
    needs_review: "true",
  };

  it("parses valid map filters and rejects unsupported values", () => {
    expect(mapFiltersFromSearchParams("")).toEqual(DEFAULT_MAP_FILTERS);
    expect(
      mapFiltersFromSearchParams(
        "q=alfa&category=it&district_id=3&has_email=true&has_website=false&verification_status=source_confirmed&needs_review=true&page=4&company=9",
      ),
    ).toEqual({ ...mapFilters, q: "alfa" });

    const sanitized = mapFiltersFromSearchParams(
      "category=retail&district_id=abc&has_email=maybe&has_website=no&verification_status=bogus&needs_review=1",
    );
    expect(sanitized).toEqual(DEFAULT_MAP_FILTERS);
  });

  it("serializes map filters without blank values and keeps paging/sort out", () => {
    expect(mapQueryString(DEFAULT_MAP_FILTERS)).toBe("");
    expect(mapQueryString(mapFilters)).toBe(
      "q=alfa&category=it&district_id=3&has_email=true&has_website=false&verification_status=source_confirmed&needs_review=true",
    );
    expect(
      mapFiltersToSearchParams(DEFAULT_MAP_FILTERS, 12).toString(),
    ).toBe("company=12");
    expect(
      mapFiltersToSearchParams(DEFAULT_MAP_FILTERS, 0).toString(),
    ).toBe("");
    expect(mapFiltersToSearchParams(mapFilters, 7).get("company")).toBe("7");
  });

  it("extracts a company id only for positive safe integers", () => {
    expect(companyIdFromSearchParams("company=12&category=it")).toBe(12);
    expect(companyIdFromSearchParams(new URLSearchParams("company=007"))).toBe(7);
    expect(companyIdFromSearchParams("company=0")).toBeNull();
    expect(companyIdFromSearchParams("company=-3")).toBeNull();
    expect(companyIdFromSearchParams("company=abc")).toBeNull();
    expect(companyIdFromSearchParams("company=1.5")).toBeNull();
    expect(companyIdFromSearchParams("")).toBeNull();
  });

  it("counts active map filters", () => {
    expect(countActiveMapFilters(DEFAULT_MAP_FILTERS)).toBe(0);
    expect(countActiveMapFilters(mapFilters)).toBe(7);
  });

  it("maps directory filters to map filters and URLs", () => {
    const directoryFilters: CompanyFilterState = {
      ...DEFAULT_FILTERS,
      q: "alfa",
      category: "it",
      district_id: "3",
      source_id: "4",
      has_email: "true",
      has_phone: "true",
      has_website: "false",
      has_location: "true",
      verification_status: "verified",
      needs_review: "true",
      min_quality: "50",
      sort_by: "name",
      sort_order: "asc",
      page: 4,
      page_size: 100,
    };

    expect(mapFiltersFromCompanyFilters(directoryFilters)).toEqual({
      q: "alfa",
      category: "it",
      district_id: "3",
      has_email: "true",
      has_website: "false",
      verification_status: "verified",
      needs_review: "true",
    });
    expect(mapUrlFromFilters(directoryFilters)).toBe(
      "/map?q=alfa&category=it&district_id=3&has_email=true&has_website=false&verification_status=verified&needs_review=true",
    );
    expect(mapUrlFromFilters(DEFAULT_MAP_FILTERS)).toBe("/map");
    expect(mapUrlFromFilters(DEFAULT_MAP_FILTERS, 8)).toBe("/map?company=8");
    expect(mapUrlFromFilters(DEFAULT_MAP_FILTERS, 0)).toBe("/map");
    expect(mapUrlFromFilters(directoryFilters, 9)).toContain("&company=9");
  });
});

describe("extractDuplicateMatches", () => {
  const match = {
    company_id: 1,
    name: "Alfa",
    website: "https://alfa.rs",
    category: "it",
    score: 1,
    auto_merge: true,
    match_type: "website_domain",
    reasons: [],
  };

  it("reads matches from API error details", () => {
    expect(extractDuplicateMatches({ details: { matches: [match] } })).toEqual([match]);
  });

  it("returns an empty array for unknown error shapes", () => {
    expect(extractDuplicateMatches(null)).toEqual([]);
    expect(extractDuplicateMatches(new Error("boom"))).toEqual([]);
    expect(extractDuplicateMatches({ details: { matches: "nope" } })).toEqual([]);
  });
});
