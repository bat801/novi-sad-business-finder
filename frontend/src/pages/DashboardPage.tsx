import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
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
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Truck,
  Upload,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { apiFetch, getErrorMessage } from "@/lib/api";
import { CATEGORY_SHORT_LABELS, formatDate, formatDateTime } from "@/lib/format";
import { cn } from "@/lib/cn";
import type { DashboardSummary, DiscoveryHistory, DiscoveryRecentRun } from "@/types";
import { Badge } from "@/components/ui/Badge";
import { Button, buttonClassName } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import {
  CategoryBadge,
  DiscoveryRunStatusBadge,
  QualityBadge,
  VerificationBadge,
} from "@/components/StatusBadges";
import { EmptyState, ErrorState, LoadingState } from "@/components/States";

const HISTORY_DAYS = 30;
const HISTORY_LIMIT = 8;

const CATEGORY_COLORS: Record<string, string> = {
  it: "#0ea5e9",
  logistics: "#f59e0b",
  other: "#64748b",
  uncertain: "#8b5cf6",
};

async function fetchDashboardSummary(): Promise<DashboardSummary> {
  return apiFetch<DashboardSummary>("/dashboard/summary");
}

async function fetchDiscoveryHistory(): Promise<DiscoveryHistory> {
  return apiFetch<DiscoveryHistory>(
    `/dashboard/discovery-history?days=${HISTORY_DAYS}&limit=${HISTORY_LIMIT}`,
  );
}

interface StatCardProps {
  label: string;
  value: number;
  hint: string;
  to: string;
  icon: ReactNode;
  tone?: "default" | "amber" | "sky" | "emerald" | "rose";
}

function StatCard({ label, value, hint, to, icon, tone = "default" }: StatCardProps) {
  const toneClasses = {
    default: "bg-muted text-muted-foreground",
    amber: "bg-amber-50 text-amber-700",
    sky: "bg-sky-50 text-sky-700",
    emerald: "bg-emerald-50 text-emerald-700",
    rose: "bg-rose-50 text-rose-700",
  }[tone];
  return (
    <Link
      to={to}
      className="group flex flex-col rounded-xl border border-border bg-card p-4 shadow-card transition hover:border-primary/40 hover:shadow-md"
    >
      <div className="flex items-start justify-between gap-2">
        <span className="text-xs font-medium text-muted-foreground">{label}</span>
        <span className={cn("flex h-8 w-8 items-center justify-center rounded-lg", toneClasses)}>
          {icon}
        </span>
      </div>
      <span className="mt-1 text-2xl font-semibold tabular-nums tracking-tight">{value}</span>
      <span className="mt-1 flex items-center gap-1 text-[11px] text-muted-foreground">
        {hint}
        <ArrowRight className="h-3 w-3 opacity-0 transition group-hover:opacity-100" />
      </span>
    </Link>
  );
}

function ChartEmpty({ children }: { children: ReactNode }) {
  return (
    <div className="flex h-[220px] items-center justify-center rounded-lg border border-dashed border-border px-4 text-center text-sm text-muted-foreground">
      {children}
    </div>
  );
}

function CategoryChart({ summary }: { summary: DashboardSummary }) {
  if (summary.total_companies === 0) {
    return <ChartEmpty>No companies yet.</ChartEmpty>;
  }
  const data = summary.companies_by_category.map((item) => ({
    name: CATEGORY_SHORT_LABELS[item.category] ?? item.label,
    count: item.count,
    category: item.category,
  }));
  return (
    <div className="h-[240px] w-full" aria-label="Companies by category chart">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 8, left: -20, bottom: 0 }}>
          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e2e8f0" />
          <XAxis dataKey="name" tick={{ fontSize: 11 }} interval={0} />
          <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
          <Tooltip />
          <Bar dataKey="count" name="Companies" radius={[4, 4, 0, 0]}>
            {data.map((item) => (
              <Cell key={item.category} fill={CATEGORY_COLORS[item.category] ?? "#64748b"} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function DistrictChart({ summary }: { summary: DashboardSummary }) {
  const rows = [
    ...summary.companies_by_district.map((item) => ({
      name: item.name,
      count: item.count,
    })),
  ];
  if (summary.unassigned_companies > 0) {
    rows.push({ name: "Unassigned", count: summary.unassigned_companies });
  }
  if (rows.length === 0) {
    return <ChartEmpty>No district assignments yet.</ChartEmpty>;
  }
  const height = Math.max(220, rows.length * 38 + 36);
  return (
    <div className="w-full" style={{ height }} aria-label="Companies by district chart">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart
          data={rows}
          layout="vertical"
          margin={{ top: 4, right: 16, left: 4, bottom: 4 }}
        >
          <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#e2e8f0" />
          <XAxis type="number" allowDecimals={false} tick={{ fontSize: 11 }} />
          <YAxis
            type="category"
            dataKey="name"
            width={112}
            tick={{ fontSize: 11 }}
            interval={0}
          />
          <Tooltip />
          <Bar dataKey="count" name="Companies" fill="#0ea5e9" radius={[0, 4, 4, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function ContactCompletenessChart({ summary }: { summary: DashboardSummary }) {
  if (summary.total_companies === 0) {
    return <ChartEmpty>No contact data yet.</ChartEmpty>;
  }
  const items = summary.contact_completeness;
  const height = Math.max(260, items.length * 34 + 36);
  return (
    <div>
      <div
        className="w-full"
        style={{ height }}
        aria-label="Contact information completeness chart"
      >
        <ResponsiveContainer width="100%" height="100%">
          <BarChart
            data={items}
            layout="vertical"
            margin={{ top: 4, right: 20, left: 4, bottom: 4 }}
          >
            <CartesianGrid strokeDasharray="3 3" horizontal={false} stroke="#e2e8f0" />
            <XAxis
              type="number"
              domain={[0, 100]}
              tick={{ fontSize: 11 }}
              tickFormatter={(value) => `${value}%`}
            />
            <YAxis
              type="category"
              dataKey="label"
              width={148}
              tick={{ fontSize: 11 }}
              interval={0}
            />
            <Tooltip formatter={(value) => [`${value}%`, "Coverage"]} />
            <Bar dataKey="percentage" name="Coverage" fill="#10b981" radius={[0, 4, 4, 0]} />
          </BarChart>
        </ResponsiveContainer>
      </div>
      <ul className="mt-3 divide-y divide-border/60 text-xs">
        {items.map((item) => (
          <li key={item.key} className="flex items-center justify-between gap-3 py-1.5">
            <span className="text-muted-foreground">{item.label}</span>
            <span className="font-medium tabular-nums text-foreground">
              {item.count}/{item.total} · {item.percentage}%
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function DiscoveryTimelineChart({ history }: { history: DiscoveryHistory }) {
  if (history.timeline.length === 0) {
    return (
      <ChartEmpty>No discovery runs recorded in the last {history.window_days} days.</ChartEmpty>
    );
  }
  return (
    <div className="h-[260px] w-full" aria-label="Discovery history timeline chart">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart
          data={history.timeline}
          margin={{ top: 8, right: 8, left: -20, bottom: 0 }}
        >
          <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e2e8f0" />
          <XAxis
            dataKey="date"
            tick={{ fontSize: 11 }}
            tickFormatter={(value: string) => value.slice(5)}
          />
          <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
          <Tooltip />
          <Legend wrapperStyle={{ fontSize: 12 }} />
          <Bar dataKey="discovered" name="Discovered" fill="#0ea5e9" radius={[3, 3, 0, 0]} />
          <Bar dataKey="new_companies" name="New" fill="#10b981" radius={[3, 3, 0, 0]} />
          <Bar dataKey="duplicates" name="Duplicates" fill="#f59e0b" radius={[3, 3, 0, 0]} />
          <Bar dataKey="failed_items" name="Failed items" fill="#f43f5e" radius={[3, 3, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

function HistoryTotals({ history }: { history: DiscoveryHistory }) {
  const totals = history.totals;
  const items: Array<{ label: string; value: number; tone?: string }> = [
    { label: "Runs", value: totals.runs },
    { label: "Completed", value: totals.completed, tone: "text-emerald-700" },
    { label: "With errors", value: totals.completed_with_errors, tone: "text-amber-700" },
    { label: "Failed", value: totals.failed, tone: "text-rose-700" },
    { label: "Active", value: totals.active, tone: "text-sky-700" },
    { label: "Discovered", value: totals.discovered },
    { label: "New companies", value: totals.new_companies },
    { label: "Duplicates", value: totals.duplicates },
  ];
  return (
    <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4">
      {items.map((item) => (
        <div key={item.label} className="rounded-lg border border-border bg-muted/30 px-3 py-2">
          <dt className="text-[11px] font-medium text-muted-foreground">{item.label}</dt>
          <dd className={cn("mt-0.5 text-lg font-semibold tabular-nums", item.tone)}>
            {item.value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function RecentRunsTable({ runs }: { runs: DiscoveryRecentRun[] }) {
  if (runs.length === 0) {
    return (
      <p className="rounded-lg border border-dashed border-border px-4 py-8 text-center text-sm text-muted-foreground">
        No discovery runs in this window.
      </p>
    );
  }
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <thead className="text-[11px] uppercase tracking-wide text-muted-foreground">
          <tr className="border-b border-border">
            <th className="py-2 pr-3 font-medium">Run</th>
            <th className="py-2 pr-3 font-medium">Status</th>
            <th className="py-2 pr-3 font-medium">Sources</th>
            <th className="py-2 pr-3 font-medium">Results</th>
            <th className="py-2 pr-3 font-medium">Failed</th>
            <th className="py-2 font-medium">Created</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => (
            <tr key={run.id} className="border-b border-border/60 last:border-0">
              <td className="py-2.5 pr-3">
                <Link
                  to="/discovery"
                  className="font-medium text-primary hover:underline"
                  title={run.error_summary ?? undefined}
                >
                  {run.run_name}
                </Link>
                {run.error_summary && (
                  <p className="mt-0.5 max-w-[240px] truncate text-[11px] text-rose-700">
                    {run.error_summary}
                  </p>
                )}
              </td>
              <td className="py-2.5 pr-3">
                <DiscoveryRunStatusBadge status={run.status} />
              </td>
              <td className="py-2.5 pr-3 text-xs text-muted-foreground">
                {run.selected_sources.length > 0 ? run.selected_sources.join(", ") : "—"}
              </td>
              <td className="whitespace-nowrap py-2.5 pr-3 text-xs text-muted-foreground">
                {run.discovered_count} found · {run.new_company_count} new ·{" "}
                {run.updated_company_count} updated · {run.duplicate_count} dup
              </td>
              <td
                className={cn(
                  "py-2.5 pr-3 text-xs font-medium tabular-nums",
                  run.failed_count > 0 ? "text-rose-700" : "text-muted-foreground",
                )}
              >
                {run.failed_count}
              </td>
              <td className="whitespace-nowrap py-2.5 text-xs text-muted-foreground">
                {formatDateTime(run.created_at)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function DashboardPage() {
  const queryClient = useQueryClient();
  const summaryQuery = useQuery({
    queryKey: ["dashboard", "summary"],
    queryFn: fetchDashboardSummary,
  });
  const historyQuery = useQuery({
    queryKey: ["dashboard", "discovery-history", HISTORY_DAYS, HISTORY_LIMIT],
    queryFn: fetchDiscoveryHistory,
  });

  if (summaryQuery.isPending) {
    return <LoadingState label="Loading dashboard…" />;
  }
  if (summaryQuery.isError) {
    return (
      <ErrorState
        message={getErrorMessage(summaryQuery.error)}
        onRetry={() => void summaryQuery.refetch()}
      />
    );
  }

  const data = summaryQuery.data;
  const history = historyQuery.data;
  const refreshing = summaryQuery.isFetching || historyQuery.isFetching;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Dashboard</h1>
          <p className="mt-1 text-sm text-muted-foreground">
            Live workspace analytics for discovering IT and logistics companies in Novi Sad.
          </p>
          <p className="mt-1 text-[11px] text-muted-foreground">
            Generated {formatDateTime(data.generated_at)} from actual database records.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            variant="outline"
            onClick={() => void queryClient.invalidateQueries({ queryKey: ["dashboard"] })}
            disabled={refreshing}
          >
            <RefreshCw className={cn("h-4 w-4", refreshing && "animate-spin")} />
            Refresh
          </Button>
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

      {data.total_companies === 0 && (
        <EmptyState
          icon={<Sparkles className="h-5 w-5" />}
          title="Your workspace is empty"
          description={
            <>
              Start a discovery run from free public sources (OpenStreetMap, APR), add companies
              manually from the directory, or import your own CSV, JSON or XLSX file.
            </>
          }
          action={
            <div className="flex flex-wrap items-center justify-center gap-2">
              <Link to="/discovery" className={buttonClassName({ variant: "primary" })}>
                <Sparkles className="h-4 w-4" />
                Start discovery
              </Link>
              <Link to="/import" className={buttonClassName({ variant: "outline" })}>
                <Upload className="h-4 w-4" />
                Import a file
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
          value={data.total_companies}
          hint="All active records"
          to="/companies"
          icon={<Building2 className="h-4 w-4" />}
        />
        <StatCard
          label="IT companies"
          value={data.it_companies}
          hint="Target sector"
          to="/companies?category=it"
          icon={<Globe className="h-4 w-4" />}
          tone="sky"
        />
        <StatCard
          label="Transport & logistics"
          value={data.logistics_companies}
          hint="Target sector"
          to="/companies?category=logistics"
          icon={<Truck className="h-4 w-4" />}
          tone="amber"
        />
        <StatCard
          label="With email"
          value={data.companies_with_email}
          hint="Active email contact"
          to="/companies?has_email=true"
          icon={<Mail className="h-4 w-4" />}
          tone="emerald"
        />
        <StatCard
          label="With phone"
          value={data.companies_with_phone}
          hint="Active phone contact"
          to="/companies?has_phone=true"
          icon={<Phone className="h-4 w-4" />}
          tone="emerald"
        />
        <StatCard
          label="With website"
          value={data.companies_with_website}
          hint="Useful for enrichment"
          to="/companies?has_website=true"
          icon={<Globe className="h-4 w-4" />}
        />
        <StatCard
          label="Verified companies"
          value={data.verified_companies}
          hint="Human-verified records"
          to="/companies?verification_status=verified"
          icon={<ShieldCheck className="h-4 w-4" />}
          tone="emerald"
        />
        <StatCard
          label="Needs review"
          value={data.needs_review_companies}
          hint="Flagged for follow-up"
          to="/companies?needs_review=true"
          icon={<AlertTriangle className="h-4 w-4" />}
          tone="amber"
        />
        <StatCard
          label="Mapped location"
          value={data.mapped_companies}
          hint="Plotted on the map"
          to="/map"
          icon={<MapPin className="h-4 w-4" />}
          tone="sky"
        />
        <StatCard
          label="High quality (75+)"
          value={data.high_quality_companies}
          hint="Well-populated records"
          to="/companies?min_quality=75"
          icon={<ShieldCheck className="h-4 w-4" />}
          tone="emerald"
        />
        <StatCard
          label="Medium quality (50–74)"
          value={data.medium_quality_companies}
          hint="Worth enriching"
          to="/companies?min_quality=50&max_quality=74.99"
          icon={<ShieldCheck className="h-4 w-4" />}
          tone="amber"
        />
        <StatCard
          label="Pending duplicates"
          value={data.pending_duplicates}
          hint="Awaiting decision"
          to="/duplicates"
          icon={<Copy className="h-4 w-4" />}
          tone={data.pending_duplicates > 0 ? "amber" : "default"}
        />
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="min-w-0">
          <CardHeader>
            <CardTitle>Companies by category</CardTitle>
            <CardDescription>Active records grouped by classified sector.</CardDescription>
          </CardHeader>
          <CardContent>
            <CategoryChart summary={data} />
          </CardContent>
        </Card>

        <Card className="min-w-0">
          <CardHeader>
            <CardTitle>Companies by district</CardTitle>
            <CardDescription>
              Novi Sad districts plus records without an assigned district.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <DistrictChart summary={data} />
          </CardContent>
        </Card>

        <Card className="min-w-0 lg:row-span-2">
          <CardHeader>
            <CardTitle>Contact information completeness</CardTitle>
            <CardDescription>
              Share of active companies with each data point available.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <ContactCompletenessChart summary={data} />
          </CardContent>
        </Card>

        <Card className="min-w-0 lg:col-span-2">
          <CardHeader className="flex-row items-start justify-between gap-3">
            <div>
              <CardTitle>Discovery history</CardTitle>
              <CardDescription>
                Discovery activity in the last {HISTORY_DAYS} days and the most recent runs.
              </CardDescription>
            </div>
            <Link
              to="/discovery"
              className="shrink-0 text-xs font-medium text-primary hover:underline"
            >
              Open discovery center →
            </Link>
          </CardHeader>
          <CardContent className="space-y-4">
            {historyQuery.isPending && (
              <LoadingState label="Loading discovery activity…" className="py-10" />
            )}
            {historyQuery.isError && (
              <ErrorState
                message={getErrorMessage(historyQuery.error)}
                onRetry={() => void historyQuery.refetch()}
                className="py-10"
              />
            )}
            {history && (
              <>
                <HistoryTotals history={history} />
                <DiscoveryTimelineChart history={history} />
                <div>
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                    Recent discovery runs
                  </h3>
                  <RecentRunsTable runs={history.recent_runs} />
                </div>
              </>
            )}
          </CardContent>
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="min-w-0 lg:col-span-2">
          <CardHeader className="flex-row items-center justify-between gap-3">
            <div>
              <CardTitle>Recently updated companies</CardTitle>
              <CardDescription>The five most recently changed active companies.</CardDescription>
            </div>
            <Link to="/companies" className="text-xs font-medium text-primary hover:underline">
              View all
            </Link>
          </CardHeader>
          <CardContent>
            {data.recent_companies.length === 0 ? (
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
                    {data.recent_companies.map((company) => (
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
              <p className="text-3xl font-semibold tabular-nums">{data.sources_count}</p>
              <p className="text-xs text-muted-foreground">
                Every company keeps a link to where it came from. Manual records are attributed to{" "}
                <span className="font-medium text-foreground">Manual entry</span>; discovery runs
                attribute records to OpenStreetMap, APR, permitted directories or the test fixture.
              </p>
              <p className="text-xs text-muted-foreground">
                {data.import_batches_count} import {data.import_batches_count === 1 ? "batch" : "batches"}{" "}
                stored · {data.active_discovery_runs} active discovery{" "}
                {data.active_discovery_runs === 1 ? "run" : "runs"}.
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
                Current tiers:{" "}
                <span className="font-medium text-foreground">
                  {data.high_quality_companies} high · {data.medium_quality_companies} medium ·{" "}
                  {data.low_quality_companies} low
                </span>
              </p>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}
