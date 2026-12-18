import { useEffect, type ComponentType } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  Building2,
  Copy,
  Database,
  LayoutDashboard,
  Map as MapIcon,
  MapPin,
  Upload,
} from "lucide-react";
import { apiFetch } from "@/lib/api";
import { cn } from "@/lib/cn";
import type { DuplicateCandidate } from "@/types";

interface NavItem {
  to: string;
  label: string;
  icon: ComponentType<{ className?: string }>;
  end?: boolean;
  badge?: number;
}

interface PlannedItem {
  label: string;
  phase: string;
  icon: ComponentType<{ className?: string }>;
}

function Brand() {
  return (
    <div className="flex items-center gap-3">
      <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-sky-500 to-indigo-600 text-sm font-bold text-white shadow-sm">
        NS
      </div>
      <div className="min-w-0">
        <p className="truncate text-sm font-semibold leading-5 text-foreground">Novi Sad Business Finder</p>
        <p className="truncate text-[11px] text-muted-foreground">B2B lead workspace</p>
      </div>
    </div>
  );
}

function HealthIndicator() {
  const health = useQuery({
    queryKey: ["health"],
    queryFn: () => apiFetch<{ status: string; database: string; redis: string }>("/health"),
    retry: false,
    staleTime: 60_000,
  });
  const ok = health.data?.status === "ok";
  const offline = health.isError;
  return (
    <div className="flex items-center gap-2 whitespace-nowrap text-[11px] text-muted-foreground">
      <span
        className={cn(
          "h-2 w-2 rounded-full",
          ok ? "bg-emerald-500" : offline ? "bg-rose-500" : "bg-slate-300",
        )}
        aria-hidden="true"
      />
      {ok ? "API connected" : offline ? "API offline" : "Checking API…"}
    </div>
  );
}

export function Layout() {
  const location = useLocation();
  const pendingDuplicates = useQuery({
    queryKey: ["duplicates", "pending", "count"],
    queryFn: () => apiFetch<DuplicateCandidate[]>("/duplicates?status=pending"),
  });
  const pendingCount = pendingDuplicates.data?.length ?? 0;

  const primaryNav: NavItem[] = [
    { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
    { to: "/companies", label: "Companies", icon: Building2 },
    { to: "/duplicates", label: "Duplicates", icon: Copy, badge: pendingCount },
    { to: "/sources", label: "Sources", icon: Database },
  ];

  const plannedNav: PlannedItem[] = [
    { label: "Discovery Center", phase: "Phase 3", icon: MapPin },
    { label: "Map view", phase: "Phase 5", icon: MapIcon },
    { label: "Import data", phase: "Phase 6", icon: Upload },
  ];

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: "auto" });
  }, [location.pathname]);

  const navLinkClass = ({ isActive }: { isActive: boolean }) =>
    cn(
      "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
      isActive
        ? "bg-accent text-accent-foreground"
        : "text-muted-foreground hover:bg-muted hover:text-foreground",
    );

  return (
    <div className="min-h-full bg-background">
      {/* Desktop sidebar */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 flex-col border-r border-border bg-card lg:flex">
        <div className="border-b border-border px-5 py-5">
          <Brand />
        </div>
        <nav className="flex-1 space-y-1 overflow-y-auto px-3 py-4" aria-label="Main navigation">
          {primaryNav.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end} className={navLinkClass}>
              <item.icon className="h-4 w-4 shrink-0" />
              <span className="flex-1">{item.label}</span>
              {item.badge !== undefined && item.badge > 0 && (
                <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-800">
                  {item.badge}
                </span>
              )}
            </NavLink>
          ))}

          <div className="px-3 pb-1 pt-5 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground/80">
            Planned modules
          </div>
          {plannedNav.map((item) => (
            <div
              key={item.label}
              className="flex cursor-default items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-muted-foreground/70"
              title={`${item.label} is planned for ${item.phase}`}
            >
              <item.icon className="h-4 w-4 shrink-0" />
              <span className="flex-1">{item.label}</span>
              <span className="rounded border border-border bg-muted px-1.5 py-0.5 text-[10px] font-medium">
                {item.phase}
              </span>
            </div>
          ))}
        </nav>
        <div className="space-y-2 border-t border-border px-5 py-4">
          <HealthIndicator />
          <p className="text-[11px] leading-4 text-muted-foreground">
            Local single-user workspace. No login required in the MVP.
          </p>
        </div>
      </aside>

      {/* Mobile header */}
      <header className="sticky top-0 z-30 border-b border-border bg-card/95 backdrop-blur lg:hidden">
        <div className="flex items-center justify-between gap-3 px-4 py-3">
          <Brand />
          <HealthIndicator />
        </div>
        <nav className="flex gap-1 overflow-x-auto px-3 pb-2" aria-label="Mobile navigation">
          {primaryNav.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              end={item.end}
              className={({ isActive }) =>
                cn(
                  "flex shrink-0 items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium transition-colors",
                  isActive
                    ? "bg-accent text-accent-foreground"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground",
                )
              }
            >
              <item.icon className="h-3.5 w-3.5" />
              {item.label}
              {item.to === "/duplicates" && pendingCount > 0 && (
                <span className="rounded-full bg-amber-100 px-1.5 text-[10px] font-semibold text-amber-800">
                  {pendingCount}
                </span>
              )}
            </NavLink>
          ))}
        </nav>
      </header>

      <div className="lg:pl-64">
        <main className="mx-auto w-full max-w-[1440px] px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
