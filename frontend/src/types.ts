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
