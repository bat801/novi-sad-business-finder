import { useEffect, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle } from "lucide-react";
import { ApiError, apiFetch, getErrorMessage } from "@/lib/api";
import { invalidateCompanyQueries } from "@/lib/cache";
import { extractDuplicateMatches } from "@/lib/query";
import { parseOptionalNumber, splitList, trimmed, trimmedOrNull } from "@/lib/forms";
import { CATEGORIES, VERIFICATION_LABELS, categoryLabel, verificationLabel } from "@/lib/format";
import { formatPercentScore } from "@/lib/format";
import type { CompanyDetail, DuplicateMatch, LocationAccuracy, VerificationStatus } from "@/types";
import { Modal } from "@/components/ui/Modal";
import { Button } from "@/components/ui/Button";
import { Field, FormGrid, Select, Textarea, TextInput, inputClass } from "@/components/ui/Form";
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
  verificationStatus: string;
  emails: string;
  phones: string;
}

const INITIAL_STATE: FormState = {
  name: "",
  category: "",
  description: "",
  website: "",
  address: "",
  city: "",
  registrationNumber: "",
  taxNumber: "",
  latitude: "",
  longitude: "",
  locationAccuracy: "exact",
  verificationStatus: "unverified",
  emails: "",
  phones: "",
};

export interface CreateCompanyModalProps {
  open: boolean;
  onClose: () => void;
  onCreated?: (company: CompanyDetail) => void;
}

export function CreateCompanyModal({ open, onClose, onCreated }: CreateCompanyModalProps) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<FormState>(INITIAL_STATE);
  const [formError, setFormError] = useState<string | null>(null);
  const [conflictMessage, setConflictMessage] = useState<string | null>(null);
  const [conflictMatches, setConflictMatches] = useState<DuplicateMatch[]>([]);
  const [lastPayload, setLastPayload] = useState<Record<string, unknown> | null>(null);

  useEffect(() => {
    if (open) {
      setForm(INITIAL_STATE);
      setFormError(null);
      setConflictMessage(null);
      setConflictMatches([]);
      setLastPayload(null);
    }
  }, [open]);

  const mutation = useMutation({
    mutationFn: (payload: Record<string, unknown>) =>
      apiFetch<CompanyDetail>("/companies", { method: "POST", body: payload }),
    onSuccess: (company) => {
      invalidateCompanyQueries(queryClient, company.id);
      onClose();
      onCreated?.(company);
    },
    onError: (error, payload) => {
      if (error instanceof ApiError && error.status === 409) {
        const matches = extractDuplicateMatches(error);
        setConflictMatches(matches);
        setConflictMessage(error.message);
        setLastPayload(payload);
        return;
      }
      setFormError(getErrorMessage(error));
    },
  });

  const update = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setForm((previous) => ({ ...previous, [key]: value }));
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>, allowDuplicate = false) => {
    event.preventDefault();
    setFormError(null);

    const name = trimmed(form.name);
    if (!name) {
      setFormError("Company name is required.");
      return;
    }

    const latitudeRaw = parseOptionalNumber(form.latitude);
    const longitudeRaw = parseOptionalNumber(form.longitude);
    if (Number.isNaN(latitudeRaw) || Number.isNaN(longitudeRaw)) {
      setFormError("Latitude and longitude must be numbers.");
      return;
    }
    if ((latitudeRaw === null) !== (longitudeRaw === null)) {
      setFormError("Provide both latitude and longitude, or leave both blank.");
      return;
    }
    if (latitudeRaw !== null && (latitudeRaw < -90 || latitudeRaw > 90)) {
      setFormError("Latitude must be between -90 and 90.");
      return;
    }
    if (longitudeRaw !== null && (longitudeRaw < -180 || longitudeRaw > 180)) {
      setFormError("Longitude must be between -180 and 180.");
      return;
    }

    const payload: Record<string, unknown> = {
      name,
      verification_status: form.verificationStatus,
      emails: splitList(form.emails),
      phones: splitList(form.phones),
    };
    if (form.category) payload.category = form.category;
    const description = trimmedOrNull(form.description);
    if (description) payload.description = description;
    const website = trimmedOrNull(form.website);
    if (website) payload.website = website;
    const address = trimmedOrNull(form.address);
    if (address) payload.address = address;
    const city = trimmedOrNull(form.city);
    if (city) payload.city = city;
    const registrationNumber = trimmedOrNull(form.registrationNumber);
    if (registrationNumber) payload.registration_number = registrationNumber;
    const taxNumber = trimmedOrNull(form.taxNumber);
    if (taxNumber) payload.tax_number = taxNumber;
    if (latitudeRaw !== null && longitudeRaw !== null) {
      payload.latitude = latitudeRaw;
      payload.longitude = longitudeRaw;
      payload.location_accuracy = form.locationAccuracy;
    }
    if (allowDuplicate) payload.allow_duplicate = true;

    if (!allowDuplicate) {
      setConflictMatches([]);
      setConflictMessage(null);
    }
    mutation.mutate(payload);
  };

  const handleCreateAnyway = () => {
    if (!lastPayload) return;
    setFormError(null);
    mutation.mutate({ ...lastPayload, allow_duplicate: true });
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Add company"
      description="Manually add a company record. Contacts, sources and duplicate checks are handled automatically."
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
            form="create-company-form"
            loading={mutation.isPending && !lastPayload}
            disabled={mutation.isPending}
          >
            Create company
          </Button>
        </>
      }
    >
      <form id="create-company-form" className="space-y-5" onSubmit={(event) => handleSubmit(event)} noValidate>
        {formError && <ErrorBanner message={formError} onDismiss={() => setFormError(null)} />}

        {conflictMessage && (
          <Banner
            tone="warning"
            title="Possible duplicate found"
            action={
              <>
                <Button
                  variant="primary"
                  size="sm"
                  onClick={handleCreateAnyway}
                  loading={mutation.isPending}
                  disabled={mutation.isPending}
                >
                  Create anyway
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setConflictMatches([]);
                    setConflictMessage(null);
                  }}
                  disabled={mutation.isPending}
                >
                  Go back and edit
                </Button>
              </>
            }
          >
            <p>{conflictMessage}</p>
            {conflictMatches.length > 0 && (
              <ul className="mt-2 space-y-2">
                {conflictMatches.map((match) => (
                  <li
                    key={match.company_id}
                    className="rounded-md border border-amber-200 bg-white/70 px-3 py-2 text-amber-950"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                      <Link
                        to={`/companies/${match.company_id}`}
                        className="font-semibold underline underline-offset-2"
                        onClick={onClose}
                      >
                        #{match.company_id} {match.name}
                      </Link>
                      <span className="rounded-full bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold">
                        match {formatPercentScore(match.score)}
                      </span>
                      {match.category && (
                        <span className="text-[11px]">{categoryLabel(match.category)}</span>
                      )}
                    </div>
                    {match.website && <p className="mt-0.5 text-xs opacity-80">{match.website}</p>}
                    {match.reasons.length > 0 && (
                      <p className="mt-1 text-xs opacity-80">
                        {match.reasons.map((reason) => reason.detail).join(" · ")}
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-2 text-xs opacity-80">
              Creating anyway will flag the new record for duplicate review.
            </p>
          </Banner>
        )}

        <FormGrid>
          <Field label="Company name" htmlFor="create-name" required className="sm:col-span-2">
            <TextInput
              id="create-name"
              value={form.name}
              onChange={(event) => update("name", event.target.value)}
              placeholder="e.g. Dunav Logistika DOO"
              autoFocus
              required
              maxLength={500}
            />
          </Field>

          <Field
            label="Category"
            htmlFor="create-category"
            hint="Leave on auto to classify from the name and description using rule-based signals."
          >
            <Select
              id="create-category"
              value={form.category}
              onChange={(event) => update("category", event.target.value)}
            >
              <option value="">Auto-classify</option>
              {CATEGORIES.map((category) => (
                <option key={category} value={category}>
                  {categoryLabel(category)}
                </option>
              ))}
            </Select>
          </Field>

          <Field label="Verification status" htmlFor="create-verification">
            <Select
              id="create-verification"
              value={form.verificationStatus}
              onChange={(event) => update("verificationStatus", event.target.value)}
            >
              {(Object.keys(VERIFICATION_LABELS) as VerificationStatus[])
                .filter((status) => status !== "needs_review")
                .map((status) => (
                  <option key={status} value={status}>
                    {verificationLabel(status)}
                  </option>
                ))}
            </Select>
          </Field>

          <Field label="Description" htmlFor="create-description" className="sm:col-span-2">
            <Textarea
              id="create-description"
              value={form.description}
              onChange={(event) => update("description", event.target.value)}
              placeholder="What the company does — useful for classification and qualification."
              rows={3}
              maxLength={10000}
            />
          </Field>

          <Field label="Website" htmlFor="create-website">
            <TextInput
              id="create-website"
              value={form.website}
              onChange={(event) => update("website", event.target.value)}
              placeholder="https://example.rs"
            />
          </Field>

          <Field label="City" htmlFor="create-city" hint="Defaults to Novi Sad when left blank.">
            <TextInput
              id="create-city"
              value={form.city}
              onChange={(event) => update("city", event.target.value)}
              placeholder="Novi Sad"
            />
          </Field>

          <Field label="Registration number" htmlFor="create-registration" hint="APR / matični broj, if known.">
            <TextInput
              id="create-registration"
              value={form.registrationNumber}
              onChange={(event) => update("registrationNumber", event.target.value)}
              placeholder="e.g. 12345678"
            />
          </Field>

          <Field label="Tax number (PIB)" htmlFor="create-tax">
            <TextInput
              id="create-tax"
              value={form.taxNumber}
              onChange={(event) => update("taxNumber", event.target.value)}
              placeholder="e.g. 101234567"
            />
          </Field>

          <Field label="Address" htmlFor="create-address" className="sm:col-span-2">
            <TextInput
              id="create-address"
              value={form.address}
              onChange={(event) => update("address", event.target.value)}
              placeholder="Street and number, Novi Sad"
            />
          </Field>
        </FormGrid>

        <div className="rounded-lg border border-border bg-muted/40 p-4">
          <p className="mb-3 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            Location (optional)
          </p>
          <div className="grid gap-4 sm:grid-cols-3">
            <Field label="Latitude" htmlFor="create-lat">
              <TextInput
                id="create-lat"
                value={form.latitude}
                onChange={(event) => update("latitude", event.target.value)}
                placeholder="45.2551"
                inputMode="decimal"
              />
            </Field>
            <Field label="Longitude" htmlFor="create-lon">
              <TextInput
                id="create-lon"
                value={form.longitude}
                onChange={(event) => update("longitude", event.target.value)}
                placeholder="19.8452"
                inputMode="decimal"
              />
            </Field>
            <Field label="Accuracy" htmlFor="create-accuracy">
              <Select
                id="create-accuracy"
                value={form.locationAccuracy}
                onChange={(event) => update("locationAccuracy", event.target.value)}
                className={inputClass}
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
            When coordinates are set, the district is assigned automatically if boundary polygons exist.
          </p>
        </div>

        <FormGrid>
          <Field label="Emails" htmlFor="create-emails" hint="One per line or comma-separated. Stored unverified.">
            <Textarea
              id="create-emails"
              value={form.emails}
              onChange={(event) => update("emails", event.target.value)}
              placeholder="office@example.rs"
              rows={3}
            />
          </Field>
          <Field label="Phones" htmlFor="create-phones" hint="Serbian numbers are normalized to +381…">
            <Textarea
              id="create-phones"
              value={form.phones}
              onChange={(event) => update("phones", event.target.value)}
              placeholder="+381 21 123 4567"
              rows={3}
            />
          </Field>
        </FormGrid>

        <p className="text-xs text-muted-foreground">
          The first email and first phone become primary contacts of their type. The company is
          attributed to the built-in “Manual entry” source.
        </p>
      </form>
    </Modal>
  );
}
