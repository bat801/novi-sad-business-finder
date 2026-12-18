import { Link } from "react-router-dom";
import { Compass } from "lucide-react";
import { buttonClassName } from "@/components/ui/Button";
import { EmptyState } from "@/components/States";

export function NotFoundPage() {
  return (
    <div className="mx-auto max-w-lg py-16">
      <EmptyState
        icon={<Compass className="h-5 w-5" />}
        title="404 — Page not found"
        description="The page you are looking for does not exist in this workspace."
        action={
          <Link to="/" className={buttonClassName({ variant: "primary" })}>
            Back to dashboard
          </Link>
        }
      />
    </div>
  );
}
