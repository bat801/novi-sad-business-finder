import type { Feature, FeatureCollection, MultiPolygon, Polygon } from "geojson";

export type Category = "it" | "logistics" | "other" | "uncertain";

export type VerificationStatus =
  | "discovered"
  | "source_confirmed"
  | "partially_verified"
  | "verified"
  | "unverified"
  | "invalid"
  | "needs_review";

export type ContactType =
  | "email"
  | "phone"
  | "website"
  | "linkedin"
  | "facebook"
  | "instagram"
  | "other";

export type LocationAccuracy = "exact" | "building" | "street" | "approximate" | "unknown";

export interface ContactRead {
  id: number;
  company_id: number;
  contact_type: ContactType;
  value: string;
  normalized_value: string;
  is_primary: boolean;
  verification_status: VerificationStatus;
  source_id: number | null;
  source_name: string | null;
  source_url: string | null;
  collected_at: string;
  last_verified_at: string | null;
}

export interface CompanySourceRead {
  id: number;
  source_id: number;
  source_name: string | null;
  source_type: string | null;
  source_reliability: string | null;
  source_record_id: string | null;
  source_url: string | null;
  collected_at: string;
  last_seen_at: string;
}

export interface VerificationHistoryRead {
  id: number;
  field_name: string;
  old_value: string | null;
  new_value: string | null;
  verification_status: VerificationStatus | null;
  verification_source: string;
  note: string | null;
  checked_at: string;
}

export interface QualityComponent {
  key: string;
  label: string;
  earned: number;
  max: number;
  detail: string;
}

export interface QualityBreakdown {
  total?: number;
  components?: QualityComponent[];
  note?: string;
}

export interface ClassificationSignal {
  kind?: string;
  source?: string;
  category?: string;
  value?: string;
  weight?: number;
}

export interface CompanySummary {
  id: number;
  name: string;
  normalized_name: string;
  category: Category;
  category_label: string;
  classification_confidence: number | null;
  confidence_label: string;
  classification_source: string | null;
  description: string | null;
  registration_number: string | null;
  tax_number: string | null;
  website: string | null;
  website_domain: string | null;
  address: string | null;
  city: string;
  district_id: number | null;
  district_name: string | null;
  latitude: number | null;
  longitude: number | null;
  location_accuracy: LocationAccuracy;
  location_source: string | null;
  normalized_address: string | null;
  geocoding_provider: string | null;
  geocoded_at: string | null;
  discovery_status: string;
  data_quality_score: number;
  verification_status: VerificationStatus;
  last_verified_at: string | null;
  needs_review: boolean;
  review_reason: string | null;
  manual_fields: string[];
  merged_into_id: number | null;
  last_discovered_at: string | null;
  primary_email: string | null;
  primary_phone: string | null;
  email_count: number;
  phone_count: number;
  has_email: boolean;
  has_phone: boolean;
  has_website: boolean;
  source_count: number;
  created_at: string;
  updated_at: string;
}

export interface CompanyDetail extends CompanySummary {
  classification_signals: ClassificationSignal[];
  data_quality_breakdown: QualityBreakdown;
  contacts: ContactRead[];
  sources: CompanySourceRead[];
  verification_history: VerificationHistoryRead[];
}

export interface CompanyMapPoint {
  id: number;
  name: string;
  category: Category;
  category_label: string;
  latitude: number;
  longitude: number;
  location_accuracy: LocationAccuracy;
  district_id: number | null;
  district_name: string | null;
  address: string | null;
  website: string | null;
  verification_status: VerificationStatus;
  data_quality_score: number;
  has_email: boolean;
  has_phone: boolean;
  primary_email: string | null;
  primary_phone: string | null;
  needs_review: boolean;
}

export interface MapResponse {
  items: CompanyMapPoint[];
  total: number;
  truncated: boolean;
}

export interface Page<T> {
  items: T[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface SourceRead {
  id: number;
  name: string;
  source_type: string;
  source_url: string | null;
  terms_url: string | null;
  reliability_level: string;
  description: string | null;
  company_count: number;
}

export interface DistrictRead {
  id: number;
  name: string;
  city: string;
  boundary_source: string | null;
  has_boundary: boolean;
  company_count: number;
}

export interface DistrictFeatureProperties {
  id: number;
  name: string;
  city: string;
  boundary_source: string | null;
  company_count: number;
}

export type DistrictGeometry = Polygon | MultiPolygon;

export type DistrictFeature = Feature<DistrictGeometry, DistrictFeatureProperties>;

export type DistrictFeatureCollection = FeatureCollection<
  DistrictGeometry,
  DistrictFeatureProperties
>;

export interface DuplicateReason {
  type: string;
  weight: number;
  detail: string;
}

export interface DuplicateCandidate {
  id: number;
  company_id: number;
  company_name: string;
  company_category: Category | null;
  candidate_company_id: number;
  candidate_company_name: string;
  candidate_company_category: Category | null;
  score: number;
  reasons: DuplicateReason[];
  status: "pending" | "merged" | "dismissed";
  created_at: string;
  resolved_at: string | null;
}

export interface DuplicateMatch {
  company_id: number;
  name: string;
  website: string | null;
  category: Category | null;
  score: number;
  auto_merge: boolean;
  match_type: string;
  reasons: DuplicateReason[];
}

export interface ApiErrorPayload {
  error?: {
    code?: string;
    message?: string;
    details?: unknown;
  };
}

export type DiscoveryRunStatus =
  | "pending"
  | "running"
  | "completed"
  | "completed_with_errors"
  | "failed"
  | "cancelled";

export type DiscoveryStepStatus = "pending" | "running" | "completed" | "failed" | "skipped";

export interface DiscoveryRunProgress {
  stage?: string;
  total_sources?: number;
  completed_sources?: number;
  failed_sources?: number;
  processed_sources?: number;
  processed_records?: number;
  current_source?: string | null;
  enrichment_enabled?: boolean;
  enrichment_total?: number;
  enrichment_processed?: number;
  enrichment_completed?: number;
  enrichment_needs_review?: number;
  enrichment_failed?: number;
  enrichment_skipped?: number;
  current_enrichment?: string | null;
  warnings?: string[];
  errors?: string[];
  message?: string;
}

/** Metadata for a registered discovery adapter returned by GET /api/discovery/sources. */
export interface DiscoverySourceRead {
  adapter_id: string;
  source_name: string;
  display_name: string;
  source_type: string;
  description: string;
  what_collected: string;
  origin: string;
  access_requirements: string;
  limitations: string;
  rate_limits: string;
  source_url: string | null;
  terms_url: string | null;
  is_available: boolean;
  availability_note: string | null;
}

export interface DiscoveryStepRead {
  id: number;
  source_name: string;
  adapter_id: string | null;
  display_name: string | null;
  status: DiscoveryStepStatus;
  attempts: number;
  started_at: string | null;
  completed_at: string | null;
  discovered_count: number;
  new_count: number;
  updated_count: number;
  duplicate_count: number;
  ignored_count: number;
  failed_count: number;
  error_message: string | null;
}

export interface DiscoveredCompanyRead {
  company_id: number;
  name: string;
  category: Category;
  category_label: string;
  city: string;
  website: string | null;
  verification_status: VerificationStatus;
  data_quality_score: number;
  needs_review: boolean;
  is_new: boolean;
  enrichment_status: string | null;
  enrichment_error: string | null;
  enriched_at: string | null;
  linked_at: string;
}

export interface DiscoveryRunSummary {
  id: number;
  run_name: string;
  target_city: string;
  selected_categories: string[];
  selected_sources: string[];
  options: {
    geographic_scope?: "city" | "wider";
    max_records_per_source?: number | null;
    enrich_websites?: boolean;
    [key: string]: unknown;
  };
  status: DiscoveryRunStatus;
  progress: DiscoveryRunProgress;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
  discovered_count: number;
  new_company_count: number;
  updated_company_count: number;
  duplicate_count: number;
  failed_count: number;
  ignored_count: number;
  error_summary: string | null;
  cancel_requested: boolean;
  can_retry: boolean;
  can_cancel: boolean;
}

export interface DiscoveryRunDetail extends DiscoveryRunSummary {
  steps: DiscoveryStepRead[];
  companies: DiscoveredCompanyRead[];
}

export interface DiscoveryRunCreatePayload {
  run_name: string;
  target_city?: string;
  categories: Array<"it" | "logistics">;
  selected_sources: string[];
  options: {
    geographic_scope: "city" | "wider";
    max_records_per_source?: number;
    enrich_websites?: boolean;
  };
}

export type WebsiteEnrichmentJobStatus = "pending" | "running" | "completed" | "failed" | "cancelled";

export type WebsiteEnrichmentContactOutcome = "added" | "upgraded" | "existing";

export interface WebsiteEnrichmentPageSummary {
  url: string;
  title: string | null;
  status_code: number;
  email_count: number;
  phone_count: number;
  social_count: number;
}

export interface WebsiteEnrichmentContactSummary {
  contact_type: ContactType;
  value: string;
  normalized_value: string;
  verification_status: VerificationStatus;
  source_url: string | null;
  outcome: WebsiteEnrichmentContactOutcome;
}

export interface WebsiteEnrichmentSummary {
  website_url: string | null;
  website_domain: string | null;
  pages_fetched: number;
  pages: WebsiteEnrichmentPageSummary[];
  identity_matched: boolean;
  identity_score: number;
  source_linked: boolean;
  company_fields_updated: string[];
  contacts_added: number;
  contacts_added_by_type: Record<string, number>;
  contacts_upgraded: number;
  contacts_unchanged: number;
  contacts_processed: number;
  contacts: WebsiteEnrichmentContactSummary[];
}

export interface WebsiteEnrichmentIdentityEvidence {
  matched: boolean;
  score: number;
  company_tokens?: string[];
  domain_tokens?: string[];
  title_match?: boolean;
  body_match_count?: number;
  required_body_matches?: number;
  domain_match?: boolean;
  registry_match?: boolean;
  matched_tokens?: string[];
  notes?: string[];
}

export interface WebsiteEnrichmentJob {
  id: number;
  company_id: number;
  requested_url: string | null;
  website_url: string | null;
  website_domain: string | null;
  status: WebsiteEnrichmentJobStatus;
  pages_fetched: number;
  identity_matched: boolean | null;
  identity_evidence: WebsiteEnrichmentIdentityEvidence | null;
  summary: WebsiteEnrichmentSummary | null;
  warnings: string[];
  error_code: string | null;
  error_message: string | null;
  origin: string;
  discovery_run_id: number | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

// --- Phase 6: imports -------------------------------------------------------

export type ImportMode = "create_or_merge" | "create_only";

export type ImportBatchStatus = "previewed" | "committed";

export type ImportRowAction = "create" | "update" | "skip" | "invalid" | "failed";

export interface ImportBatchSummary {
  id: number;
  filename: string;
  format: string;
  file_size: number;
  file_sha256: string;
  mode: ImportMode | string;
  status: ImportBatchStatus | string;
  row_count: number;
  create_count: number;
  update_count: number;
  skip_count: number;
  invalid_count: number;
  failed_count: number;
  duplicate_count: number;
  warning_count: number;
  error_message: string | null;
  committed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ImportBatchDetail extends ImportBatchSummary {
  columns: string[];
  mapping: Record<string, string | null>;
  preview: ImportPreview;
  result: ImportResult | null;
}

export interface ImportBatchUpdatePayload {
  mapping?: Record<string, string | null>;
  mode?: ImportMode;
}

export interface ImportFieldError {
  field: string;
  message: string;
}

export interface ImportDuplicateMatch {
  company_id: number | null;
  row_number: number | null;
  name: string;
  score: number;
  auto_merge: boolean;
  match_type: string;
  reasons: DuplicateReason[];
  source: string;
}

export interface ImportRowChange {
  field: string;
  old?: unknown;
  new?: unknown;
}

export interface ImportContactToAdd {
  contact_type: string;
  value: string;
  normalized_value: string;
}

export interface ImportRow {
  row_number: number;
  action: ImportRowAction | string;
  name: string | null;
  reason: string | null;
  matched_company_id: number | null;
  matched_company_name: string | null;
  match_type: string | null;
  duplicate_row_number: number | null;
  duplicate_matches: ImportDuplicateMatch[];
  errors: ImportFieldError[];
  warnings: string[];
  missing_fields: string[];
  changes: ImportRowChange[];
  contacts_to_add: ImportContactToAdd[];
  source_record_id: string | null;
  category: string | null;
  company_id?: number | null;
}

export interface ImportSummary {
  total_rows: number;
  create_count: number;
  update_count: number;
  skip_count: number;
  invalid_count: number;
  failed_count: number;
  duplicate_count: number;
  warning_count: number;
  missing_fields: Record<string, number>;
  rows_with_missing_fields: number;
}

export interface ImportPreview {
  mode: string;
  summary: ImportSummary;
  missing_fields: Record<string, number>;
  rows: ImportRow[];
  required_fields_unmapped: string[];
  unmapped_columns: string[];
  mapping_warnings: string[];
}

export interface ImportResult {
  committed_at: string;
  mode: string;
  summary: ImportSummary;
  missing_fields: Record<string, number>;
  rows: ImportRow[];
  created_company_ids: number[];
  updated_company_ids: number[];
}

export interface ImportRowIssue {
  row_number: number;
  action: string;
  name: string | null;
  reason: string | null;
  matched_company_id: number | null;
  errors: ImportFieldError[];
  warnings: string[];
  missing_fields: string[];
  raw: Record<string, unknown>;
}

export interface ImportErrorsResponse {
  batch_id: number;
  filename: string;
  status: string;
  include_warnings: boolean;
  total_rows: number;
  item_count: number;
  items: ImportRowIssue[];
}

// --- Phase 7: dashboard analytics -------------------------------------------

export interface CategoryCount {
  category: string;
  label: string;
  count: number;
}

export interface DistrictCount {
  district_id: number | null;
  name: string;
  count: number;
}

export interface ContactCompletenessItem {
  key: string;
  label: string;
  count: number;
  total: number;
  percentage: number;
}

export interface DashboardSummary {
  generated_at: string;
  total_companies: number;
  it_companies: number;
  logistics_companies: number;
  companies_with_email: number;
  companies_with_phone: number;
  companies_with_website: number;
  verified_companies: number;
  needs_review_companies: number;
  mapped_companies: number;
  high_quality_companies: number;
  medium_quality_companies: number;
  low_quality_companies: number;
  unassigned_companies: number;
  pending_duplicates: number;
  active_discovery_runs: number;
  import_batches_count: number;
  sources_count: number;
  companies_by_category: CategoryCount[];
  companies_by_district: DistrictCount[];
  contact_completeness: ContactCompletenessItem[];
  recent_companies: CompanySummary[];
}

export interface DiscoveryHistoryTotals {
  runs: number;
  completed: number;
  completed_with_errors: number;
  failed: number;
  cancelled: number;
  active: number;
  discovered: number;
  new_companies: number;
  updated_companies: number;
  duplicates: number;
  ignored: number;
  failed_items: number;
}

export interface DiscoveryTimelinePoint {
  date: string;
  runs: number;
  completed: number;
  completed_with_errors: number;
  failed: number;
  cancelled: number;
  active: number;
  discovered: number;
  new_companies: number;
  updated_companies: number;
  duplicates: number;
  ignored: number;
  failed_items: number;
}

export interface DiscoveryRecentRun {
  id: number;
  run_name: string;
  status: DiscoveryRunStatus;
  selected_sources: string[];
  selected_categories: string[];
  discovered_count: number;
  new_company_count: number;
  updated_company_count: number;
  duplicate_count: number;
  ignored_count: number;
  failed_count: number;
  error_summary: string | null;
  started_at: string | null;
  completed_at: string | null;
  created_at: string;
}

export interface DiscoveryHistory {
  generated_at: string;
  window_days: number;
  totals: DiscoveryHistoryTotals;
  timeline: DiscoveryTimelinePoint[];
  recent_runs: DiscoveryRecentRun[];
}
