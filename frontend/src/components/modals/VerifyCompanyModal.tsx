import { useEffect, useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { apiFetch, getErrorMessage } from "@/lib/api";
import { invalidateCompanyQueries } from "@/lib/cache";
import { trimmed } from "@/lib/forms";
import { VERIFICATION_STATUSES, verificationLabel } from "@/lib/format";
import type { CompanyDetail, VerificationStatus } from "@/types";
import { Modal } from "@/components/ui/Modal";
import { Button } from "@/components/ui/Button";
import { Field, Select, Textarea } from "@/components/ui/Form";
import { ErrorBanner } from "@/components/States";

export interface VerifyCompanyModalProps {
  open: boolean;
  onClose: () => void;
  company: CompanyDetail;
}

export function VerifyCompanyModal({ open, onClose, company }: VerifyCompanyModalProps) {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<string>(company.verification_status);
  const [note, setNote] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setStatus(
        company.verification_status === "needs_review" ? "needs_review" : company.verification_status,
      );
      setNote("");
      setFormError(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, company.id]);

  const mutation = useMutation({
    mutationFn: (payload: { verification_status: string; note?: string }) =>
      apiFetch<CompanyDetail>(`/companies/${company.id}/verify`, {
        method: "POST",
        body: payload,
      }),
    onSuccess: () => {
      invalidateCompanyQueries(queryClient, company.id);
      onClose();
    },
    onError: (error) => setFormError(getErrorMessage(error)),
  });

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);
    const payload: { verification_status: string; note?: string } = {
      verification_status: status,
    };
    const trimmedNote = trimmed(note);
    if (trimmedNote) {
      payload.note = trimmedNote;
    }
    mutation.mutate(payload);
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title="Change verification status"
      description={company.name}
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
            form="verify-company-form"
            loading={mutation.isPending}
          >
            Save status
          </Button>
        </>
      }
    >
      <form id="verify-company-form" className="space-y-4" onSubmit={handleSubmit} noValidate>
        {formError && <ErrorBanner message={formError} onDismiss={() => setFormError(null)} />}

        <Field
          label="Verification status"
          htmlFor="verify-status"
          hint="Verified and invalid records are removed from the review queue and stamped with the current time."
        >
          <Select
            id="verify-status"
            value={status}
            onChange={(event) => setStatus(event.target.value)}
          >
            {VERIFICATION_STATUSES.map((value: VerificationStatus) => (
              <option key={value} value={value}>
                {verificationLabel(value)}
              </option>
            ))}
          </Select>
        </Field>

        <Field
          label="Note"
          htmlFor="verify-note"
          hint="Optional. Recorded in the verification history with source “manual_review”."
        >
          <Textarea
            id="verify-note"
            value={note}
            onChange={(event) => setNote(event.target.value)}
            placeholder="e.g. Checked official website and company registry"
            rows={3}
            maxLength={2000}
          />
        </Field>

        <p className="text-xs text-muted-foreground">
          Current status: <span className="font-medium text-foreground">{verificationLabel(company.verification_status)}</span>
          {company.last_verified_at && (
            <> · last updated {new Date(company.last_verified_at).toLocaleString("en-GB", { timeZone: "UTC" })} UTC</>
          )}
        </p>
      </form>
    </Modal>
  );
}
