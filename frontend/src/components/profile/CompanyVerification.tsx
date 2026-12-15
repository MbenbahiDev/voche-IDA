import { useState, type FormEvent } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Loader2 } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '../ui/button';
import { Input } from '../ui/input';
import { Label } from '../ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../ui/select';
import { Skeleton } from '../ui/skeleton';
import { Textarea } from '../ui/textarea';
import { useErrorHandler } from '../../hooks/useErrorHandler';
import { verificationService } from '../../services/verificationService';
import { DocumentField } from './DocumentField';
import { VerificationState } from './VerificationState';

const empty = { organisation_id: '', role_title: '', registration_number: '', issuing_authority: '', conflicts_of_interest: '' };

/**
 * For industry accounts: ask the VOCHE team to verify you and the company you represent.
 */
export function CompanyVerification({ submitLabel = 'Send for review', onSubmitted }: {
  submitLabel?: string;
  onSubmitted?: () => void;
}) {
  const queryClient = useQueryClient();
  const { handleError } = useErrorHandler();
  const [form, setForm] = useState(empty);
  const [file, setFile] = useState<File | null>(null);
  const [sending, setSending] = useState(false);

  const mine = useQuery({ queryKey: ['verifications', 'mine'], queryFn: verificationService.getMine });
  const organisations = useQuery({ queryKey: ['organisations', 'options'], queryFn: verificationService.getOrganisations });

  if (mine.isLoading) return <Skeleton className="h-40 w-full" />;
  const request = mine.data?.company;
  if (request && (request.status === 'pending' || request.status === 'approved')) {
    return (
      <VerificationState request={request} approvedText={`You are verified for ${request.organisation_name}`}>
        <p className="text-sm text-muted-foreground">{request.role_title} at {request.organisation_name}</p>
      </VerificationState>
    );
  }

  const set = (key: keyof typeof empty) => (value: string) => setForm(prev => ({ ...prev, [key]: value }));
  const complete = !!file && !!form.organisation_id && form.role_title.trim().length >= 2
    && !!form.registration_number.trim() && form.issuing_authority.trim().length >= 2;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!complete || !file) return;
    const data = new FormData();
    Object.entries(form).forEach(([key, value]) => value.trim() && data.append(key, value.trim()));
    data.append('file', file);
    try {
      setSending(true);
      await verificationService.submitCompany(data);
      await queryClient.invalidateQueries({ queryKey: ['verifications', 'mine'] });
      toast.success('Sent for review', { description: 'The VOCHE team will check your details.' });
      setForm(empty);
      setFile(null);
      onSubmitted?.();
    } catch (error) {
      handleError(error, 'Could not send your details. Please try again.');
    } finally {
      setSending(false);
    }
  };

  return (
    <form onSubmit={submit} className="space-y-5">
      {request && <VerificationState request={request} approvedText="" />}
      <p className="text-sm text-muted-foreground">
        Industry accounts are checked before they can post or answer Requests and send messages.
        Patients and caregivers can only be reached through Requests the VOCHE team has approved.
      </p>
      <div className="grid md:grid-cols-2 gap-4">
        <div className="space-y-2 md:col-span-2">
          <Label htmlFor="company-org">Company you represent</Label>
          <Select value={form.organisation_id} onValueChange={set('organisation_id')}>
            <SelectTrigger id="company-org" className="bg-muted/30">
              <SelectValue placeholder={organisations.isLoading ? 'Loading...' : 'Choose your company'} />
            </SelectTrigger>
            <SelectContent>
              {(organisations.data ?? []).map(org => (
                <SelectItem key={org.org_id} value={org.org_id}>{org.org_name} ({org.country})</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <p className="text-xs text-muted-foreground">Not listed? Contact the VOCHE team to add it.</p>
        </div>
        <Field id="company-role" label="Your job" placeholder="e.g. Medical affairs lead" value={form.role_title} onChange={set('role_title')} maxLength={150} />
        <Field id="company-number" label="Staff or company registration number" placeholder="e.g. EMP-1234" value={form.registration_number} onChange={set('registration_number')} maxLength={100} />
        <Field id="company-authority" label="Issued by" placeholder="e.g. your company's HR department" value={form.issuing_authority} onChange={set('issuing_authority')} maxLength={255} />
        <div className="space-y-2 md:col-span-2">
          <Label htmlFor="company-coi">Conflicts of interest <span className="font-normal text-muted-foreground">(optional)</span></Label>
          <Textarea
            id="company-coi"
            value={form.conflicts_of_interest}
            onChange={e => set('conflicts_of_interest')(e.target.value)}
            maxLength={5000}
            rows={3}
            placeholder="Products, funding or partnerships people should know about"
            className="bg-muted/30 resize-none"
          />
        </div>
      </div>
      <DocumentField file={file} onChange={setFile} what="proof that you work there" />
      <Button type="submit" className="gap-2" disabled={!complete || sending}>
        {sending && <Loader2 size={16} className="animate-spin" />}
        {sending ? 'Sending...' : submitLabel}
      </Button>
    </form>
  );
}

function Field({ id, label, ...input }: {
  id: string; label: string; placeholder: string; value: string; onChange: (v: string) => void; maxLength: number;
}) {
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}</Label>
      <Input id={id} value={input.value} onChange={e => input.onChange(e.target.value)} placeholder={input.placeholder}
        maxLength={input.maxLength} required className="bg-muted/30" />
    </div>
  );
}
