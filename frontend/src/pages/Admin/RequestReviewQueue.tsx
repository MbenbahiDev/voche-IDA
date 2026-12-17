import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { AlertTriangle, CheckCircle2, ExternalLink, Handshake, PencilLine, XCircle } from 'lucide-react';
import { Button } from '../../components/ui/button';
import { Card } from '../../components/ui/card';
import { TrustBadge } from '../../components/blocks/TrustBadge';
import { RequestTypeBadge } from '../../components/requests/RequestBadges';
import { useErrorHandler } from '../../hooks/useErrorHandler';
import { requestService } from '../../services/requestService';
import type { MarketRequest, ReviewDecision } from '../../types/requests';
import { AUDIENCES, REQUEST_LANGUAGES, compensationLabel, deadlineLabel, placesLabel } from '../../utils/requests';
import { DecisionDialog, EmptyState, LoadingCards, ToneBadge, type DecisionConfig } from './AdminParts';
import { formatDate, timeAgo } from './adminUtils';

const MIN_NOTE = 5;

const DECISIONS: Record<ReviewDecision, DecisionConfig> = {
  approve: {
    title: 'Approve this Request?',
    description: 'It opens on the marketplace straight away. The author is told, with your note.',
    confirmLabel: 'Approve',
    reason: 'required',
    minReason: MIN_NOTE,
    reasonLabel: 'Note for the author',
    reasonHint: 'Why it is fine, fair pay included. The author sees this note.',
  },
  changes_requested: {
    title: 'Ask for changes?',
    description: 'It goes back to the author, who can change it and send it again.',
    confirmLabel: 'Send back',
    reason: 'required',
    minReason: MIN_NOTE,
    reasonLabel: 'Note for the author',
    reasonHint: 'What to change, for example: say how long it takes, or make the pay fairer.',
  },
  reject: {
    title: 'Reject this Request?',
    description: 'It will not open, and it can\'t be sent again. The author is told why.',
    confirmLabel: 'Reject',
    destructive: true,
    reason: 'required',
    minReason: MIN_NOTE,
    reasonLabel: 'Note for the author',
    reasonHint: 'Why it can\'t go on VOCHE.',
  },
};

const DONE: Record<ReviewDecision, string> = {
  approve: 'Approved. It is on the marketplace and the author has been told.',
  changes_requested: 'Sent back to the author with your note.',
  reject: 'Rejected. The author has been told why.',
};

/** Why the Security check sees it: the same rule as the backend. */
function reasons(request: MarketRequest): string[] {
  const found: string[] = [];
  if (request.is_sponsored) found.push('Posted by or for a company');
  if (compensationLabel(request) || request.compensation_details) found.push('Includes a payment');
  if (request.audience === 'patient') found.push('For patients and caregivers');
  if (request.audience === 'everyone') found.push('Open to everyone, patients included');
  return found;
}

function Detail({ label, value }: { label: string; value?: string | null }) {
  return (
    <div>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="font-medium break-words">{value || 'Not given'}</dd>
    </div>
  );
}

/** Requests waiting for the VOCHE Team's Security check, oldest first. */
export default function RequestReviewQueue() {
  const queryClient = useQueryClient();
  const { handleError } = useErrorHandler();
  const [pending, setPending] = useState<{ request: MarketRequest; decision: ReviewDecision } | null>(null);
  const queue = useQuery({ queryKey: ['admin', 'requests', 'review'], queryFn: requestService.reviewQueue });

  const review = useMutation({
    mutationFn: ({ request, decision, note }: { request: MarketRequest; decision: ReviewDecision; note: string }) =>
      requestService.review(request.id, decision, note),
    onSuccess: (_, { decision }) => {
      toast.success(DONE[decision]);
      setPending(null);
      queryClient.invalidateQueries({ queryKey: ['admin'] });
      queryClient.invalidateQueries({ queryKey: ['requests'] });
    },
    onError: (err) => handleError(err, 'Could not save the decision.'),
  });

  if (queue.isLoading) return <LoadingCards />;
  if (queue.isError) {
    return <EmptyState icon={<AlertTriangle size={22} />} title="Could not load the Requests" text="Check your connection and try again." />;
  }
  const items = queue.data ?? [];

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Requests posted by companies, with any payment, or open to patients and caregivers wait here before they open.
        Check that the purpose is clear, it is safe for the people it is aimed at, and any pay is fair. Every decision needs a
        note: the author sees it.
      </p>

      {items.length === 0 ? (
        <EmptyState icon={<Handshake size={22} />} title="Nothing waiting" text="Requests that need the Security check appear here." />
      ) : items.map(request => {
        const pay = compensationLabel(request);
        const deadline = deadlineLabel(request.deadline_at);
        return (
          <Card key={request.id} className="p-5 space-y-4">
            <div className="flex flex-wrap items-start gap-3">
              <div className="space-y-2 min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <RequestTypeBadge type={request.request_type} />
                  <TrustBadge label={request.trust_label} />
                  {reasons(request).map(reason => <ToneBadge key={reason} tone="amber">{reason}</ToneBadge>)}
                </div>
                <p className="font-semibold text-lg">{request.title}</p>
                <p className="text-sm text-muted-foreground">
                  {request.organisation ? `${request.organisation.org_name} · ` : ''}
                  posted by {request.posted_by?.display_name ?? 'a member'}
                </p>
              </div>
              <span className="text-xs text-muted-foreground ml-auto" title={formatDate(request.created_at)}>
                Created {timeAgo(request.created_at)}
              </span>
            </div>

            <p className="text-sm whitespace-pre-line">{request.description}</p>

            <dl className="grid sm:grid-cols-2 lg:grid-cols-3 gap-x-6 gap-y-2 text-sm">
              <Detail label="Who can answer" value={AUDIENCES[request.audience]} />
              <Detail label="Where" value={placesLabel(request.place_codes)} />
              <Detail label="Language" value={REQUEST_LANGUAGES[request.language]} />
              <Detail label="People needed" value={String(request.participants_needed)} />
              <Detail label="Deadline" value={deadline ?? 'None'} />
              <Detail label="Payment" value={[pay, request.compensation_details].filter(Boolean).join(' · ') || 'None'} />
              {request.offer_summary && (
                <div className="sm:col-span-2 lg:col-span-3"><Detail label="What people get" value={request.offer_summary} /></div>
              )}
              {request.is_sponsored && (
                <div className="sm:col-span-2 lg:col-span-3">
                  <Detail label="Company's conflicts of interest" value={request.organisation?.conflicts_of_interest || 'None given'} />
                </div>
              )}
            </dl>

            <div className="flex flex-wrap items-center gap-2">
              <Button asChild size="sm" variant="ghost" className="gap-1.5">
                <Link to={`/requests/${request.id}`}><ExternalLink size={14} /> Open the Request</Link>
              </Button>
              <Button size="sm" className="gap-1.5 ml-auto" onClick={() => setPending({ request, decision: 'approve' })}>
                <CheckCircle2 size={14} /> Approve
              </Button>
              <Button size="sm" variant="outline" className="gap-1.5" onClick={() => setPending({ request, decision: 'changes_requested' })}>
                <PencilLine size={14} /> Ask for changes
              </Button>
              <Button size="sm" variant="outline" className="gap-1.5 text-destructive" onClick={() => setPending({ request, decision: 'reject' })}>
                <XCircle size={14} /> Reject
              </Button>
            </div>
          </Card>
        );
      })}

      <DecisionDialog
        config={pending ? DECISIONS[pending.decision] : null}
        pending={review.isPending}
        onCancel={() => setPending(null)}
        onConfirm={({ reason }) => pending && review.mutate({ ...pending, note: reason })}
      />
    </div>
  );
}
