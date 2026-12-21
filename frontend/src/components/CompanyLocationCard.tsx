import { useEffect, useMemo, useRef, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, Info, MapPin, RefreshCw, ShieldCheck } from "lucide-react";
import { ApiError, apiFetch, getErrorMessage } from "@/lib/api";
import { invalidateCompanyQueries } from "@/lib/cache";
import {
  accuracyLabel,
  formatCoordinates,
  formatDateTime,
  geocodingProviderLabel,
  locationSourceLabel,
} from "@/lib/format";
import { NOVI_SAD_CENTER } from "@/lib/map";
import type { CompanyDetail, CompanyMapPoint } from "@/types";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/Card";
import { AccuracyBadge } from "@/components/StatusBadges";
import { Banner, ErrorBanner } from "@/components/States";
import { MapView, type MapViewHandle } from "@/components/MapView";

/** Field names the backend protects from automatic geocoding overwrites. */
const MANUAL_LOCATION_FIELDS = [
  "location",
  "latitude",
  "longitude",
  "location_accuracy",
  "location_source",
];

function isLocationManuallyProtected(company: CompanyDetail): boolean {
  if (company.location_source === "manual") {
    return true;
  }
  return MANUAL_LOCATION_FIELDS.some((field) => company.manual_fields.includes(field));
}

export function CompanyLocationCard({
  company,
  readOnly = false,
}: {
  company: CompanyDetail;
  readOnly?: boolean;
}) {
  const queryClient = useQueryClient();
  const mapRef = useRef<MapViewHandle | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [conflictMessage, setConflictMessage] = useState<string | null>(null);

  const hasCoordinates =
    company.latitude !== null &&
    company.longitude !== null &&
    Number.isFinite(company.latitude) &&
    Number.isFinite(company.longitude);
  const latitude = company.latitude;
  const longitude = company.longitude;
  const hasAddress = Boolean(company.address?.trim());
  const manualProtected = isLocationManuallyProtected(company);

  const points = useMemo<CompanyMapPoint[]>(() => {
    if (!hasCoordinates || latitude === null || longitude === null) {
      return [];
    }
    return [
      {
        id: company.id,
        name: company.name,
        category: company.category,
        category_label: company.category_label,
        latitude,
        longitude,
        location_accuracy: company.location_accuracy,
        district_id: company.district_id,
        district_name: company.district_name,
        address: company.address,
        website: company.website,
        verification_status: company.verification_status,
        data_quality_score: company.data_quality_score,
        has_email: company.has_email,
        has_phone: company.has_phone,
        primary_email: company.primary_email,
        primary_phone: company.primary_phone,
        needs_review: company.needs_review,
      },
    ];
  }, [company, hasCoordinates, latitude, longitude]);

  const geocodeMutation = useMutation({
    mutationFn: (overwriteManual: boolean) =>
      apiFetch<CompanyDetail>(`/companies/${company.id}/geocode`, {
        method: "POST",
        body: overwriteManual ? { overwrite_manual: true } : {},
      }),
    onSuccess: (updated) => {
      setConflictMessage(null);
      setErrorMessage(null);
      setSuccessMessage(
        `Location updated via ${geocodingProviderLabel(updated.geocoding_provider)} (${accuracyLabel(
          updated.location_accuracy,
        ).toLowerCase()}).`,
      );
      queryClient.setQueryData(["company", company.id], updated);
      invalidateCompanyQueries(queryClient, company.id);
    },
    onError: (error) => {
      setSuccessMessage(null);
      if (
        error instanceof ApiError &&
        (error.code === "location_manual_override" || error.status === 409)
      ) {
        setConflictMessage(getErrorMessage(error));
        setErrorMessage(null);
        return;
      }
      setConflictMessage(null);
      setErrorMessage(getErrorMessage(error));
    },
  });

  // Re-centre the mini map whenever the stored coordinates change (for example after geocoding).
  useEffect(() => {
    if (!hasCoordinates) {
      return;
    }
    mapRef.current?.fitToPoints();
  }, [hasCoordinates, latitude, longitude]);

  const handleGeocode = (overwriteManual = false) => {
    setErrorMessage(null);
    if (!overwriteManual) {
      setConflictMessage(null);
    }
    geocodeMutation.mutate(overwriteManual);
  };

  const center: [number, number] = hasCoordinates
    ? [longitude as number, latitude as number]
    : NOVI_SAD_CENTER;

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <MapPin className="h-4 w-4 text-muted-foreground" />
          Location
        </CardTitle>
        <CardDescription>
          Map position, geocoding metadata and district assignment derived from coordinates.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="overflow-hidden rounded-lg border border-border bg-muted/30">
          {hasCoordinates ? (
            <MapView
              ref={mapRef}
              points={points}
              selectedCompanyId={null}
              initialCenter={center}
              initialZoom={15}
              showNavigation
              showAttribution
              showPopup={false}
              className="h-64 w-full"
            />
          ) : (
            <div className="flex h-56 flex-col items-center justify-center gap-2 px-6 text-center">
              <MapPin className="h-5 w-5 text-muted-foreground" aria-hidden="true" />
              <p className="text-sm font-medium text-foreground">No coordinates recorded</p>
              <p className="max-w-sm text-xs leading-5 text-muted-foreground">
                Add an address and run geocoding, or enter latitude and longitude manually from the
                edit dialog to place this company on the map.
              </p>
            </div>
          )}
        </div>

        {(!readOnly || hasCoordinates) && (
          <div className="flex flex-wrap items-center gap-2">
            {!readOnly && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => handleGeocode(false)}
                loading={geocodeMutation.isPending}
                disabled={!hasAddress || geocodeMutation.isPending}
              >
                {!geocodeMutation.isPending && <RefreshCw className="h-3.5 w-3.5" />}
                Geocode address
              </Button>
            )}
            {hasCoordinates && (
              <a
                href={`https://www.openstreetmap.org/?mlat=${latitude}&mlon=${longitude}#map=16/${latitude}/${longitude}`}
                target="_blank"
                rel="noreferrer noopener"
                className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
              >
                Open on OpenStreetMap
                <ExternalLink className="h-3 w-3 shrink-0" />
              </a>
            )}
          </div>
        )}

        {readOnly && (
          <p className="text-xs text-muted-foreground">
            This record was merged and is read-only; its location metadata is kept for reference.
          </p>
        )}

        {!readOnly && !hasAddress && (
          <p className="flex items-start gap-1.5 text-[11px] leading-4 text-muted-foreground">
            <Info className="mt-0.5 h-3 w-3 shrink-0" />
            No address is stored for this company. Add an address by editing the company before
            geocoding.
          </p>
        )}

        {!readOnly && manualProtected && (
          <Banner tone="info" title="Manually protected location">
            Your manual location correction is protected. Geocoding will not overwrite it unless you
            confirm the overwrite.
          </Banner>
        )}

        {successMessage && (
          <Banner tone="success" title="Location updated" onDismiss={() => setSuccessMessage(null)}>
            {successMessage}
          </Banner>
        )}

        {conflictMessage && (
          <Banner
            tone="warning"
            title="Location is manually protected"
            action={
              <>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => handleGeocode(true)}
                  loading={geocodeMutation.isPending}
                  disabled={geocodeMutation.isPending}
                >
                  {!geocodeMutation.isPending && <ShieldCheck className="h-3.5 w-3.5" />}
                  Overwrite manual location
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setConflictMessage(null)}
                  disabled={geocodeMutation.isPending}
                >
                  Keep manual location
                </Button>
              </>
            }
          >
            {conflictMessage}
          </Banner>
        )}

        {errorMessage && (
          <ErrorBanner
            title="Geocoding failed"
            message={errorMessage}
            onDismiss={() => setErrorMessage(null)}
          />
        )}

        <dl className="grid gap-3 border-t border-border pt-4 sm:grid-cols-2 lg:grid-cols-3">
          <div>
            <dt className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
              Coordinates
            </dt>
            <dd className="mt-1 text-sm text-foreground">
              {hasCoordinates && latitude !== null && longitude !== null ? (
                <span className="font-mono text-xs">{formatCoordinates(latitude, longitude)}</span>
              ) : (
                <span className="text-muted-foreground">No coordinates</span>
              )}
            </dd>
          </div>
          <div>
            <dt className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
              Accuracy
            </dt>
            <dd className="mt-1 flex flex-wrap items-center gap-1.5 text-sm text-foreground">
              <AccuracyBadge accuracy={company.location_accuracy} />
              {company.location_accuracy === "approximate" ||
              company.location_accuracy === "unknown" ? (
                <span className="text-[11px] text-amber-700">Not an exact entrance</span>
              ) : null}
            </dd>
          </div>
          <div>
            <dt className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
              District (from coordinates)
            </dt>
            <dd className="mt-1 text-sm text-foreground">
              {company.district_name ? (
                company.district_name
              ) : (
                <span className="text-muted-foreground">No district assigned</span>
              )}
            </dd>
          </div>
          <div>
            <dt className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
              Location source
            </dt>
            <dd className="mt-1 flex flex-wrap items-center gap-1.5 text-sm text-foreground">
              <span>{locationSourceLabel(company.location_source)}</span>
              {manualProtected && <Badge tone="indigo">Manual protected</Badge>}
            </dd>
          </div>
          <div>
            <dt className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
              Geocoding provider
            </dt>
            <dd className="mt-1 text-sm text-foreground">
              {company.geocoding_provider ? (
                geocodingProviderLabel(company.geocoding_provider)
              ) : (
                <span className="text-muted-foreground">Not geocoded</span>
              )}
            </dd>
          </div>
          <div>
            <dt className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
              Geocoded at
            </dt>
            <dd className="mt-1 text-sm text-foreground">
              {company.geocoded_at ? (
                formatDateTime(company.geocoded_at)
              ) : (
                <span className="text-muted-foreground">Never</span>
              )}
            </dd>
          </div>
          <div className="sm:col-span-2 lg:col-span-3">
            <dt className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
              Stored address
            </dt>
            <dd className="mt-1 text-sm text-foreground">
              {company.address ?? <span className="text-muted-foreground">No address recorded</span>}
            </dd>
          </div>
          <div className="sm:col-span-2 lg:col-span-3">
            <dt className="text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
              Provider-normalized address
            </dt>
            <dd className="mt-1 text-sm text-foreground">
              {company.normalized_address ?? (
                <span className="text-muted-foreground">Not available</span>
              )}
            </dd>
          </div>
        </dl>
      </CardContent>
    </Card>
  );
}
