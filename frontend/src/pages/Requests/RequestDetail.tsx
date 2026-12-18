import { useState, type ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle, ArrowLeft, Ban, Building2, CalendarClock, Globe2, Lock, MapPin, Pencil, Send, ShieldCheck,
  Trash2, Undo2, Users, Wallet,
} from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '../../components/ui/button';
import { Card } from '../../components/ui/card';
import { Skeleton } from '../../components/ui/skeleton';
import { TrustBadge } from '../../components/blocks/TrustBadge';
import { ReportButton } from '../../components/blocks/ReportButton';
import { CompanyGateNotice } from '../../components/blocks/CompanyGateNotice';
import { AnswerStatusBadge, RequestStatusBadge, RequestTypeBadge } from '../../components/requests/RequestBadges';
import { AnswerForm } from '../../components/requests/AnswerForm';
import { RequestAnswers } from '../../components/requests/RequestAnswers';
import { RequestRatings } from '../../components/requests/RequestRatings';
import { MessageButton } from '../../components/messaging/MessageButton';
import { useAuthContext } from '../../contexts/AuthContext';
import { useErrorHandler } from '../../hooks/useErrorHandler';
import { requestService } from '../../services/requestService';
import type { MarketRequest } from '../../types/requests';
import { LISTED_STATUSES } from '../../types/requests';
import { isSecurity } from '../../utils/userTypes';
import { AUDIENCES, REQUEST_LANGUAGES, compensationLabel, deadlineLabel, placesLabel } from '../../utils/requests';

const ENDED = ['closed', 'feedback_completed', 'cancelled', 'rejected'];

/** A button that asks "Are you sure?" in place before doing something that can't be undone. */
function ConfirmButton({ label, confirmLabel, question, icon, onConfirm, pending, destructive = false }: {
  label: string; confirmLabel: string; question: string; icon: ReactNode;
  onConfirm: () => void; pending: boolean; destructive?: boolean;
}) {
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return (
      <Button variant="outline" className="w-full cursor-pointer" onClick={() => setAsking(true)} disabled={pending}>
        {icon} {label}
      </Button>
    );
  }
  return (
    <div className="rounded-lg border border-border p-3 space-y-2" role="alertdialog" aria-label={question}>
      <p className="text-sm">{question}</p>
      <div className="flex gap-2">
        <Button size="sm" variant={destructive ? 'destructive' : 'default'} className="cursor-pointer" disabled={pending}
                onClick={() => { onConfirm(); setAsking(false); }}>
          {confirmLabel}
        </Button>
        <Button size="sm" variant="ghost" className="cursor-pointer" onClick={() => setAsking(false)}>Keep it</Button>
      </div>
    </div>
  );
}

function Detail({ icon, label, children }: { icon: ReactNode; label: string; children: ReactNode }) {
  return (
    <div className="flex gap-3">
      <span className="text-muted-foreground mt-0.5" aria-hidden="true">{icon}</span>
      <div>
        <dt className="text-xs uppercase tracking-wide text-muted-foreground">{label}</dt>
        <dd className="text-sm font-medium">{children}</dd>
      </div>
    </div>
  );
}

/** What the author can do at each stage, with Security's note when there is one. */
function AuthorPanel({ request }: { request: MarketRequest }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { handleError } = useErrorHandler();
  const refresh = () => queryClient.invalidateQueries({ queryKey: ['requests'] });

  const submit = useMutation({
    mutationFn: () => requestService.submit(request.id),
    onSuccess: (updated) => {
      toast.success(updated.status === 'open' ? 'Your Request is on the marketplace' : 'Sent to the Security check',
        { description: updated.status === 'open' ? undefined : 'You will hear back from the VOCHE Team.' });
      refresh();
    },
    onError: (error) => handleError(error, 'Your Request could not be sent.'),
  });
  const close = useMutation({
    mutationFn: () => requestService.close(request.id),
    onSuccess: () => { toast.success('Your Request no longer takes answers'); refresh(); },
    onError: (error) => handleError(error, 'Your Request could not be closed.'),
  });
  const cancel = useMutation({
    mutationFn: () => requestService.cancel(request.id),
    onSuccess: () => { toast.success('Your Request was cancelled. Everyone who answered has been told.'); refresh(); },
    onError: (error) => handleError(error, 'Your Request could not be cancelled.'),
  });
  const remove = useMutation({
    mutationFn: () => requestService.deleteDraft(request.id),
    onSuccess: () => { toast.success('Draft deleted'); refresh(); navigate('/requests?tab=mine'); },
    onError: (error) => handleError(error, 'The draft could not be deleted.'),
  });
  const pending = submit.isPending || close.isPending || cancel.isPending || remove.isPending;
  const status = request.status;
  const listed = LISTED_STATUSES.includes(status);

  return (
    <Card className="p-5 space-y-4">
      <div className="space-y-1">
        <p className="text-xs uppercase tracking-wide text-muted-foreground">Your Request</p>
        <RequestStatusBadge status={status} />
      </div>

      {status === 'draft' && <p className="text-sm text-muted-foreground">Only you can see this draft until you send it.</p>}
      {status === 'pending_security_check' && (
        <p className="text-sm text-muted-foreground">
          The VOCHE Team checks Requests that involve patients, payment or companies. You'll be told when they decide.
        </p>
      )}
      {request.security_note && ['changes_requested', 'rejected', 'open', 'responses_received', 'matched'].includes(status) && (
        <div className="rounded-lg bg-muted/60 p-3 text-sm space-y-1">
          <p className="font-semibold flex items-center gap-1.5"><ShieldCheck size={15} aria-hidden="true" /> Note from the VOCHE Team</p>
          <p className="whitespace-pre-line">{request.security_note}</p>
        </div>
      )}

      <div className="space-y-2">
        {request.can_edit && (
          <Button asChild variant="outline" className="w-full cursor-pointer">
            <Link to={`/requests/${request.id}/edit`}><Pencil /> Edit</Link>
          </Button>
        )}
        {request.can_edit && (
          <Button className="w-full cursor-pointer" disabled={pending} onClick={() => submit.mutate()}>
            <Send /> {status === 'changes_requested' ? 'Send again' : 'Send'}
          </Button>
        )}
        {listed && (
          <ConfirmButton label="Stop taking answers" confirmLabel="Close it" icon={<Lock />} pending={pending}
                         question="Close this Request? Answers still waiting won't be chosen, and their authors will be told."
                         onConfirm={() => close.mutate()} />
        )}
        {status === 'draft' && (
          <ConfirmButton label="Delete draft" confirmLabel="Delete" icon={<Trash2 />} pending={pending} destructive
                         question="Delete this draft? This can't be undone." onConfirm={() => remove.mutate()} />
        )}
        {status !== 'draft' && !ENDED.includes(status) && (
          <ConfirmButton label="Cancel Request" confirmLabel="Cancel it" icon={<Ban />} pending={pending} destructive
                         question="Cancel this Request? Everyone who answered will be told, and it can't be reopened."
                         onConfirm={() => cancel.mutate()} />
        )}
      </div>
    </Card>
  );
}

/** For everyone else: answer it, or see where their answer stands. */
function ResponderPanel({ request }: { request: MarketRequest }) {
  const queryClient = useQueryClient();
  const { handleError } = useErrorHandler();
  const withdraw = useMutation({
    mutationFn: () => requestService.withdraw(request.id, request.my_response_id as string),
    onSuccess: () => { toast.success('Your answer was withdrawn'); queryClient.invalidateQueries({ queryKey: ['requests'] }); },
    onError: (error) => handleError(error, 'Your answer could not be withdrawn.'),
  });
  const listed = LISTED_STATUSES.includes(request.status);
  const status = request.my_response_status;

  if (status) {
    const canWithdraw = listed && (status === 'submitted' || status === 'matched');
    return (
      <Card className="p-5 space-y-3">
        <p className="text-xs uppercase tracking-wide text-muted-foreground">Your answer</p>
        <AnswerStatusBadge status={status} />
        <p className="text-sm text-muted-foreground">
          {status === 'submitted' && 'The author has your answer. You will be told when they choose.'}
          {status === 'matched' && (ENDED.includes(request.status)
            ? 'You were matched. Once it has closed, rate how it went below.'
            : 'You were matched. The author will be in touch through VOCHE.')}
          {status === 'declined' && 'Your answer wasn\'t chosen this time. Thank you for answering.'}
          {status === 'withdrawn' && 'You withdrew your answer.'}
        </p>
        {status !== 'withdrawn' && request.posted_by?.id && (
          <MessageButton userId={request.posted_by.id} requestId={request.id} label="Message the author" className="w-full" />
        )}
        <Link to="/requests?tab=answers" className="text-sm font-medium text-primary-color hover:underline">See all my answers</Link>
        {canWithdraw && (
          <ConfirmButton label="Withdraw my answer" confirmLabel="Withdraw" icon={<Undo2 />} pending={withdraw.isPending} destructive
                         question={status === 'matched'
                           ? 'Withdraw your answer? Your place will be offered to someone else.'
                           : 'Withdraw your answer? You can\'t answer this Request again.'}
                         onConfirm={() => withdraw.mutate()} />
        )}
      </Card>
    );
  }

  if (request.can_respond) {
    return (
      <Card className="p-5 space-y-4">
        <h2 className="text-lg font-bold">{request.is_offering ? 'Ask to take part' : 'Answer this Request'}</h2>
        <AnswerForm requestId={request.id} offering={request.is_offering} />
      </Card>
    );
  }

  return (
    <div className="space-y-3">
      <CompanyGateNotice />
      {request.respond_blocked_reason && (
        <Card className="p-5 text-sm text-muted-foreground flex gap-2">
          <Lock size={16} className="shrink-0 mt-0.5" aria-hidden="true" /> {request.respond_blocked_reason}
        </Card>
      )}
    </div>
  );
}

export default function RequestDetail() {
  const { id = '' } = useParams();
  const { user } = useAuthContext();
  const { data: request, isLoading, isError, error } = useQuery({
    queryKey: ['requests', 'detail', id],
    queryFn: () => requestService.get(id),
    enabled: Boolean(id),
    retry: false,
  });

  if (isLoading) {
    return (
      <div className="grid lg:grid-cols-3 gap-6 pb-12">
        <Skeleton className="h-96 lg:col-span-2 rounded-2xl" />
        <Skeleton className="h-64 rounded-2xl" />
      </div>
    );
  }
  if (isError || !request) {
    const status = (error as { status?: number } | null)?.status;
    return (
      <Card className="p-10 text-center space-y-3 max-w-xl mx-auto">
        <AlertTriangle className="mx-auto text-muted-foreground" aria-hidden="true" />
        <p className="font-semibold">{status === 401 ? 'Sign in to see this Request' : 'This Request isn\'t available'}</p>
        <p className="text-sm text-muted-foreground">It may have been removed, or it is meant for another audience.</p>
        <Button asChild variant="outline"><Link to="/requests"><ArrowLeft /> Back to Requests</Link></Button>
      </Card>
    );
  }

  const staff = isSecurity(user);
  const pay = compensationLabel(request);
  const deadline = deadlineLabel(request.deadline_at);
  const showRatings = ['closed', 'feedback_completed'].includes(request.status)
    && (request.is_mine || request.my_response_status === 'matched' || staff);

  return (
    <div className="space-y-6 pb-12">
      <Link to="/requests" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft size={16} /> Requests
      </Link>

      <div className="grid lg:grid-cols-3 gap-6 items-start">
        <div className="lg:col-span-2 space-y-6">
          <Card className="p-6 md:p-8 space-y-6">
            <div className="flex flex-wrap items-center gap-2">
              <RequestTypeBadge type={request.request_type} />
              <TrustBadge label={request.trust_label} />
              {(!LISTED_STATUSES.includes(request.status) || request.is_mine || staff) && <RequestStatusBadge status={request.status} />}
              {!request.is_mine && <ReportButton type="request" id={request.id} iconOnly className="ml-auto" />}
            </div>

            <div className="space-y-2">
              <h1 className="text-2xl md:text-3xl font-bold leading-tight">{request.title}</h1>
              <p className="text-sm text-muted-foreground flex flex-wrap items-center gap-2">
                {request.organisation ? (
                  <>
                    <Building2 size={15} aria-hidden="true" /> {request.organisation.org_name}
                    <TrustBadge label={request.organisation.trust_label} />
                    {request.posted_by && <span>· posted by {request.posted_by.display_name}</span>}
                  </>
                ) : request.posted_by ? (
                  <>Posted by {request.posted_by.display_name} <TrustBadge label={request.posted_by.trust_label} /></>
                ) : null}
                {!request.is_mine && request.posted_by?.id && <ReportButton type="user" id={request.posted_by.id} iconOnly />}
              </p>
            </div>

            {request.is_sponsored && (
              <div className="rounded-xl border border-amber-500/40 bg-amber-500/5 p-4 text-sm space-y-1">
                <p className="font-semibold">Sponsored by a company</p>
                <p className="text-muted-foreground">
                  The VOCHE Team checked this Request before it opened. Companies can only reach patients and caregivers
                  through Requests like this one.
                </p>
                <p>
                  <span className="font-medium">Conflicts of interest:</span>{' '}
                  {request.organisation?.conflicts_of_interest?.trim() || 'the company has not declared any.'}
                </p>
              </div>
            )}

            <div className="space-y-2">
              <h2 className="font-bold">{request.is_offering ? 'What is offered' : 'What is needed'}</h2>
              <p className="whitespace-pre-line leading-relaxed">{request.description}</p>
            </div>

            {(request.offer_summary || pay || request.compensation_details) && (
              <div className="space-y-2">
                <h2 className="font-bold">{request.is_offering ? 'Details of the offer' : 'What you get'}</h2>
                {request.offer_summary && <p className="whitespace-pre-line">{request.offer_summary}</p>}
                {(pay || request.compensation_details) && (
                  <>
                    <p className="flex flex-wrap items-center gap-2">
                      <Wallet size={16} className="text-muted-foreground" aria-hidden="true" />
                      {pay && <span className="font-semibold">{pay}</span>}
                      {request.compensation_details && <span>{request.compensation_details}</span>}
                    </p>
                    <p className="text-xs text-muted-foreground">VOCHE records payment details but never handles payments.</p>
                  </>
                )}
              </div>
            )}

            <dl className="grid sm:grid-cols-2 gap-4 pt-2 border-t border-border">
              <Detail icon={<Users size={16} />} label="Who can answer">{AUDIENCES[request.audience]}</Detail>
              <Detail icon={<MapPin size={16} />} label="Where">{placesLabel(request.place_codes)}</Detail>
              <Detail icon={<Globe2 size={16} />} label="Language">{REQUEST_LANGUAGES[request.language]}</Detail>
              <Detail icon={<Users size={16} />} label={request.is_offering ? 'Places' : 'People needed'}>
                {request.matched_count} of {request.participants_needed} matched
              </Detail>
              {deadline && <Detail icon={<CalendarClock size={16} />} label="Deadline">{deadline}</Detail>}
            </dl>
          </Card>

          {request.is_mine && !['draft', 'pending_security_check', 'changes_requested', 'rejected'].includes(request.status) && (
            <RequestAnswers request={request} mode="author" />
          )}
          {!request.is_mine && staff && request.status !== 'pending_security_check' && (
            <RequestAnswers request={request} mode="staff" />
          )}
          {showRatings && <RequestRatings requestId={request.id} />}
        </div>

        <aside className="space-y-4 lg:sticky lg:top-24">
          {request.is_mine ? <AuthorPanel request={request} /> : <ResponderPanel request={request} />}
        </aside>
      </div>
    </div>
  );
}
