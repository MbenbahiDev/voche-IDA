import { useState, type FormEvent } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Building2, Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '../ui/button';
import { Card } from '../ui/card';
import { Input } from '../ui/input';
import { Label } from '../ui/label';
import { Textarea } from '../ui/textarea';
import { TrustBadge } from '../blocks/TrustBadge';
import { useErrorHandler } from '../../hooks/useErrorHandler';
import { verificationService, type ManagedOrganisation } from '../../services/verificationService';
import { DocumentField } from './DocumentField';
import { VerificationState } from './VerificationState';

/**
 * The organisations the user runs (as an approved admin or moderator), with their verification.
 * Shows nothing if they run none.
 */
export function OrganisationVerification() {
  const mine = useQuery({ queryKey: ['verifications', 'mine'], queryFn: verificationService.getMine });
  const organisations = mine.data?.organisations ?? [];
  if (!organisations.length) return null;

  return (
    <div className="space-y-4">
      {organisations.map(org => <OrganisationCard key={org.org_id} org={org} />)}
    </div>
  );
}

function OrganisationCard({ org }: { org: ManagedOrganisation }) {
  const request = org.latest_request;
  const canSend = org.verification_status === 'unverified' || org.verification_status === 'rejected';

  return (
    <Card className="p-6 border-border/60 shadow-sm space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <Building2 size={18} className="text-primary-color" aria-hidden="true" />
        <h3 className="text-lg font-bold mr-1">{org.org_name}</h3>
        <TrustBadge label={org.trust_label} />
        {org.is_ida_member && (
          <span className="inline-flex items-center rounded-full border border-current/20 px-2 py-0.5 text-xs font-semibold trust-blue">
            IDA member
          </span>
        )}
      </div>
      {org.conflicts_of_interest && (
        <p className="text-sm">
          <span className="text-muted-foreground">Conflicts of interest, shown on everything it sponsors: </span>
          {org.conflicts_of_interest}
        </p>
      )}
      {request && !canSend && <VerificationState request={request} approvedText={`${org.org_name} is verified`} />}
      {canSend && <OrganisationForm org={org} />}
    </Card>
  );
}

function OrganisationForm({ org }: { org: ManagedOrganisation }) {
  const queryClient = useQueryClient();
  const { handleError } = useErrorHandler();
  const [number, setNumber] = useState('');
  const [authority, setAuthority] = useState('');
  const [conflicts, setConflicts] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [sending, setSending] = useState(false);
  const complete = !!file && !!number.trim() && authority.trim().length >= 2;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!complete || !file) return;
    const data = new FormData();
    data.append('registration_number', number.trim());
    data.append('issuing_authority', authority.trim());
    if (conflicts.trim()) data.append('conflicts_of_interest', conflicts.trim());
    data.append('file', file);
    try {
      setSending(true);
      await verificationService.submitOrganisation(org.org_id, data);
      await queryClient.invalidateQueries({ queryKey: ['verifications', 'mine'] });
      toast.success('Sent for review', { description: `The VOCHE team will check ${org.org_name}.` });
    } catch (error) {
      handleError(error, 'Could not send the documents. Please try again.');
    } finally {
      setSending(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-4">
      {org.latest_request && <VerificationState request={org.latest_request} approvedText="" />}
      <p className="text-sm text-muted-foreground">
        Verified organisations show the Verified organisation badge. Send its official registration for review.
      </p>
      <div className="grid md:grid-cols-2 gap-4">
        <div className="space-y-2">
          <Label htmlFor={`reg-${org.org_id}`}>Registration number</Label>
          <Input id={`reg-${org.org_id}`} value={number} onChange={e => setNumber(e.target.value)} maxLength={100}
            placeholder="e.g. CPR/2019/12345" required className="bg-muted/30" />
        </div>
        <div className="space-y-2">
          <Label htmlFor={`authority-${org.org_id}`}>Registered with</Label>
          <Input id={`authority-${org.org_id}`} value={authority} onChange={e => setAuthority(e.target.value)} maxLength={255}
            placeholder="e.g. Kenya Business Registration Service" required className="bg-muted/30" />
        </div>
        <div className="space-y-2 md:col-span-2">
          <Label htmlFor={`coi-${org.org_id}`}>Conflicts of interest <span className="font-normal text-muted-foreground">(optional)</span></Label>
          <Textarea id={`coi-${org.org_id}`} value={conflicts} onChange={e => setConflicts(e.target.value)} maxLength={5000} rows={3}
            placeholder="Funding, products or partnerships people should know about. Shown on everything your organisation sponsors."
            className="bg-muted/30 resize-none" />
        </div>
      </div>
      <DocumentField file={file} onChange={setFile} what="the registration document" />
      <Button type="submit" className="gap-2" disabled={!complete || sending}>
        {sending && <Loader2 size={16} className="animate-spin" />}
        {sending ? 'Sending...' : 'Send for review'}
      </Button>
    </form>
  );
}
