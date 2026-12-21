import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowRight,
  Building2,
  Copy,
  Database,
  Globe,
  Mail,
  MapPin,
  Phone,
  Plus,
  ShieldCheck,
  Sparkles,
  Truck,
} from "lucide-react";
import { apiFetch, getErrorMessage } from "@/lib/api";
import { formatDate, formatScore } from "@/lib/format";
import type { CompanySummary, DuplicateCandidate, Page, SourceRead } from "@/types";
import { Badge } from "@/components/ui/Badge";
import { buttonClassName } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { CategoryBadge, QualityBadge, VerificationBadge } from "@/components/StatusBadges";
import { EmptyState, ErrorState, LoadingState } from "@/components/States";

interface DashboardData {
  total: number;
  it: number;
  logistics: number;
  withEmail: number;
  withPhone: number;
  withWebsite: number;
  mapped: number;
  highQuality: number;
  mediumQuality: number;
  needsReview: number;
  pendingDuplicates: number;
  sources: SourceRead[];
  recent: CompanySummary[];
}

async function countCompanies(query = ""): Promise<number> {
  const page = await apiFetch<Page<CompanySummary>>(
    `/companies?page_size=1${query ? `&${query}` : ""}`,
  );
  return page.total;
}

async function fetchDashboard(): Promise<DashboardData> {
  const [
    total,
    it,
    logistics,
    withEmail,
    withPhone,
    withWebsite,
    min50,
    highQuality,
    mapped,
    needsReview,
    pending,
    sources,
    recent,
  ] = await Promise.all([
    countCompanies(),
    countCompanies("category=it"),
    countCompanies("category=logistics"),
    countCompanies("has_email=true"),
    countCompanies("has_phone=true"),
    countCompanies("has_website=true"),
    countCompanies("min_quality=50"),
    countCompanies("min_quality=75"),
    countCompanies("has_location=true"),
    countCompanies("needs_review=true"),
    apiFetch<DuplicateCandidate[]>("/duplicates?status=pending"),
    apiFetch<SourceRead[]>("/sources"),
    apiFetch<Page<CompanySummary>>("/companies?sort_by=updated_at&sort_order=desc&page_size=5"),
  ]);
  return {
    total,
    it,
    logistics,
    withEmail,
    withPhone,
    withWebsite,
    mapped,
    highQuality,
    mediumQuality: Math.max(0, min50 - highQuality),
    needsReview,
    pendingDuplicates: pending.length,
    sources,
    recent: recent.items,
  };
}

interface StatCardProps {
  label: string;
  value: number;
  hint: string;
  to: string;
  icon: ReactNode;
  tone?: "default" | "amber" | "sky" | "emerald";
}

function StatCard({ label, value, hint, to, icon, tone = "default" }: StatCardProps) {
  const toneClasses = {
    default: "bg-muted text-muted-foreground",
    amber: "bg-amber-50 text-amber-700",
    sky: "bg-sky-50 text-sky-700",
    emerald: "bg-emerald-50 text-emerald-700",
  }[tone];
  return (
    <Link
      to={to}
      className="group flex flex-col rounded-xl border border-border bg-card p-4 shadow-card transition hover:border-primary/40 hover:shadow-md"
    >
      <div className="flex items-start justify-between gap-2">
        <span className="text-xs font-medium text-muted-foreground">{label}</span>
        <span className={`flex h-8 w-8 items-center justify-center rounded-lg ${toneClasses}`}>{icon}</span>
      </div>
      <span className="mt-1 text-2xl font-semibold tabular-nums tracking-tight">{value}</span>
      <span className="mt-1 flex items-center gap-1 text-[11px] text-muted-foreground">
        {hint}
        <ArrowRight className="h-3 w-3 opacity-0 transition group-hover:opacity-100" />
      </span>
    </Link>
  );
}

export function DashboardPage() {
  const dashboard = useQuery({ queryKey: ["dashboard"], queryFn: fetchDashboard });

  if (dashboard.isPending) {
    return <LoadingState label="Loading dashboard…" />;
  }
  if (dashboard.isError) {
    return (
      <ErrorState message={getErrorMessage(dashboard.error)} onRetry={() => void dashboard.refetch()} />
    );
  }

  const data = dashboard.data;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Dashboard</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Local workspace overview for discovering IT and logistics companies in Novi Sad.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link to="/companies" className={buttonClassName({ variant: "outline" })}>
            <Building2 className="h-4 w-4" />
            Open directory
          </Link>
          <Link to="/discovery" className={buttonClassName({ variant: "primary" })}>
            <Sparkles className="h-4 w-4" />
            Start discovery
          </Link>
        </div>
      </div>

      {data.total === 0 && (
        <EmptyState
          icon={<Sparkles className="h-5 w-5" />}
          title="Your workspace is empty"
          description={
            <>
              Start a discovery run from free public sources (OpenStreetMap, APR) or add companies
              manually from the directory. CSV/JSON import arrives in Phase 6.
            </>
          }
          action={
            <div className="flex flex-wrap items-center justify-center gap-2">
              <Link to="/discovery" className={buttonClassName({ variant: "primary" })}>
                <Sparkles className="h-4 w-4" />
                Start discovery
              </Link>
              <Link to="/companies" className={buttonClassName({ variant: "outline" })}>
                <Plus className="h-4 w-4" />
                Add a company manually
              </Link>
            </div>
          }
        />
      )}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
        <StatCard
          label="Total companies"
          value={data.total}
          hint="All active records"
          to="/companies"
          icon={<Building2 className="h-4 w-4" />}
        />
        <StatCard
          label="IT companies"
          value={data.it}
          hint="Target sector"
          to="/companies?category=it"
          icon={<Globe className="h-4 w-4" />}
          tone="sky"
        />
        <StatCard
          label="Transport & logistics"
          value={data.logistics}
          hint="Target sector"
          to="/companies?category=logistics"
          icon={<Truck className="h-4 w-4" />}
          tone="amber"
        />
        <StatCard
          label="With email"
          value={data.withEmail}
          hint="Active email contact"
          to="/companies?has_email=true"
          icon={<Mail className="h-4 w-4" />}
          tone="emerald"
        />
        <StatCard
          label="With phone"
          value={data.withPhone}
          hint="Active phone contact"
          to="/companies?has_phone=true"
          icon={<Phone className="h-4 w-4" />}
          tone="emerald"
        />
        <StatCard
          label="With website"
          value={data.withWebsite}
          hint="Useful for enrichment"
          to="/companies?has_website=true"
          icon={<Globe className="h-4 w-4" />}
        />
        <StatCard
          label="With map location"
          value={data.mapped}
          hint="Plotted on the map"
          to="/map"
          icon={<MapPin className="h-4 w-4" />}
          tone="sky"
        />
        <StatCard
          label="High quality (75+)"
          value={data.highQuality}
          hint="Well-populated records"
          to="/companies?min_quality=75"
          icon={<ShieldCheck className="h-4 w-4" />}
          tone="emerald"
        />
        <StatCard
          label="Medium quality (50–74)"
          value={data.mediumQuality}
          hint="Worth enriching"
          to="/companies?min_quality=50&max_quality=74.99"
          icon={<ShieldCheck className="h-4 w-4" />}
          tone="amber"
        />
        <StatCard
          label="Needs review"
          value={data.needsReview}
          hint="Flagged for follow-up"
          to="/companies?needs_review=true"
          icon={<AlertTriangle className="h-4 w-4" />}
          tone="amber"
        />
        <StatCard
          label="Pending duplicates"
          value={data.pendingDuplicates}
          hint="Awaiting decision"
          to="/duplicates"
          icon={<Copy className="h-4 w-4" />}
          tone={data.pendingDuplicates > 0 ? "amber" : "default"}
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader className="flex-row items-center justify-between gap-3">
            <div>
              <CardTitle>Recently updated</CardTitle>
              <CardDescription>The five most recently changed companies.</CardDescription>
            </div>
            <Link to="/companies" className="text-xs font-medium text-primary hover:underline">
              View all
            </Link>
          </CardHeader>
          <CardContent>
            {data.recent.length === 0 ? (
              <p className="rounded-lg border border-dashed border-border px-4 py-8 text-center text-sm text-muted-foreground">
                No companies yet.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="text-[11px] uppercase tracking-wide text-muted-foreground">
                    <tr className="border-b border-border">
                      <th className="py-2 pr-3 font-medium">Company</th>
                      <th className="py-2 pr-3 font-medium">Category</th>
                      <th className="py-2 pr-3 font-medium">Quality</th>
                      <th className="py-2 pr-3 font-medium">Verification</th>
                      <th className="py-2 font-medium">Updated</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.recent.map((company) => (
                      <tr key={company.id} className="border-b border-border/60 last:border-0">
                        <td className="py-2.5 pr-3">
                          <Link
                            to={`/companies/${company.id}`}
                            className="font-medium text-primary hover:underline"
                          >
                            {company.name}
                          </Link>
                          {company.needs_review && (
                            <Badge tone="amber" className="ml-2">
                              Needs review
                            </Badge>
                          )}
                        </td>
                        <td className="py-2.5 pr-3">
                          <CategoryBadge category={company.category} label={company.category_label} />
                        </td>
                        <td className="py-2.5 pr-3">
                          <QualityBadge score={company.data_quality_score} />
                        </td>
                        <td className="py-2.5 pr-3">
                          <VerificationBadge status={company.verification_status} />
                        </td>
                        <td className="whitespace-nowrap py-2.5 text-xs text-muted-foreground">
                          {formatDate(company.updated_at)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>

        <div className="space-y-4">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <Database className="h-4 w-4 text-muted-foreground" />
                Source catalog
              </CardTitle>
              <CardDescription>Attribution sources configured in this workspace.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-3">
              <p className="text-3xl font-semibold tabular-nums">{data.sources.length}</p>
              <p className="text-xs text-muted-foreground">
                Every company keeps a link to where it came from. Manual records are attributed to{" "}
                <span className="font-medium text-foreground">Manual entry</span>; discovery runs
                attribute records to OpenStreetMap, APR, permitted directories or the test fixture.
              </p>
              <div className="flex flex-wrap items-center gap-3">
                <Link
                  to="/discovery"
                  className="inline-flex text-xs font-medium text-primary hover:underline"
                >
                  Open discovery center →
                </Link>
                <Link
                  to="/sources"
                  className="inline-flex text-xs font-medium text-primary hover:underline"
                >
                  Inspect sources →
                </Link>
              </div>
            </CardContent>
          </Card>

          <Card className="bg-slate-50/60">
            <CardHeader>
              <CardTitle>About the quality score</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-xs leading-5 text-muted-foreground">
              <p>
                Each company gets a 0–100 completeness score: name, category confidence, website,
                email/phone presence and status, address, location accuracy, source coverage and
                recency.
              </p>
              <p>
                A high score means a record is well populated — it is not proof that contacts were
                verified. Check the verification badge and history for that.
              </p>
              <p>
                Highest score so far:{" "}
                <span className="font-medium text-foreground">
                  {data.recent.length > 0
                    ? formatScore(Math.max(...data.recent.map((c) => c.data_quality_score)))
                    : "—"}
                </span>
              </p>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
