import { lazy } from "react";
import { Route, Routes } from "react-router-dom";
import { Layout } from "@/components/Layout";

const DashboardPage = lazy(() =>
  import("@/pages/DashboardPage").then((module) => ({ default: module.DashboardPage })),
);
const CompaniesPage = lazy(() =>
  import("@/pages/CompaniesPage").then((module) => ({ default: module.CompaniesPage })),
);
const CompanyDetailPage = lazy(() =>
  import("@/pages/CompanyDetailPage").then((module) => ({ default: module.CompanyDetailPage })),
);
const MapPage = lazy(() =>
  import("@/pages/MapPage").then((module) => ({ default: module.MapPage })),
);
const DiscoveryPage = lazy(() =>
  import("@/pages/DiscoveryPage").then((module) => ({ default: module.DiscoveryPage })),
);
const DuplicatesPage = lazy(() =>
  import("@/pages/DuplicatesPage").then((module) => ({ default: module.DuplicatesPage })),
);
const SourcesPage = lazy(() =>
  import("@/pages/SourcesPage").then((module) => ({ default: module.SourcesPage })),
);
const ImportPage = lazy(() =>
  import("@/pages/ImportPage").then((module) => ({ default: module.ImportPage })),
);
const NotFoundPage = lazy(() =>
  import("@/pages/NotFoundPage").then((module) => ({ default: module.NotFoundPage })),
);

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<DashboardPage />} />
        <Route path="/companies" element={<CompaniesPage />} />
        <Route path="/companies/:companyId" element={<CompanyDetailPage />} />
        <Route path="/map" element={<MapPage />} />
        <Route path="/discovery" element={<DiscoveryPage />} />
        <Route path="/duplicates" element={<DuplicatesPage />} />
        <Route path="/sources" element={<SourcesPage />} />
        <Route path="/import" element={<ImportPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
