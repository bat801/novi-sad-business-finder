import { useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  Download,
  ExternalLink,
  Facebook,
  GitMerge,
  Globe,
  Instagram,
  Link2,
  Linkedin,
  Mail,
  Pencil,
  Phone,
  Plus,
  ShieldCheck,
  Star,
  Trash2,
} from "lucide-react";
import { ApiError, apiFetch, getErrorMessage } from "@/lib/api";
import { invalidateCompanyQueries } from "@/lib/cache";
import { downloadCompaniesExport } from "@/lib/query";
import { DEFAULT_FILTERS } from "@/lib/query";
import {
  accuracyLabel,
  contactTypeLabel,
  discoveryStatusLabel,
  formatConfidence,
  formatCoordinates,
  formatDate,
  formatDateTime,
  formatHistoryValue,
  formatPercentScore,
  formatScore,
  humanizeFieldName,
  locationSourceLabel,
} from "@/lib/format";
import type { CompanyDetail, ContactRead, DuplicateCandidate } from "@/types";
import { Badge } from "@/components/ui/Badge";
import { Button, buttonClassName } from "@/components/ui/Button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/Card";
import {
  AccuracyBadge,
  CategoryBadge,
  ConfidenceBadge,
  DiscoveryStatusBadge,
  QualityBadge,
  ReliabilityBadge,
  SourceTypeBadge,
  VerificationBadge,
  qualityBarClass,
} from "@/components/StatusBadges";
import { Banner, EmptyState, ErrorBanner, ErrorState, LoadingState } from "@/components/States";
import { EditCompanyModal } from "@/components/modals/EditCompanyModal";
import { CompanyLocationCard } from "@/components/CompanyLocationCard";
import { VerifyCompanyModal } from "@/components/modals/VerifyCompanyModal";
import { ContactModal } from "@/components/modals/ContactModal";
import { WebsiteEnrichmentCard } from "@/components/WebsiteEnrichmentCard";

const HISTORY_PREVIEW_LIMIT = 12;

function DetailItem({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
        {label}
      </dt>
      <dd className="mt-1 break-words text-sm text-foreground">{children ?? "—"}</dd>
    </div>
  );
}

function ContactIcon({ type }: { type: string }) {
  const className = "h-4 w-4";
  switch (type) {
    case "email":
      return <Mail className={className} aria-hidden="true" />;
    case "phone":
      return <Phone className={className} aria-hidden="true" />;
    case "website":
      return <Globe className={className} aria-hidden="true" />;
    case "linkedin":
      return <Linkedin className={className} aria-hidden="true" />;
    case "facebook":
      return <Facebook className={className} aria-hidden="true" />;
    case "instagram":
      return <Instagram className={className} aria-hidden="true" />;
    default:
      return <Link2 className={className} aria-hidden="true" />;
  }
}

function contactHref(contact: ContactRead): string | undefined {
  if (contact.contact_type === "email") return `mailto:${contact.value}`;
  if (contact.contact_type === "phone") return `tel:${contact.value}`;
  if (contact.contact_type === "website") {
    return /^https?:\/\//i.test(contact.normalized_value)
      ? contact.normalized_value
      : contact.normalized_value;
  }
  if (/^https?:\/\//i.test(contact.value)) return contact.value;
  if (/^[a-z0-9.-]+\.[a-z]{2,}(\/|$)/i.test(contact.value)) {
    return `https://${contact.value}`;
  }
  return undefined;
}

export function CompanyDetailPage() {
  const params = useParams<{ companyId: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const companyId = Number(params.companyId);
  const validId = Number.isInteger(companyId) && companyId > 0;

  const [editOpen, setEditOpen] = useState(false);
  const [verifyOpen, setVerifyOpen] = useState(false);
  const [contactOpen, setContactOpen] = useState(false);
  const [editingContact, setEditingContact] = useState<ContactRead | null>(null);
  const [historyExpanded, setHistoryExpanded] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [contactError, setContactError] = useState<string | null>(null);
  const [duplicateError, setDuplicateError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);

  const companyQuery = useQuery({
    queryKey: ["company", companyId],
    queryFn: () => apiFetch<CompanyDetail>(`/companies/${companyId}`),
    enabled: validId,
  });

  const duplicatesQuery = useQuery({
    queryKey: ["duplicates", "pending", companyId],
    queryFn: () =>
      apiFetch<DuplicateCandidate[]>(`/duplicates?status=pending&company_id=${companyId}`),
    enabled: validId && companyQuery.isSuccess,
  });

  const deleteMutation = useMutation({
    mutationFn: () => apiFetch<void>(`/companies/${companyId}`, { method: "DELETE" }),
    onSuccess: () => {
      invalidateCompanyQueries(queryClient, companyId);
      navigate("/companies");
    },
    onError: (error) => setActionError(getErrorMessage(error)),
  });

  const contactMutation = useMutation({
    mutationFn: async (variables: { contactId: number; action: "primary" | "delete" }) => {
      if (variables.action === "primary") {
        await apiFetch<ContactRead>(`/contacts/${variables.contactId}`, {
          method: "PATCH",
          body: { is_primary: true },
        });
      } else {
        await apiFetch<void>(`/contacts/${variables.contactId}`, { method: "DELETE" });
      }
    },
    onSuccess: () => {
      setContactError(null);
      invalidateCompanyQueries(queryClient, companyId);
    },
    onError: (error) => setContactError(getErrorMessage(error)),
  });

  const duplicateMutation = useMutation({
    mutationFn: async (variables: {
      candidateId: number;
      action: "merge" | "dismiss";
    }) => {
      if (variables.action === "merge") {
        await apiFetch<CompanyDetail>(`/duplicates/${variables.candidateId}/merge`, {
          method: "POST",
          body: { primary_company_id: companyId },
        });
      } else {
        await apiFetch<DuplicateCandidate>(`/duplicates/${variables.candidateId}/dismiss`, {
          method: "POST",
          body: {},
        });
      }
    },
    onSuccess: () => {
      setDuplicateError(null);
      invalidateCompanyQueries(queryClient, companyId);
    },
    onError: (error) => setDuplicateError(getErrorMessage(error)),
  });

  if (!validId) {
    return (
      <NotFoundCard message="The company id in the address is not valid." />
    );
  }

  if (companyQuery.isPending) {
    return <LoadingState label="Loading company…" />;
  }

  if (companyQuery.isError) {
    if (companyQuery.error instanceof ApiError && companyQuery.error.status === 404) {
      return <NotFoundCard message={`Company #${companyId} was not found.`} />;
    }
    return (
      <ErrorState
        message={getErrorMessage(companyQuery.error)}
        onRetry={() => void companyQuery.refetch()}
      />
    );
  }

  const company = companyQuery.data;
  const isMerged = company.merged_into_id !== null;
  const pendingDuplicates = duplicatesQuery.data ?? [];
  const qualityComponents = company.data_quality_breakdown.components ?? [];
  const history = company.verification_history;
  const visibleHistory = historyExpanded ? history : history.slice(0, HISTORY_PREVIEW_LIMIT);
  const websiteHref = company.website;

  const openAddContact = () => {
    setContactError(null);
    setEditingContact(null);
    setContactOpen(true);
  };

  const openEditContact = (contact: ContactRead) => {
    setContactError(null);
    setEditingContact(contact);
    setContactOpen(true);
  };

  const handleDeleteCompany = () => {
    setActionError(null);
    const message = isMerged
      ? `Delete archived record "${company.name}"? This cannot be undone.`
      : `Delete "${company.name}" and all of its contacts? This cannot be undone.`;
    if (window.confirm(message)) {
      deleteMutation.mutate();
    }
  };

  const handleExport = async () => {
    setExporting(true);
    setActionError(null);
    try {
      await downloadCompaniesExport("csv", DEFAULT_FILTERS, [company.id]);
    } catch (error) {
      setActionError(getErrorMessage(error));
    } finally {
      setExporting(false);
    }
  };

  const handleMergeDuplicate = (candidate: DuplicateCandidate) => {
    const otherName =
      candidate.company_id === company.id ? candidate.candidate_company_name : candidate.company_name;
    setDuplicateError(null);
    if (
      window.confirm(
        `Merge "${otherName}" into "${company.name}"? Contacts and sources are consolidated and the other record is archived.`,
      )
    ) {
      duplicateMutation.mutate({ candidateId: candidate.id, action: "merge" });
    }
  };

  return (
    <div className="space-y-5">
      <div>
        <Link
          to="/companies"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to directory
        </Link>
      </div>

      {actionError && <ErrorBanner message={actionError} onDismiss={() => setActionError(null)} />}

      {isMerged && (
        <Banner
          tone="info"
          title="This record was merged into another company"
          action={
            <Link
              to={`/companies/${company.merged_into_id}`}
              className={buttonClassName({ variant: "outline", size: "sm" })}
            >
              Open canonical record #{company.merged_into_id}
            </Link>
          }
        >
          It is archived and hidden from the directory. The record is read-only; add contacts and
          edits to the canonical company instead.
        </Banner>
      )}

      {!isMerged && company.needs_review && (
        <Banner
          tone="warning"
          title="Flagged for manual review"
          action={
            <Button variant="outline" size="sm" onClick={() => setVerifyOpen(true)}>
              Resolve / change status
            </Button>
          }
        >
          {company.review_reason ??
            "Check the company details and confirm or update its verification status."}
        </Banner>
      )}

      <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5">
            <CategoryBadge category={company.category} label={company.category_label} />
            <VerificationBadge status={company.verification_status} />
            <QualityBadge score={company.data_quality_score} />
            {isMerged && <Badge tone="slate">Archived duplicate</Badge>}
          </div>
          <h1 className="mt-2 text-2xl font-semibold tracking-tight sm:text-3xl">{company.name}</h1>
          <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
            <span>Company #{company.id}</span>
            {websiteHref && (
              <a
                href={websiteHref}
                target="_blank"
                rel="noreferrer noopener"
                className="inline-flex items-center gap-1 text-primary hover:underline"
              >
                {company.website_domain ?? websiteHref}
                <ExternalLink className="h-3 w-3" />
              </a>
            )}
            <span>
              {company.city}
              {company.district_name ? ` · ${company.district_name}` : ""}
            </span>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {!isMerged && (
            <>
              <Button variant="outline" onClick={() => setEditOpen(true)}>
                <Pencil className="h-4 w-4" />
                Edit
              </Button>
              <Button variant="outline" onClick={() => setVerifyOpen(true)}>
                <ShieldCheck className="h-4 w-4" />
                Change status
              </Button>
            </>
          )}
          <Button variant="outline" onClick={() => void handleExport()} loading={exporting}>
            {!exporting && <Download className="h-4 w-4" />}
            Export CSV
          </Button>
          <Button
            variant="danger"
            onClick={handleDeleteCompany}
            loading={deleteMutation.isPending}
          >
            {!deleteMutation.isPending && <Trash2 className="h-4 w-4" />}
            Delete
          </Button>
        </div>
      </div>

      <div className="grid gap-5 xl:grid-cols-3">
        <div className="space-y-5 xl:col-span-2">
          <Card>
            <CardHeader>
              <CardTitle>Overview</CardTitle>
              <CardDescription>Company profile, classification and location.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div>
                <h3 className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
                  Description
                </h3>
                <p className="mt-1 whitespace-pre-line text-sm leading-6 text-foreground">
                  {company.description ?? (
                    <span className="text-muted-foreground">No description recorded.</span>
                  )}
                </p>
              </div>

              <dl className="grid gap-4 border-t border-border pt-4 sm:grid-cols-2 lg:grid-cols-3">
                <DetailItem label="Website">
                  {company.website ? (
                    <a
                      href={company.website}
                      target="_blank"
                      rel="noreferrer noopener"
                      className="inline-flex items-center gap-1 text-primary hover:underline"
                    >
                      {company.website}
                      <ExternalLink className="h-3 w-3 shrink-0" />
                    </a>
                  ) : (
                    "—"
                  )}
                </DetailItem>
                <DetailItem label="Address">{company.address ?? "—"}</DetailItem>
                <DetailItem label="City / District">
                  {company.city}
                  {company.district_name ? ` · ${company.district_name}` : " · No district assigned"}
                </DetailItem>
                <DetailItem label="Registration number">
                  {company.registration_number ?? "—"}
                </DetailItem>
                <DetailItem label="Tax number (PIB)">{company.tax_number ?? "—"}</DetailItem>
                <DetailItem label="Discovery status">
                  <DiscoveryStatusBadge status={company.discovery_status} />
                </DetailItem>
                <DetailItem label="Coordinates">
                  {company.latitude !== null && company.longitude !== null ? (
                    <span className="inline-flex flex-wrap items-center gap-2">
                      <span className="font-mono text-xs">
                        {formatCoordinates(company.latitude, company.longitude)}
                      </span>
                      <AccuracyBadge accuracy={company.location_accuracy} />
                    </span>
                  ) : (
                    <span className="text-muted-foreground">No coordinates</span>
                  )}
                </DetailItem>
                <DetailItem label="Location source">
                  {locationSourceLabel(company.location_source)}
                  {company.location_accuracy !== "unknown" && !company.location_source && (
                    <span className="text-muted-foreground"> {accuracyLabel(company.location_accuracy)}</span>
                  )}
                </DetailItem>
                <DetailItem label="Category classification">
                  <span className="flex flex-wrap items-center gap-1.5">
                    <CategoryBadge category={company.category} label={company.category_label} />
                    <ConfidenceBadge
                      label={company.confidence_label}
                      confidence={company.classification_confidence}
                    />
                  </span>
                  <span className="mt-1 block text-xs text-muted-foreground">
                    Source: {company.classification_source ?? "—"} · Confidence{" "}
                    {formatConfidence(company.classification_confidence)}
                  </span>
                </DetailItem>
                <DetailItem label="Last verified">{formatDateTime(company.last_verified_at)}</DetailItem>
                <DetailItem label="Last discovered">
                  {formatDateTime(company.last_discovered_at)}
                </DetailItem>
                <DetailItem label="Created">{formatDateTime(company.created_at)}</DetailItem>
                <DetailItem label="Updated">{formatDateTime(company.updated_at)}</DetailItem>
                <DetailItem label="Manual fields">
                  {company.manual_fields.length === 0 ? (
                    <span className="text-muted-foreground">None — all fields are auto-managed.</span>
                  ) : (
                    <span className="flex flex-wrap gap-1">
                      {company.manual_fields.map((field) => (
                        <Badge key={field} tone="indigo">
                          {field}
                        </Badge>
                      ))}
                    </span>
                  )}
                </DetailItem>
              </dl>

              {company.classification_signals.length > 0 && (
                <details className="rounded-lg border border-border bg-muted/30 px-3 py-2">
                  <summary className="cursor-pointer text-xs font-medium text-muted-foreground">
                    Classification signals ({company.classification_signals.length})
                  </summary>
                  <ul className="mt-2 space-y-1 text-xs text-muted-foreground">
                    {company.classification_signals.map((signal, index) => (
                      <li key={index} className="flex flex-wrap gap-x-2">
                        <span className="font-medium text-foreground">{signal.kind ?? "signal"}</span>
                        <span>{signal.source ?? ""}</span>
                        <span>{signal.value ?? ""}</span>
                        {signal.weight !== undefined && (
                          <span>weight {signal.weight}</span>
                        )}
                      </li>
                    ))}
                  </ul>
                </details>
              )}
            </CardContent>
          </Card>

          <CompanyLocationCard company={company} readOnly={isMerged} />

          {!isMerged && (
            <WebsiteEnrichmentCard companyId={company.id} companyWebsite={company.website} />
          )}

          <Card>
            <CardHeader className="flex-row items-start justify-between gap-3">
              <div>
                <CardTitle>Contacts ({company.contacts.length})</CardTitle>
                <CardDescription>
                  Emails, phones, websites and social profiles with status and provenance.
                </CardDescription>
              </div>
              {!isMerged && (
                <Button variant="outline" size="sm" onClick={openAddContact}>
                  <Plus className="h-3.5 w-3.5" />
                  Add contact
                </Button>
              )}
            </CardHeader>
            <CardContent>
              {contactError && (
                <div className="mb-3">
                  <ErrorBanner message={contactError} onDismiss={() => setContactError(null)} />
                </div>
              )}
              {company.contacts.length === 0 ? (
                <p className="rounded-lg border border-dashed border-border px-4 py-6 text-center text-sm text-muted-foreground">
                  No contacts recorded yet.
                </p>
              ) : (
                <ul className="divide-y divide-border">
                  {company.contacts.map((contact) => {
                    const href = contactHref(contact);
                    const busy = contactMutation.isPending;
                    return (
                      <li key={contact.id} className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-start sm:justify-between">
                        <div className="flex min-w-0 items-start gap-3">
                          <span className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground">
                            <ContactIcon type={contact.contact_type} />
                          </span>
                          <div className="min-w-0">
                            <div className="flex flex-wrap items-center gap-1.5">
                              {href ? (
                                <a
                                  href={href}
                                  target={contact.contact_type === "email" || contact.contact_type === "phone" ? undefined : "_blank"}
                                  rel="noreferrer noopener"
                                  className="break-all text-sm font-medium text-primary hover:underline"
                                >
                                  {contact.value}
                                </a>
                              ) : (
                                <span className="break-all text-sm font-medium">{contact.value}</span>
                              )}
                              {contact.is_primary && (
                                <Badge tone="indigo">
                                  <Star className="h-3 w-3" />
                                  Primary
                                </Badge>
                              )}
                              <VerificationBadge status={contact.verification_status} />
                            </div>
                            <p className="mt-1 text-xs text-muted-foreground">
                              {contactTypeLabel(contact.contact_type)} · normalised{" "}
                              <span className="font-mono">{contact.normalized_value}</span>
                            </p>
                            <p className="mt-0.5 text-[11px] text-muted-foreground">
                              Source: {contact.source_name ?? "Unknown"}
                              {contact.source_url && (
                                <>
                                  {" · "}
                                  <a
                                    href={contact.source_url}
                                    target="_blank"
                                    rel="noreferrer noopener"
                                    className="inline-flex items-center gap-0.5 text-primary hover:underline"
                                  >
                                    reference
                                    <ExternalLink className="h-2.5 w-2.5" />
                                  </a>
                                </>
                              )}
                              {" · "}Collected {formatDate(contact.collected_at)}
                              {contact.last_verified_at
                                ? ` · Last checked ${formatDate(contact.last_verified_at)}`
                                : ""}
                            </p>
                          </div>
                        </div>

                        {!isMerged && (
                          <div className="flex shrink-0 flex-wrap items-center gap-1 sm:justify-end">
                            {!contact.is_primary && contact.verification_status !== "invalid" && (
                              <Button
                                variant="ghost"
                                size="sm"
                                disabled={busy}
                                onClick={() =>
                                  contactMutation.mutate({
                                    contactId: contact.id,
                                    action: "primary",
                                  })
                                }
                              >
                                <Star className="h-3.5 w-3.5" />
                                Make primary
                              </Button>
                            )}
                            <Button
                              variant="ghost"
                              size="sm"
                              disabled={busy}
                              onClick={() => openEditContact(contact)}
                            >
                              <Pencil className="h-3.5 w-3.5" />
                              Edit
                            </Button>
                            <Button
                              variant="ghost"
                              size="icon"
                              disabled={busy}
                              aria-label={`Delete ${contact.contact_type} ${contact.value}`}
                              title="Delete contact"
                              className="text-rose-600 hover:bg-rose-50 hover:text-rose-700"
                              onClick={() => {
                                if (window.confirm(`Delete ${contact.contact_type} "${contact.value}"?`)) {
                                  contactMutation.mutate({ contactId: contact.id, action: "delete" });
                                }
                              }}
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </Button>
                          </div>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Verification history ({history.length})</CardTitle>
              <CardDescription>
                Audit trail of manual edits, status changes, contact updates and merges (UTC).
              </CardDescription>
            </CardHeader>
            <CardContent>
              {history.length === 0 ? (
                <p className="rounded-lg border border-dashed border-border px-4 py-6 text-center text-sm text-muted-foreground">
                  No history entries recorded yet.
                </p>
              ) : (
                <>
                  <ol className="relative space-y-4 border-l border-border pl-4">
                    {visibleHistory.map((entry) => (
                      <li key={entry.id} className="relative">
                        <span className="absolute -left-[21px] top-1 h-2.5 w-2.5 rounded-full border-2 border-card bg-primary" />
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-sm font-medium">
                            {humanizeFieldName(entry.field_name)}
                          </span>
                          {entry.verification_status && (
                            <VerificationBadge status={entry.verification_status} />
                          )}
                          <span className="text-[11px] text-muted-foreground">
                            {formatDateTime(entry.checked_at)}
                          </span>
                          <Badge tone="slate">{entry.verification_source}</Badge>
                        </div>
                        <p className="mt-1 break-words text-xs text-muted-foreground">
                          <span>{formatHistoryValue(entry.field_name, entry.old_value)}</span>
                          <span className="mx-1.5 text-foreground">→</span>
                          <span className="font-medium text-foreground">
                            {formatHistoryValue(entry.field_name, entry.new_value)}
                          </span>
                        </p>
                        {entry.note && (
                          <p className="mt-1 text-xs italic text-muted-foreground">{entry.note}</p>
                        )}
                      </li>
                    ))}
                  </ol>
                  {history.length > HISTORY_PREVIEW_LIMIT && (
                    <Button
                      variant="ghost"
                      size="sm"
                      className="mt-3"
                      onClick={() => setHistoryExpanded((value) => !value)}
                    >
                      {historyExpanded
                        ? "Show fewer entries"
                        : `Show all ${history.length} entries`}
                    </Button>
                  )}
                </>
              )}
            </CardContent>
          </Card>
        </div>

        <div className="space-y-5">
          <Card>
            <CardHeader>
              <CardTitle>Quality score</CardTitle>
              <CardDescription>Completeness heuristic, not proof of verified contacts.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="flex items-end gap-2">
                <span className="text-4xl font-semibold tabular-nums tracking-tight">
                  {formatScore(company.data_quality_score)}
                </span>
                <span className="pb-1 text-sm text-muted-foreground">/ 100</span>
                <span className="ml-auto pb-1">
                  <QualityBadge score={company.data_quality_score} />
                </span>
              </div>
              <div className="h-2 overflow-hidden rounded-full bg-muted">
                <div
                  className={`h-full rounded-full ${qualityBarClass(company.data_quality_score)}`}
                  style={{ width: `${Math.max(0, Math.min(100, company.data_quality_score))}%` }}
                />
              </div>

              {qualityComponents.length > 0 ? (
                <ul className="space-y-3">
                  {qualityComponents.map((component) => {
                    const percent =
                      component.max > 0 ? Math.round((component.earned / component.max) * 100) : 0;
                    return (
                      <li key={component.key}>
                        <div className="flex items-baseline justify-between gap-2 text-xs">
                          <span className="font-medium text-foreground">{component.label}</span>
                          <span className="tabular-nums text-muted-foreground">
                            {formatScore(component.earned)} / {formatScore(component.max)}
                          </span>
                        </div>
                        <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-muted">
                          <div
                            className={`h-full rounded-full ${component.earned > 0 ? "bg-primary/80" : "bg-transparent"}`}
                            style={{ width: `${percent}%` }}
                          />
                        </div>
                        <p className="mt-0.5 text-[11px] text-muted-foreground">{component.detail}</p>
                      </li>
                    );
                  })}
                </ul>
              ) : (
                <p className="text-xs text-muted-foreground">Score details are not available.</p>
              )}

              <p className="border-t border-border pt-3 text-[11px] leading-4 text-muted-foreground">
                {company.data_quality_breakdown.note ??
                  "The score reflects how complete the record is. It does not prove that the company or its contacts were independently verified."}
              </p>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Duplicate matches</CardTitle>
              <CardDescription>Pending pairs involving this company.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              {duplicateError && (
                <ErrorBanner message={duplicateError} onDismiss={() => setDuplicateError(null)} />
              )}
              {duplicatesQuery.isPending ? (
                <p className="text-xs text-muted-foreground">Checking duplicate candidates…</p>
              ) : duplicatesQuery.isError ? (
                <p className="text-xs text-rose-600">
                  {getErrorMessage(duplicatesQuery.error)}
                </p>
              ) : pendingDuplicates.length === 0 ? (
                <p className="text-xs text-muted-foreground">
                  No pending duplicate candidates for this company.
                </p>
              ) : (
                pendingDuplicates.map((candidate) => {
                  const otherId =
                    candidate.company_id === company.id
                      ? candidate.candidate_company_id
                      : candidate.company_id;
                  const otherName =
                    candidate.company_id === company.id
                      ? candidate.candidate_company_name
                      : candidate.company_name;
                  const busy = duplicateMutation.isPending;
                  return (
                    <div
                      key={candidate.id}
                      className="rounded-lg border border-border bg-muted/30 p-3"
                    >
                      <div className="flex flex-wrap items-center gap-2">
                        <Badge tone="amber">
                          Match {formatPercentScore(candidate.score)}
                        </Badge>
                        <span className="text-xs text-muted-foreground">
                          candidate #{candidate.id}
                        </span>
                      </div>
                      <p className="mt-2 text-sm">
                        Possible duplicate of{" "}
                        <Link
                          to={`/companies/${otherId}`}
                          className="font-medium text-primary hover:underline"
                        >
                          {otherName}
                        </Link>
                      </p>
                      {candidate.reasons.length > 0 && (
                        <ul className="mt-1.5 list-disc space-y-0.5 pl-4 text-[11px] text-muted-foreground">
                          {candidate.reasons.map((reason, index) => (
                            <li key={index}>
                              {humanizeFieldName(reason.type.replace(/-/g, "_"))}: {reason.detail}
                            </li>
                          ))}
                        </ul>
                      )}
                      {!isMerged && (
                        <div className="mt-3 flex flex-wrap gap-2">
                          <Button
                            variant="outline"
                            size="sm"
                            disabled={busy}
                            onClick={() => handleMergeDuplicate(candidate)}
                          >
                            <GitMerge className="h-3.5 w-3.5" />
                            Merge other into this
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={busy}
                            onClick={() => {
                              setDuplicateError(null);
                              duplicateMutation.mutate({
                                candidateId: candidate.id,
                                action: "dismiss",
                              });
                            }}
                          >
                            Not a duplicate
                          </Button>
                        </div>
                      )}
                    </div>
                  );
                })
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Sources ({company.sources.length})</CardTitle>
              <CardDescription>Where this record and its contacts came from.</CardDescription>
            </CardHeader>
            <CardContent>
              {company.sources.length === 0 ? (
                <p className="text-xs text-muted-foreground">No source attribution recorded.</p>
              ) : (
                <ul className="space-y-3">
                  {company.sources.map((link) => (
                    <li
                      key={link.id}
                      className="rounded-lg border border-border bg-muted/20 p-3 text-xs"
                    >
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-sm font-medium text-foreground">
                          {link.source_name ?? "Unknown source"}
                        </span>
                        <SourceTypeBadge type={link.source_type} />
                        <ReliabilityBadge level={link.source_reliability} />
                      </div>
                      {link.source_record_id && (
                        <p className="mt-1 text-muted-foreground">
                          Record id: <span className="font-mono">{link.source_record_id}</span>
                        </p>
                      )}
                      {link.source_url && (
                        <a
                          href={link.source_url}
                          target="_blank"
                          rel="noreferrer noopener"
                          className="mt-1 inline-flex items-center gap-1 break-all text-primary hover:underline"
                        >
                          {link.source_url}
                          <ExternalLink className="h-3 w-3 shrink-0" />
                        </a>
                      )}
                      <p className="mt-1 text-[11px] text-muted-foreground">
                        Collected {formatDate(link.collected_at)} · Last seen{" "}
                        {formatDate(link.last_seen_at)}
                      </p>
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </div>
      </div>

      {!isMerged && (
        <>
          <EditCompanyModal open={editOpen} onClose={() => setEditOpen(false)} company={company} />
          <VerifyCompanyModal
            open={verifyOpen}
            onClose={() => setVerifyOpen(false)}
            company={company}
          />
          <ContactModal
            open={contactOpen}
            onClose={() => {
              setContactOpen(false);
              setEditingContact(null);
            }}
            companyId={company.id}
            contact={editingContact}
          />
        </>
      )}
    </div>
  );
}

function NotFoundCard({ message }: { message: string }) {
  return (
    <div className="mx-auto max-w-lg space-y-4 py-10">
      <EmptyState
        icon={<AlertTriangle className="h-5 w-5" />}
        title="Company not found"
        description={message}
        action={
          <Link to="/companies" className={buttonClassName({ variant: "primary" })}>
            <ArrowLeft className="h-4 w-4" />
            Back to directory
          </Link>
        }
      />
    </div>
  );
}
