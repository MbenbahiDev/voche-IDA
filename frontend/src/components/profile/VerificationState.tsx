import type { ReactNode } from 'react';
import { AlertCircle, CheckCircle2, Clock, FileText } from 'lucide-react';
import { Button } from '../ui/button';
import { useErrorHandler } from '../../hooks/useErrorHandler';
import { openProtectedFile } from '../../pages/Admin/adminUtils';
import { verificationService, type VerificationItem } from '../../services/verificationService';

/** Where a request stands, for the person who sent it. Rejected and revoked show the team's reason. */
export function VerificationState({ request, approvedText, children }: {
  request: VerificationItem;
  approvedText: string;
  children?: ReactNode;
}) {
  const { handleError } = useErrorHandler();
  const approved = request.status === 'approved';
  const pending = request.status === 'pending';
  const Icon = approved ? CheckCircle2 : pending ? Clock : AlertCircle;
  const tone = approved
    ? 'border-success/40 bg-success/5'
    : pending ? 'border-amber-500/40 bg-amber-500/5' : 'border-destructive/40 bg-destructive/5';
  const title = approved ? approvedText
    : pending ? 'Waiting for the VOCHE team'
    : request.status === 'revoked' ? 'The verification was removed' : 'It was not approved';
  const reason = request.review_notes || request.rejection_reason;

  const openDocument = async () => {
    try {
      await openProtectedFile(() => verificationService.getDocument(request.verification_id), 'document');
    } catch (error) {
      handleError(error, 'Could not open the document. Please try again.');
    }
  };

  return (
    <div className={`rounded-xl border p-4 space-y-2 ${tone}`}>
      <p className="font-semibold flex items-center gap-2">
        <Icon size={18} className={approved ? 'text-success' : pending ? 'text-amber-600' : 'text-destructive'} aria-hidden="true" />
        {title}
      </p>
      {pending && <p className="text-sm text-muted-foreground">We will tell you by notification and email once it has been reviewed.</p>}
      {!approved && !pending && reason && <p className="text-sm text-muted-foreground">Reason: {reason}</p>}
      {request.has_document && (
        <Button type="button" variant="outline" size="sm" className="gap-2" onClick={openDocument}>
          <FileText size={16} aria-hidden="true" /> View uploaded document
        </Button>
      )}
      {children}
    </div>
  );
}
