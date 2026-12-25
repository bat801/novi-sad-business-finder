import { Route, Routes } from "react-router-dom";
import { Layout } from "@/components/Layout";
import { CompaniesPage } from "@/pages/CompaniesPage";
import { CompanyDetailPage } from "@/pages/CompanyDetailPage";
import { DashboardPage } from "@/pages/DashboardPage";
import { DiscoveryPage } from "@/pages/DiscoveryPage";
import { DuplicatesPage } from "@/pages/DuplicatesPage";
import { ImportPage } from "@/pages/ImportPage";
import { MapPage } from "@/pages/MapPage";
import { NotFoundPage } from "@/pages/NotFoundPage";
import { SourcesPage } from "@/pages/SourcesPage";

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
