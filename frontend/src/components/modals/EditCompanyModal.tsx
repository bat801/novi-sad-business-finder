import { useEffect, useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { apiFetch, getErrorMessage } from "@/lib/api";
import { invalidateCompanyQueries } from "@/lib/cache";
import { parseOptionalNumber, trimmed, trimmedOrNull } from "@/lib/forms";
import { CATEGORIES, categoryLabel } from "@/lib/format";
import type { CompanyDetail, LocationAccuracy } from "@/types";
import { Modal } from "@/components/ui/Modal";
import { Button } from "@/components/ui/Button";
import { Field, FormGrid, Select, Textarea, TextInput } from "@/components/ui/Form";
import { Banner, ErrorBanner } from "@/components/States";

const ACCURACY_OPTIONS: Array<{ value: LocationAccuracy; label: string }> = [
  { value: "exact", label: "Exact coordinates" },
  { value: "building", label: "Building-level" },
  { value: "street", label: "Street-level" },
  { value: "approximate", label: "Approximate" },
  { value: "unknown", label: "Unknown" },
];

interface FormState {
  name: string;
  category: string;
  description: string;
  website: string;
  address: string;
  city: string;
  registrationNumber: string;
  taxNumber: string;
  latitude: string;
  longitude: string;
  locationAccuracy: string;
  needsReview: boolean;
  reviewReason: string;
}

function fromCompany(company: CompanyDetail): FormState {
  return {
    name: company.name,
    category: company.category,
    description: company.description ?? "",
    website: company.website ?? "",
    address: company.address ?? "",
    city: company.city ?? "",
    registrationNumber: company.registration_number ?? "",
    taxNumber: company.tax_number ?? "",
    latitude: company.latitude !== null ? String(company.latitude) : "",
    longitude: company.longitude !== null ? String(company.longitude) : "",
    locationAccuracy: company.location_accuracy || "exact",
    needsReview: company.needs_review,
    reviewReason: company.review_reason ?? "",
  };
}

export interface EditCompanyModalProps {
  open: boolean;
  onClose: () => void;
  company: CompanyDetail;
}

export function EditCompanyModal({ open, onClose, company }: EditCompanyModalProps) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<FormState>(() => fromCompany(company));
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setForm(fromCompany(company));
      setFormError(null);
    }
    // Only reset when the dialog opens or the target company changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, company.id]);

  const mutation = useMutation({
    mutationFn: (payload: Record<string, unknown>) =>
      apiFetch<CompanyDetail>(`/companies/${company.id}`, { method: "PATCH", body: payload }),
    onSuccess: (updated) => {
      invalidateCompanyQueries(queryClient, updated.id);
      onClose();
    },
    onError: (error) => setFormError(getErrorMessage(error)),
  });

  const update = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setForm((previous) => ({ ...previous, [key]: value }));
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);

    const name = trimmed(form.name);
    if (!name) {
      setFormError("Company name is required.");
      return;
    }

    const payload: Record<string, unknown> = {
      name,
      category: form.category,
      description: trimmedOrNull(form.description),
      website: trimmedOrNull(form.website),
      address: trimmedOrNull(form.address),
      city: trimmed(form.city) || "Novi Sad",
      registration_number: trimmedOrNull(form.registrationNumber),
      tax_number: trimmedOrNull(form.taxNumber),
      needs_review: form.needsReview,
    };
    if (form.needsReview) {
      payload.review_reason = trimmedOrNull(form.reviewReason);
    }

    const lat = parseOptionalNumber(form.latitude);
    const lon = parseOptionalNumber(form.longitude);
    if (Number.isNaN(lat) || Number.isNaN(lon)) {
      setFormError("Latitude and longitude must be numbers.");
      return;
    }
    if ((lat === null) !== (lon === null)) {
      setFormError("Provide both latitude and longitude, or clear both.");
      return;
    }
    if (lat !== null && (lat < -90 || lat > 90)) {
      setFormError("Latitude must be between -90 and 90.");
      return;
    }
    if (lon !== null && (lon < -180 || lon > 180)) {
      setFormError("Longitude must be between -180 and 180.");
      return;
    }

    const hadCoords = company.latitude !== null && company.longitude !== null;
    const coordsChanged =
      lat !== company.latitude ||
      lon !== company.longitude ||
      hadCoords !== (lat !== null && lon !== null);
    const accuracy = form.locationAccuracy || "exact";

    if (coordsChanged) {
      if (lat === null && lon === null) {
        payload.latitude = null;
        payload.longitude = null;
      } else {
        payload.latitude = lat;
        payload.longitude = lon;
        payload.location_accuracy = accuracy;
      }
    } else if (lat !== null && accuracy !== company.location_accuracy) {
      payload.location_accuracy = accuracy;
    }

    mutation.mutate(payload);
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={`Edit ${company.name}`}
      description="Fields changed here are marked as manual and protected from automatic overwrite."
      size="xl"
      busy={mutation.isPending}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </Button>
          <Button
            variant="primary"
            type="submit"
            form="edit-company-form"
            loading={mutation.isPending}
          >
            Save changes
          </Button>
        </>
      }
    >
      <form id="edit-company-form" className="space-y-5" onSubmit={handleSubmit} noValidate>
        {formError && <ErrorBanner message={formError} onDismiss={() => setFormError(null)} />}

        <FormGrid>
          <Field label="Company name" htmlFor="edit-name" required className="sm:col-span-2">
            <TextInput
              id="edit-name"
              value={form.name}
              onChange={(event) => update("name", event.target.value)}
              maxLength={500}
              required
            />
          </Field>

          <Field label="Category" htmlFor="edit-category" hint="Manual selection overrides rule-based classification.">
            <Select
              id="edit-category"
              value={form.category}
              onChange={(event) => update("category", event.target.value)}
            >
              {CATEGORIES.map((category) => (
                <option key={category} value={category}>
                  {categoryLabel(category)}
                </option>
              ))}
            </Select>
          </Field>

          <Field label="City" htmlFor="edit-city">
            <TextInput
              id="edit-city"
              value={form.city}
              onChange={(event) => update("city", event.target.value)}
              placeholder="Novi Sad"
            />
          </Field>

          <Field label="Description" htmlFor="edit-description" className="sm:col-span-2">
            <Textarea
              id="edit-description"
              value={form.description}
              onChange={(event) => update("description", event.target.value)}
              rows={3}
              maxLength={10000}
            />
          </Field>

          <Field label="Website" htmlFor="edit-website">
            <TextInput
              id="edit-website"
              value={form.website}
              onChange={(event) => update("website", event.target.value)}
              placeholder="https://example.rs"
            />
          </Field>

          <Field label="Address" htmlFor="edit-address">
            <TextInput
              id="edit-address"
              value={form.address}
              onChange={(event) => update("address", event.target.value)}
              placeholder="Street and number, Novi Sad"
            />
          </Field>

          <Field label="Registration number" htmlFor="edit-registration">
            <TextInput
              id="edit-registration"
              value={form.registrationNumber}
              onChange={(event) => update("registrationNumber", event.target.value)}
            />
          </Field>

          <Field label="Tax number (PIB)" htmlFor="edit-tax">
            <TextInput
              id="edit-tax"
              value={form.taxNumber}
              onChange={(event) => update("taxNumber", event.target.value)}
            />
          </Field>
        </FormGrid>

        <div className="rounded-lg border border-border bg-muted/40 p-4">
          <p className="mb-3 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Location
          </p>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Latitude" htmlFor="edit-lat">
              <TextInput
                id="edit-lat"
                value={form.latitude}
                onChange={(event) => update("latitude", event.target.value)}
                placeholder="45.2551"
                inputMode="decimal"
              />
            </Field>
            <Field label="Longitude" htmlFor="edit-lon">
              <TextInput
                id="edit-lon"
                value={form.longitude}
                onChange={(event) => update("longitude", event.target.value)}
                placeholder="19.8452"
                inputMode="decimal"
              />
            </Field>
            <Field label="Accuracy" htmlFor="edit-accuracy">
              <Select
                id="edit-accuracy"
                value={form.locationAccuracy}
                onChange={(event) => update("locationAccuracy", event.target.value)}
              >
                {ACCURACY_OPTIONS.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <p className="mt-2 text-xs text-muted-foreground">
            Editing coordinates marks the location as manual and protects it from automatic
            geocoding overwrites. Clear both coordinates to remove the point and its district
            assignment. To geocode from the stored address instead, save without manual coordinates
            and use &ldquo;Geocode address&rdquo; on the company profile.
          </p>
        </div>

        <div className="rounded-lg border border-border bg-muted/40 p-4">
          <label className="flex items-start gap-2.5 text-sm">
            <input
              type="checkbox"
              className="mt-0.5 h-4 w-4 rounded border-input text-primary focus:ring-primary"
              checked={form.needsReview}
              onChange={(event) => update("needsReview", event.target.checked)}
            />
            <span>
              <span className="font-medium">Needs review</span>
              <span className="block text-xs text-muted-foreground">
                Flag this record manually for follow-up. Marking as verified clears the flag.
              </span>
            </span>
          </label>
          {form.needsReview && (
            <Field label="Review reason" htmlFor="edit-review-reason" className="mt-3">
              <Textarea
                id="edit-review-reason"
                value={form.reviewReason}
                onChange={(event) => update("reviewReason", event.target.value)}
                placeholder="What should be checked?"
                rows={2}
                maxLength={2000}
              />
            </Field>
          )}
        </div>

        <Banner tone="info">
          Only changed fields are written to the verification history. Re-saving the same values does
          not create duplicate audit entries.
        </Banner>
      </form>
    </Modal>
  );
}
