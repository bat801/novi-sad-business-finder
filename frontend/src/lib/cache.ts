import type { QueryClient } from "@tanstack/react-query";

/** Invalidate all caches that depend on company data. */
export function invalidateCompanyQueries(queryClient: QueryClient, companyId?: number): void {
  void queryClient.invalidateQueries({ queryKey: ["companies"] });
  void queryClient.invalidateQueries({ queryKey: ["map"] });
  void queryClient.invalidateQueries({ queryKey: ["dashboard"] });
  void queryClient.invalidateQueries({ queryKey: ["duplicates"] });
  void queryClient.invalidateQueries({ queryKey: ["sources"] });
  void queryClient.invalidateQueries({ queryKey: ["districts"] });
  if (companyId !== undefined) {
    void queryClient.invalidateQueries({ queryKey: ["company", companyId] });
  } else {
    void queryClient.invalidateQueries({ queryKey: ["company"] });
  }
}
