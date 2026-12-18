import { useEffect, useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { apiFetch, getErrorMessage } from "@/lib/api";
import { invalidateCompanyQueries } from "@/lib/cache";
import { trimmed, trimmedOrNull } from "@/lib/forms";
import { VERIFICATION_STATUSES, contactTypeLabel, verificationLabel } from "@/lib/format";
import type { ContactRead, ContactType, VerificationStatus } from "@/types";
import { Modal } from "@/components/ui/Modal";
import { Button } from "@/components/ui/Button";
import { Field, Select, TextInput } from "@/components/ui/Form";
import { ErrorBanner } from "@/components/States";

const CONTACT_TYPES: ContactType[] = [
  "email",
  "phone",
  "website",
  "linkedin",
  "facebook",
  "instagram",
  "other",
];

export interface ContactModalProps {
  open: boolean;
  onClose: () => void;
  companyId: number;
  contact?: ContactRead | null;
}

export function ContactModal({ open, onClose, companyId, contact }: ContactModalProps) {
  const queryClient = useQueryClient();
  const editing = contact !== null && contact !== undefined;
  const [contactType, setContactType] = useState<string>("email");
  const [value, setValue] = useState("");
  const [isPrimary, setIsPrimary] = useState(false);
  const [verificationStatus, setVerificationStatus] = useState<string>("unverified");
  const [sourceUrl, setSourceUrl] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    setFormError(null);
    if (editing && contact) {
      setContactType(contact.contact_type);
      setValue(contact.value);
      setIsPrimary(contact.is_primary);
      setVerificationStatus(contact.verification_status);
      setSourceUrl(contact.source_url ?? "");
    } else {
      setContactType("email");
      setValue("");
      setIsPrimary(false);
      setVerificationStatus("unverified");
      setSourceUrl("");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, contact?.id]);

  const mutation = useMutation({
    mutationFn: (payload: Record<string, unknown>) => {
      if (editing && contact) {
        return apiFetch<ContactRead>(`/contacts/${contact.id}`, { method: "PATCH", body: payload });
      }
      return apiFetch<ContactRead>(`/companies/${companyId}/contacts`, {
        method: "POST",
        body: payload,
      });
    },
    onSuccess: () => {
      invalidateCompanyQueries(queryClient, companyId);
      onClose();
    },
    onError: (error) => setFormError(getErrorMessage(error)),
  });

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);
    const cleanValue = trimmed(value);
    if (!cleanValue) {
      setFormError("Contact value is required.");
      return;
    }

    const payload: Record<string, unknown> = {
      value: cleanValue,
      is_primary: isPrimary,
      verification_status: verificationStatus,
    };
    const cleanSourceUrl = trimmedOrNull(sourceUrl);
    payload.source_url = cleanSourceUrl;
    if (!editing) {
      payload.contact_type = contactType;
      if (cleanSourceUrl === null) delete payload.source_url;
    }
    mutation.mutate(payload);
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={editing ? `Edit ${contactTypeLabel(contactType)} contact` : "Add contact"}
      description={
        editing
          ? "Contact values are normalized on save. Only one active contact per type can be primary."
          : "Emails, phones and URLs are validated and normalized before saving."
      }
      size="md"
      busy={mutation.isPending}
      footer={
        <>
          <Button variant="ghost" onClick={onClose} disabled={mutation.isPending}>
            Cancel
          </Button>
          <Button
            variant="primary"
            type="submit"
            form="contact-form"
            loading={mutation.isPending}
          >
            {editing ? "Save contact" : "Add contact"}
          </Button>
        </>
      }
    >
      <form id="contact-form" className="space-y-4" onSubmit={handleSubmit} noValidate>
        {formError && <ErrorBanner message={formError} onDismiss={() => setFormError(null)} />}

        {editing ? (
          <Field label="Contact type" htmlFor="contact-type-readonly">
            <TextInput id="contact-type-readonly" value={contactTypeLabel(contactType)} disabled />
          </Field>
        ) : (
          <Field label="Contact type" htmlFor="contact-type" required>
            <Select
              id="contact-type"
              value={contactType}
              onChange={(event) => setContactType(event.target.value)}
            >
              {CONTACT_TYPES.map((type) => (
                <option key={type} value={type}>
                  {contactTypeLabel(type)}
                </option>
              ))}
            </Select>
          </Field>
        )}

        <Field
          label="Value"
          htmlFor="contact-value"
          required
          hint={
            contactType === "email"
              ? "e.g. office@example.rs"
              : contactType === "phone"
                ? "Serbian numbers like 064 123 4567 are normalized to +381…"
                : contactType === "website"
                  ? "e.g. https://example.rs"
                  : "Profile URL or handle"
          }
        >
          <TextInput
            id="contact-value"
            value={value}
            onChange={(event) => setValue(event.target.value)}
            required
            maxLength={1000}
            autoFocus
          />
        </Field>

        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Verification status" htmlFor="contact-status">
            <Select
              id="contact-status"
              value={verificationStatus}
              onChange={(event) => setVerificationStatus(event.target.value)}
            >
              {VERIFICATION_STATUSES.map((status: VerificationStatus) => (
                <option key={status} value={status}>
                  {verificationLabel(status)}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Source URL" htmlFor="contact-source-url" hint="Where this contact was found.">
            <TextInput
              id="contact-source-url"
              value={sourceUrl}
              onChange={(event) => setSourceUrl(event.target.value)}
              placeholder="https://…"
              maxLength={1000}
            />
          </Field>
        </div>

        {contactType === "email" || contactType === "phone" ? (
          <label className="flex items-start gap-2.5 text-sm">
            <input
              type="checkbox"
              className="mt-0.5 h-4 w-4 rounded border-input text-primary focus:ring-primary"
              checked={isPrimary}
              onChange={(event) => setIsPrimary(event.target.checked)}
            />
            <span>
              <span className="font-medium">Primary {contactTypeLabel(contactType).toLowerCase()}</span>
              <span className="block text-xs text-muted-foreground">
                Replaces the current primary contact of this type.
              </span>
            </span>
          </label>
        ) : (
          <p className="text-xs text-muted-foreground">
            A new contact automatically becomes primary when it is the first active contact of its type.
          </p>
        )}
      </form>
    </Modal>
  );
}
