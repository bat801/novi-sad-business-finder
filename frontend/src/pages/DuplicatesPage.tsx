import { useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Check, GitMerge, X } from "lucide-react";
import { apiFetch, getErrorMessage } from "@/lib/api";
import { invalidateCompanyQueries } from "@/lib/cache";
import { formatDateTime, formatPercentScore } from "@/lib/format";
import type { CompanyDetail, DuplicateCandidate } from "@/types";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { CategoryBadge } from "@/components/StatusBadges";
import { Banner, EmptyState, ErrorBanner, ErrorState, LoadingState } from "@/components/States";

type StatusFilter = "pending" | "merged" | "dismissed" | "all";

const STATUS_TABS: Array<{ value: StatusFilter; label: string }> = [
  { value: "pending", label: "Pending review" },
  { value: "merged", label: "Merged" },
  { value: "dismissed", label: "Dismissed" },
  { value: "all", label: "All" },
];

const STATUS_TONE: Record<string, BadgeTone> = {
  pending: "amber",
  merged: "emerald",
  dismissed: "slate",
};

interface ResolutionVariables {
  candidateId: number;
  action: "merge" | "dismiss";
  primaryCompanyId?: number;
}

function CompanySide({ candidate, side }: { candidate: DuplicateCandidate; side: "left" | "right" }) {
  const id = side === "left" ? candidate.company_id : candidate.candidate_company_id;
  const name = side === "left" ? candidate.company_name : candidate.candidate_company_name;
  const category = side === "left" ? candidate.company_category : candidate.candidate_company_category;
  return (
    <div className="flex-1 rounded-lg border border-border bg-card p-3">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground">
        {side === "left" ? "Record A" : "Record B"} · #{id}
      </p>
      <Link
        to={`/companies/${id}`}
        className="mt-1 block break-words text-sm font-semibold text-primary hover:underline"
      >
        {name}
      </Link>
      <div className="mt-2">
        <CategoryBadge category={category} />
      </div>
    </div>
  );
}

export function DuplicatesPage() {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<StatusFilter>("pending");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const duplicatesQuery = useQuery({
    queryKey: ["duplicates", status],
    queryFn: () => apiFetch<DuplicateCandidate[]>(`/duplicates?status=${status}`),
  });

  const mutation = useMutation({
    mutationFn: async (variables: ResolutionVariables) => {
      if (variables.action === "merge") {
        return apiFetch<CompanyDetail>(`/duplicates/${variables.candidateId}/merge`, {
          method: "POST",
          body: { primary_company_id: variables.primaryCompanyId },
        });
      }
      return apiFetch<DuplicateCandidate>(`/duplicates/${variables.candidateId}/dismiss`, {
        method: "POST",
        body: {},
      });
    },
    onSuccess: (_data, variables) => {
      setErrorMessage(null);
      setNotice(
        variables.action === "merge"
          ? "Duplicate merged. The kept company now holds the combined contacts, sources and fields."
          : "Pair dismissed as not a duplicate. Both records remain active.",
      );
      invalidateCompanyQueries(queryClient);
    },
    onError: (error) => {
      setNotice(null);
      setErrorMessage(getErrorMessage(error));
    },
  });

  const handleMerge = (candidate: DuplicateCandidate, primaryCompanyId: number) => {
    const keptName =
      primaryCompanyId === candidate.company_id
        ? candidate.company_name
        : candidate.candidate_company_name;
    const otherName =
      primaryCompanyId === candidate.company_id
        ? candidate.candidate_company_name
        : candidate.company_name;
    setNotice(null);
    setErrorMessage(null);
    if (
      window.confirm(
        `Keep "${keptName}" and merge "${otherName}" into it? The other record is archived and hidden from the directory.`,
      )
    ) {
      mutation.mutate({ candidateId: candidate.id, action: "merge", primaryCompanyId });
    }
  };

  const handleDismiss = (candidate: DuplicateCandidate) => {
    setNotice(null);
    setErrorMessage(null);
    mutation.mutate({ candidateId: candidate.id, action: "dismiss" });
  };

  const changeTab = (next: StatusFilter) => {
    setStatus(next);
    setNotice(null);
    setErrorMessage(null);
  };

  const items = duplicatesQuery.data ?? [];

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Duplicates</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          Review possible duplicate companies flagged by exact names, shared registration numbers,
          domains or contact details, then merge or dismiss each pair.
        </p>
      </div>

      <Banner tone="info" title="How merging works">
        Choose which record to keep. Contacts, sources and missing fields from the other record are
        merged into it, the other record is archived and hidden from the directory, and the change
        is recorded in the verification history. The match score is a heuristic signal, not proof.
      </Banner>

      <div className="flex flex-wrap items-center gap-2" role="tablist" aria-label="Duplicate status">
        {STATUS_TABS.map((tab) => {
          const active = status === tab.value;
          return (
            <button
              key={tab.value}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => changeTab(tab.value)}
              className={
                active
                  ? "rounded-lg border border-primary/30 bg-accent px-3.5 py-2 text-sm font-medium text-accent-foreground shadow-sm"
                  : "rounded-lg border border-border bg-card px-3.5 py-2 text-sm font-medium text-muted-foreground transition hover:bg-muted hover:text-foreground"
              }
            >
              {tab.label}
            </button>
          );
        })}
      </div>

      {notice && (
        <Banner tone="success" onDismiss={() => setNotice(null)}>
          <span className="inline-flex items-center gap-2">
            <Check className="h-4 w-4" />
            {notice}
          </span>
        </Banner>
      )}
      {errorMessage && <ErrorBanner message={errorMessage} onDismiss={() => setErrorMessage(null)} />}

      {duplicatesQuery.isPending ? (
        <LoadingState label="Loading duplicate candidates…" />
      ) : duplicatesQuery.isError ? (
        <ErrorState
          message={getErrorMessage(duplicatesQuery.error)}
          onRetry={() => void duplicatesQuery.refetch()}
        />
      ) : items.length === 0 ? (
        <EmptyState
          icon={<GitMerge className="h-5 w-5" />}
          title={
            status === "pending"
              ? "No duplicates waiting for review"
              : `No ${status === "all" ? "" : `${status} `}duplicate candidates`
          }
          description={
            status === "pending"
              ? "When a new company looks like an existing record (for example the same name or website domain), the pair appears here for a merge decision."
              : "Try another tab to see previously resolved pairs."
          }
        />
      ) : (
        <div className="space-y-4">
          {items.map((candidate) => {
            const isPending = candidate.status === "pending";
            const busy = mutation.isPending;
            return (
              <Card key={candidate.id} className="p-4">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={STATUS_TONE[candidate.status] ?? "slate"}>{candidate.status}</Badge>
                  <Badge tone={candidate.score >= 0.75 ? "rose" : "amber"}>
                    Match score {formatPercentScore(candidate.score)}
                  </Badge>
                  <span className="text-xs text-muted-foreground">Pair #{candidate.id}</span>
                  <span className="text-xs text-muted-foreground">
                    Flagged {formatDateTime(candidate.created_at)}
                  </span>
                  {candidate.resolved_at && (
                    <span className="text-xs text-muted-foreground">
                      · Resolved {formatDateTime(candidate.resolved_at)}
                    </span>
                  )}
                </div>

                <div className="mt-3 flex flex-col items-stretch gap-2 sm:flex-row sm:items-stretch">
                  <CompanySide candidate={candidate} side="left" />
                  <div className="flex items-center justify-center px-1 text-muted-foreground">
                    <ArrowRight className="h-4 w-4 rotate-90 sm:rotate-0" aria-hidden="true" />
                  </div>
                  <CompanySide candidate={candidate} side="right" />
                </div>

                {candidate.reasons.length > 0 && (
                  <ul className="mt-3 flex flex-wrap gap-1.5">
                    {candidate.reasons.map((reason, index) => (
                      <li
                        key={`${reason.type}-${index}`}
                        className="rounded-md border border-border bg-muted/50 px-2 py-1 text-[11px] text-muted-foreground"
                        title={`Weight ${reason.weight}`}
                      >
                        <span className="font-medium text-foreground">
                          {reason.type.replace(/_/g, " ")}
                        </span>
                        : {reason.detail}
                      </li>
                    ))}
                  </ul>
                )}

                {isPending && (
                  <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-border pt-3">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={busy}
                      onClick={() => handleMerge(candidate, candidate.company_id)}
                    >
                      <GitMerge className="h-3.5 w-3.5" />
                      Keep A, merge into “{candidate.company_name}”
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={busy}
                      onClick={() => handleMerge(candidate, candidate.candidate_company_id)}
                    >
                      <GitMerge className="h-3.5 w-3.5" />
                      Keep B, merge into “{candidate.candidate_company_name}”
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      disabled={busy}
                      onClick={() => handleDismiss(candidate)}
                      className="text-rose-600 hover:bg-rose-50 hover:text-rose-700"
                    >
                      <X className="h-3.5 w-3.5" />
                      Not a duplicate — dismiss
                    </Button>
                  </div>
                )}
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
