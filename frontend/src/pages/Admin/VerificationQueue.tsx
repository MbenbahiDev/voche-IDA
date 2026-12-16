import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { AlertTriangle, BadgeCheck, Ban, CheckCircle2, FileText, Mail, XCircle } from 'lucide-react';
import { Button } from '../../components/ui/button';
import { Card } from '../../components/ui/card';
import { Checkbox } from '../../components/ui/checkbox';
import { useErrorHandler } from '../../hooks/useErrorHandler';
import {
  verificationService, type VerificationItem, type VerificationStatus, type VerificationTarget,
} from '../../services/verificationService';
import { DecisionDialog, EmptyState, LoadingCards, ToneBadge, type DecisionConfig } from './AdminParts';
import { formatDate, timeAgo, USER_TYPE_LABELS } from './adminUtils';
import { openPrivateFile } from '../../lib/privateLinks';

type Decision = 'approve' | 'reject' | 'revoke';

const KINDS: { value: VerificationTarget | 'all'; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'health_worker', label: 'Health workers' },
  { value: 'organisation', label: 'Organisations' },
  { value: 'corporate_rep', label: 'Company accounts' },
];

const KIND_LABEL: Record<VerificationTarget, string> = {
  health_worker: 'Health worker licence',
  organisation: 'Organisation',
  corporate_rep: 'Company account',
};

const WHAT_APPROVAL_DOES: Record<VerificationTarget, string> = {
  health_worker: 'They get the Verified health worker badge and can share resources.',
  organisation: 'It gets the Verified organisation badge, and its conflicts of interest are shown on everything it sponsors.',
  corporate_rep: 'They can post and answer Requests and send messages, once their company is verified too.',
};

function config(item: VerificationItem, decision: Decision): DecisionConfig {
  if (decision === 'approve') {
    return {
      title: `Approve this ${KIND_LABEL[item.target_type].toLowerCase()}?`,
      description: `${WHAT_APPROVAL_DOES[item.target_type]} They are told by notification and email.`,
      confirmLabel: 'Approve',
      reason: 'none',
    };
  }
  return decision === 'reject' ? {
    title: 'Reject this request?',
    description: 'They are told why by notification and email, and can send new documents.',
    confirmLabel: 'Reject',
    destructive: true,
    reason: 'required',
    reasonHint: 'For example: the document is blurry, or the number does not match',
  } : {
    title: 'Revoke this verification?',
    description: 'It loses its badge and verified status straight away. They are told why.',
    confirmLabel: 'Revoke',
    destructive: true,
    reason: 'required',
  };
}

/** Licences, organisations and company accounts waiting for Security. */
export default function VerificationQueue() {
  const queryClient = useQueryClient();
  const { handleError } = useErrorHandler();
  const [status, setStatus] = useState<VerificationStatus>('pending');
  const [kind, setKind] = useState<VerificationTarget | 'all'>('all');
  const [idaMember, setIdaMember] = useState<Record<string, boolean>>({});
  const [pending, setPending] = useState<{ item: VerificationItem; decision: Decision } | null>(null);

  const params = { status, ...(kind !== 'all' && { target_type: kind }) };
  const list = useQuery({ queryKey: ['admin', 'verifications', params], queryFn: () => verificationService.list(params) });

  const decide = useMutation({
    mutationFn: ({ item, decision, reason }: { item: VerificationItem; decision: Decision; reason: string }) =>
      verificationService.decide(item.verification_id, decision === 'approve'
        ? { decision: 'approved', ...(item.target_type === 'organisation' && { is_ida_member: !!idaMember[item.verification_id] }) }
        : { decision: decision === 'reject' ? 'rejected' : 'revoked', notes: reason }),
    onSuccess: () => {
      toast.success('Saved. They have been notified.');
      setPending(null);
      queryClient.invalidateQueries({ queryKey: ['admin'] });
    },
    onError: (err) => handleError(err, 'Could not save the decision.'),
  });

  const viewDocument = async (item: VerificationItem) => {
    try {
      await openPrivateFile(() => verificationService.getDocumentLink(item.verification_id));
    } catch (err) {
      handleError(err, 'Could not open the document.');
    }
  };

  const pill = (active: boolean) => `px-4 py-1.5 rounded-full text-sm font-medium transition-colors cursor-pointer ${
    active ? 'bg-primary-color text-white' : 'text-muted-foreground hover:text-foreground'}`;
  const items = list.data ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <div className="inline-flex rounded-full border border-[hsl(var(--border))] p-1" role="tablist" aria-label="Status">
          {(['pending', 'approved'] as const).map(value => (
            <button key={value} role="tab" aria-selected={status === value} onClick={() => setStatus(value)} className={pill(status === value)}>
              {value === 'pending' ? 'To review' : 'Approved'}
            </button>
          ))}
        </div>
        <div className="inline-flex flex-wrap rounded-full border border-[hsl(var(--border))] p-1" role="tablist" aria-label="Kind">
          {KINDS.map(({ value, label }) => (
            <button key={value} role="tab" aria-selected={kind === value} onClick={() => setKind(value)} className={pill(kind === value)}>
              {label}
            </button>
          ))}
        </div>
      </div>

      {list.isLoading ? <LoadingCards /> : list.isError ? (
        <EmptyState icon={<AlertTriangle size={22} />} title="Could not load the verifications" text="Check your connection and try again." />
      ) : items.length === 0 ? (
        <EmptyState icon={<BadgeCheck size={22} />} title={status === 'pending' ? 'Nothing waiting' : 'No approved verifications'}
          text="Licences, organisations and company accounts sent for verification appear here." />
      ) : items.map(item => (
        <Card key={item.verification_id} className="p-5 space-y-4">
          <div className="flex flex-wrap items-start gap-3">
            <div className="space-y-1">
              <div className="flex flex-wrap items-center gap-2">
                <ToneBadge tone="blue">{KIND_LABEL[item.target_type]}</ToneBadge>
                {item.organisation_name && <span className="font-semibold text-lg">{item.organisation_name}</span>}
              </div>
              <p className={item.organisation_name ? 'text-sm' : 'font-semibold text-lg'}>
                {item.target_type === 'organisation' ? 'Sent by ' : ''}{item.display_name || 'Unnamed member'}
                {item.user_type && <span className="text-muted-foreground"> ({USER_TYPE_LABELS[item.user_type] ?? item.user_type})</span>}
              </p>
              {item.email && <p className="text-sm text-muted-foreground flex items-center gap-1.5"><Mail size={14} /> {item.email}</p>}
            </div>
            <span className="text-xs text-muted-foreground ml-auto" title={formatDate(item.created_at)}>
              Sent {timeAgo(item.created_at)}
            </span>
          </div>

          <dl className="grid sm:grid-cols-2 gap-x-6 gap-y-2 text-sm">
            <Detail label={item.target_type === 'health_worker' ? 'Licence number' : 'Registration number'} value={item.license_number} />
            {item.target_type === 'health_worker' ? (
              <>
                <Detail label="Specialization" value={item.specialization} />
                <Detail label="Institution" value={item.institution} />
                <Detail label="Country" value={[item.country, item.issuing_region].filter(Boolean).join(', ')} />
                {item.expiration_date && <Detail label="Expires" value={formatDate(item.expiration_date, false)} />}
              </>
            ) : (
              <>
                <Detail label="Issued by" value={item.issuing_authority} />
                {item.role_title && <Detail label="Their job" value={item.role_title} />}
                <div className="sm:col-span-2"><Detail label="Conflicts of interest" value={item.conflicts_of_interest || 'None given'} /></div>
              </>
            )}
          </dl>

          <div className="flex flex-wrap items-center gap-2">
            {item.has_document ? (
              <Button size="sm" variant="outline" className="gap-1.5" onClick={() => viewDocument(item)}>
                <FileText size={14} /> View document
              </Button>
            ) : <ToneBadge tone="amber">No document uploaded</ToneBadge>}
            {item.status === 'pending' ? (
              <>
                {item.target_type === 'organisation' && (
                  <label className="flex items-center gap-2 text-sm ml-auto cursor-pointer">
                    <Checkbox
                      checked={!!idaMember[item.verification_id]}
                      onCheckedChange={(checked) => setIdaMember(prev => ({ ...prev, [item.verification_id]: checked === true }))}
                    />
                    IDA member
                  </label>
                )}
                <Button size="sm" className={`gap-1.5 ${item.target_type === 'organisation' ? '' : 'ml-auto'}`} onClick={() => setPending({ item, decision: 'approve' })}>
                  <CheckCircle2 size={14} /> Approve
                </Button>
                <Button size="sm" variant="outline" className="gap-1.5 text-destructive" onClick={() => setPending({ item, decision: 'reject' })}>
                  <XCircle size={14} /> Reject
                </Button>
              </>
            ) : (
              <>
                <span className="text-sm text-muted-foreground ml-auto">
                  Approved {item.reviewed_at ? formatDate(item.reviewed_at) : ''}{item.is_ida_member ? ' · IDA member' : ''}
                </span>
                <Button size="sm" variant="outline" className="gap-1.5 text-destructive" onClick={() => setPending({ item, decision: 'revoke' })}>
                  <Ban size={14} /> Revoke
                </Button>
              </>
            )}
          </div>
        </Card>
      ))}

      <DecisionDialog
        config={pending ? config(pending.item, pending.decision) : null}
        pending={decide.isPending}
        onCancel={() => setPending(null)}
        onConfirm={({ reason }) => pending && decide.mutate({ ...pending, reason })}
      />
    </div>
  );
}

function Detail({ label, value }: { label: string; value?: string | null }) {
  return (
    <div>
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="font-medium break-words">{value || 'Not given'}</dd>
    </div>
  );
}
