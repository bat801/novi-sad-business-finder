import { useEffect, useRef, useState, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ExternalLink, Globe, Info, Loader2 } from "lucide-react";
import { apiFetch, getErrorMessage } from "@/lib/api";
import { invalidateCompanyQueries } from "@/lib/cache";
import {
  contactTypeLabel,
  enrichmentOutcomeLabel,
  formatDateTime,
  formatPercentScore,
  humanizeFieldName,
} from "@/lib/format";
import type { WebsiteEnrichmentJob, WebsiteEnrichmentSummary } from "@/types";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { Field, TextInput } from "@/components/ui/Form";
import {
  EnrichmentJobStatusBadge,
  VerificationBadge,
} from "@/components/StatusBadges";
import { ErrorBanner } from "@/components/States";

const JOB_POLL_INTERVAL_MS = 2000;

function isActiveJob(job: WebsiteEnrichmentJob): boolean {
  return job.status === "pending" || job.status === "running";
}

function contactOutcomeTone(outcome: string): "emerald" | "teal" | "slate" {
  if (outcome === "added") return "emerald";
  if (outcome === "upgraded") return "teal";
  return "slate";
}

function EnrichmentSummaryView({ summary }: { summary: WebsiteEnrichmentSummary }) {
  const addedTypes = Object.entries(summary.contacts_added_by_type ?? {})
    .filter(([, count]) => count > 0)
    .map(([type, count]) => `${count} ${contactTypeLabel(type)}`)
    .join(", ");

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        {summary.identity_matched ? (
          <Badge tone="emerald">Identity matched</Badge>
        ) : (
          <Badge tone="amber">Identity not confirmed</Badge>
        )}
        <span className="text-muted-foreground">
          Identity score {formatPercentScore(summary.identity_score)}
        </span>
        {summary.source_linked && <Badge tone="teal">Website source linked</Badge>}
        <span className="text-muted-foreground">
          {summary.pages_fetched} {summary.pages_fetched === 1 ? "page" : "pages"} scanned
        </span>
      </div>

      {!summary.identity_matched && (
        <p className="rounded-md border border-amber-200 bg-amber-50/70 px-2.5 py-1.5 text-xs text-amber-900">
          This website did not clearly match the company. Company fields were not changed and
          extracted contacts were marked for manual review.
        </p>
      )}

      <div className="flex flex-wrap gap-2 text-xs">
        <Badge tone={summary.contacts_added > 0 ? "emerald" : "slate"}>
          {summary.contacts_added} added
        </Badge>
        <Badge tone={summary.contacts_upgraded > 0 ? "teal" : "slate"}>
          {summary.contacts_upgraded} upgraded
        </Badge>
        <Badge tone="slate">{summary.contacts_unchanged} unchanged</Badge>
      </div>
      {addedTypes && (
        <p className="text-xs text-muted-foreground">New contacts: {addedTypes}</p>
      )}

      {summary.company_fields_updated.length > 0 && (
        <p className="text-xs text-muted-foreground">
          Company fields updated:{" "}
          {summary.company_fields_updated.map((field) => humanizeFieldName(field)).join(", ")}
        </p>
      )}

      {summary.contacts.length > 0 && (
        <ul className="space-y-1.5">
          {summary.contacts.map((contact, index) => (
            <li
              key={`${contact.contact_type}-${contact.normalized_value}-${index}`}
              className="flex flex-wrap items-center gap-1.5 text-xs"
            >
              <span className="font-medium text-foreground">
                {contactTypeLabel(contact.contact_type)}
              </span>
              <span className="break-all text-muted-foreground">{contact.value}</span>
              <Badge tone={contactOutcomeTone(contact.outcome)}>
                {enrichmentOutcomeLabel(contact.outcome)}
              </Badge>
              <VerificationBadge status={contact.verification_status} />
              {contact.source_url && (
                <a
                  href={contact.source_url}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="inline-flex items-center gap-0.5 text-primary hover:underline"
                >
                  source
                  <ExternalLink className="h-2.5 w-2.5" />
                </a>
              )}
            </li>
          ))}
        </ul>
      )}

      {summary.pages.length > 0 && (
        <details className="text-xs text-muted-foreground">
          <summary className="cursor-pointer select-none font-medium text-foreground">
            Pages scanned ({summary.pages.length})
          </summary>
          <ul className="mt-1.5 space-y-1">
            {summary.pages.map((page) => (
              <li key={page.url} className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                <a
                  href={page.url}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="inline-flex items-center gap-0.5 break-all text-primary hover:underline"
                >
                  {page.url}
                  <ExternalLink className="h-2.5 w-2.5 shrink-0" />
                </a>
                <span>HTTP {page.status_code}</span>
                <span>
                  {page.email_count} email · {page.phone_count} phone · {page.social_count} social
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

function JobResult({ job }: { job: WebsiteEnrichmentJob }) {
  const active = isActiveJob(job);
  const notes = job.identity_evidence?.notes ?? [];

  return (
    <div className="space-y-3 rounded-lg border border-border bg-muted/20 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <EnrichmentJobStatusBadge status={job.status} />
        <span className="text-xs font-medium text-foreground">
          {job.website_domain ?? job.website_url ?? "Unknown website"}
        </span>
        {job.origin === "discovery" && (
          <Badge tone="indigo">
            Discovery{job.discovery_run_id !== null ? ` run #${job.discovery_run_id}` : ""}
          </Badge>
        )}
        <span className="ml-auto text-[11px] text-muted-foreground">
          Job #{job.id} · {formatDateTime(job.started_at ?? job.created_at)}
        </span>
      </div>

      {job.website_url && (
        <a
          href={job.website_url}
          target="_blank"
          rel="noreferrer noopener"
          className="inline-flex items-center gap-1 break-all text-xs text-primary hover:underline"
        >
          {job.website_url}
          <ExternalLink className="h-3 w-3 shrink-0" />
        </a>
      )}

      {active && (
        <p className="flex items-center gap-2 text-xs text-muted-foreground" role="status">
          <Loader2 className="h-3.5 w-3.5 animate-spin text-primary" aria-hidden="true" />
          {job.status === "pending"
            ? "Queued; waiting for a worker to crawl the website."
            : "Crawling the official website and extracting contacts…"}
        </p>
      )}

      {job.status === "failed" && (
        <div className="flex items-start gap-2 rounded-md border border-rose-200 bg-rose-50/70 px-2.5 py-2 text-xs text-rose-900">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
          <div className="min-w-0">
            <p className="font-medium">{job.error_message ?? "Website scan failed."}</p>
            {job.error_code && (
              <p className="mt-0.5 font-mono text-[11px] text-rose-700">{job.error_code}</p>
            )}
          </div>
        </div>
      )}

      {job.status === "cancelled" && (
        <p className="rounded-md border border-border bg-card px-2.5 py-2 text-xs text-muted-foreground">
          {job.error_message ?? "Website scan was cancelled."}
        </p>
      )}

      {job.status === "completed" && job.summary && (
        <EnrichmentSummaryView summary={job.summary} />
      )}

      {job.warnings.length > 0 && (
        <div className="rounded-md border border-amber-200 bg-amber-50/70 px-2.5 py-2 text-xs text-amber-900">
          <p className="flex items-center gap-1.5 font-medium">
            <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
            Warnings
          </p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">
            {job.warnings.map((warning, index) => (
              <li key={`${index}-${warning}`}>{warning}</li>
            ))}
          </ul>
        </div>
      )}

      {notes.length > 0 && (
        <details className="text-xs text-muted-foreground">
          <summary className="cursor-pointer select-none font-medium text-foreground">
            Identity check details
          </summary>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">
            {notes.map((note, index) => (
              <li key={`${index}-${note}`}>{note}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

export function WebsiteEnrichmentCard({
  companyId,
  companyWebsite,
}: {
  companyId: number;
  companyWebsite: string | null;
}) {
  const queryClient = useQueryClient();
  const [websiteUrl, setWebsiteUrl] = useState("");
  const [mutationError, setMutationError] = useState<string | null>(null);
  const trackedActiveId = useRef<number | null>(null);
  const jobsKey = ["company", companyId, "website-enrichment"] as const;

  const jobsQuery = useQuery({
    queryKey: jobsKey,
    queryFn: () => apiFetch<WebsiteEnrichmentJob[]>(`/companies/${companyId}/website-enrichment`),
    refetchInterval: (query) => {
      const data = query.state.data;
      return data?.some(isActiveJob) ? JOB_POLL_INTERVAL_MS : false;
    },
  });

  const jobs = jobsQuery.data ?? [];
  const activeJob = jobs.find(isActiveJob);

  useEffect(() => {
    if (activeJob) {
      trackedActiveId.current = activeJob.id;
      return;
    }
    if (trackedActiveId.current !== null) {
      trackedActiveId.current = null;
      invalidateCompanyQueries(queryClient, companyId);
    }
  }, [activeJob, companyId, queryClient]);

  const mutation = useMutation({
    mutationFn: (value: string) => {
      const trimmed = value.trim();
      return apiFetch<WebsiteEnrichmentJob>(`/companies/${companyId}/website-enrichment`, {
        method: "POST",
        body: trimmed ? { website_url: trimmed } : {},
      });
    },
    onSuccess: (job) => {
      setMutationError(null);
      setWebsiteUrl("");
      queryClient.setQueryData<WebsiteEnrichmentJob[]>(jobsKey, (current) => [
        job,
        ...(current ?? []).filter((item) => item.id !== job.id),
      ]);
      if (isActiveJob(job)) {
        trackedActiveId.current = job.id;
      } else {
        invalidateCompanyQueries(queryClient, companyId);
      }
    },
    onError: (error) => {
      setMutationError(getErrorMessage(error));
      void queryClient.invalidateQueries({ queryKey: jobsKey });
    },
  });

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setMutationError(null);
    mutation.mutate(websiteUrl);
  };

  const busy = mutation.isPending || activeJob !== undefined;
  const latestJob = jobs[0] ?? null;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Globe className="h-4 w-4 text-muted-foreground" />
          Website contact scan
        </CardTitle>
        <CardDescription>
          Crawl the company&apos;s own public website for emails, phone numbers and social profiles.
          Extracted contacts are never treated as verified automatically; review anything marked
          Needs review.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <form
          onSubmit={handleSubmit}
          className="flex flex-col gap-3 sm:flex-row sm:items-start"
          noValidate
        >
          <Field
            label="Website URL (optional)"
            htmlFor="website-enrichment-url"
            hint={
              companyWebsite
                ? `Leave blank to scan the stored website (${companyWebsite}).`
                : "No website is stored yet. Enter the company's official website to scan it."
            }
            className="min-w-0 flex-1"
          >
            <TextInput
              id="website-enrichment-url"
              type="url"
              value={websiteUrl}
              maxLength={1000}
              onChange={(event) => setWebsiteUrl(event.target.value)}
              placeholder={companyWebsite ?? "https://example.com"}
              disabled={busy}
            />
          </Field>
          <Button
            type="submit"
            variant="primary"
            loading={mutation.isPending}
            disabled={busy}
            className="sm:mt-6"
          >
            {!mutation.isPending && !activeJob && <Globe className="h-4 w-4" />}
            {activeJob ? "Scanning…" : "Scan website"}
          </Button>
        </form>

        {mutationError && (
          <ErrorBanner
            title="Website scan could not start"
            message={mutationError}
            onDismiss={() => setMutationError(null)}
          />
        )}

        <p className="flex items-start gap-1.5 text-[11px] leading-4 text-muted-foreground">
          <Info className="mt-0.5 h-3 w-3 shrink-0" />
          Only the company&apos;s own public website is crawled, respecting robots.txt and safe
          public-URL checks. Source URLs are recorded for every extracted contact. No emails are
          sent and no contact is marked verified by this scan.
        </p>

        {jobsQuery.isPending ? (
          <p className="text-xs text-muted-foreground" role="status">
            Checking previous website scans…
          </p>
        ) : jobsQuery.isError ? (
          <ErrorBanner
            title="Could not load website scans"
            message={getErrorMessage(jobsQuery.error)}
            onDismiss={() => void jobsQuery.refetch()}
          />
        ) : latestJob ? (
          <JobResult job={latestJob} />
        ) : (
          <p className="rounded-lg border border-dashed border-border px-4 py-5 text-center text-xs text-muted-foreground">
            No website scan has been run for this company yet.
          </p>
        )}

        {jobs.length > 1 && (
          <details className="rounded-lg border border-border bg-muted/20 px-3 py-2 text-xs">
            <summary className="cursor-pointer select-none font-medium text-foreground">
              Scan history ({jobs.length})
            </summary>
            <ul className="mt-2 space-y-2">
              {jobs.map((job) => (
                <li
                  key={job.id}
                  className="flex flex-wrap items-center gap-1.5 border-t border-border/70 pt-2 first:border-t-0 first:pt-0"
                >
                  <span className="font-medium text-foreground">#{job.id}</span>
                  <EnrichmentJobStatusBadge status={job.status} />
                  <span className="text-muted-foreground">
                    {job.website_domain ?? job.website_url ?? "Unknown website"}
                  </span>
                  <span className="text-muted-foreground">
                    {job.pages_fetched} {job.pages_fetched === 1 ? "page" : "pages"}
                  </span>
                  <span className="ml-auto text-muted-foreground">
                    {formatDateTime(job.completed_at ?? job.created_at)}
                  </span>
                  {job.error_message && (
                    <span className="w-full break-words text-rose-700">{job.error_message}</span>
                  )}
                </li>
              ))}
            </ul>
          </details>
        )}
      </CardContent>
    </Card>
  );
}
