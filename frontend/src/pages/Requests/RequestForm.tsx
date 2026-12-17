import { useEffect, useState, type ReactNode } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, ArrowRight, Check, Loader2, Save, Send, ShieldCheck } from 'lucide-react';
import { toast } from 'sonner';
import { Button } from '../../components/ui/button';
import { Card } from '../../components/ui/card';
import { Input } from '../../components/ui/input';
import { Label } from '../../components/ui/label';
import { Textarea } from '../../components/ui/textarea';
import { Skeleton } from '../../components/ui/skeleton';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../../components/ui/select';
import { CompanyGateNotice } from '../../components/blocks/CompanyGateNotice';
import { RequestTypeBadge } from '../../components/requests/RequestBadges';
import { useAuthContext } from '../../contexts/AuthContext';
import { useErrorHandler } from '../../hooks/useErrorHandler';
import { requestService } from '../../services/requestService';
import { verificationService } from '../../services/verificationService';
import type { Audience, Language } from '../../types/blocks';
import type { MarketRequest, RequestFields, RequestType } from '../../types/requests';
import {
  AUDIENCES, OFFERING_TYPES, REQUEST_LANGUAGES, REQUEST_TYPES, SEEKING_TYPES, compensationLabel, needsSecurityCheck,
  parsePlaces, placesLabel,
} from '../../utils/requests';
import { cn } from '../../lib/utils';

/** What the form holds: text as typed, turned into RequestFields when saving. */
interface Draft {
  request_type: RequestType | null;
  title: string;
  description: string;
  participants_needed: string;
  deadline: string; // datetime-local
  audience: Audience;
  language: Language;
  places: string;
  organisation_id: string; // '' for none
  offer_summary: string;
  amount: string;
  currency: string;
  compensation_details: string;
}

const EMPTY: Draft = {
  request_type: null, title: '', description: '', participants_needed: '1', deadline: '',
  audience: 'everyone', language: 'en', places: '', organisation_id: '',
  offer_summary: '', amount: '', currency: '', compensation_details: '',
};

const STEPS = ['Type', 'About it', 'Who and where', 'What is offered', 'Check and send'];

// Same rule as the backend: KE, US-CA, EAST_AFRICA
const PLACE_CODE = /^([A-Z]{2}(-[A-Z0-9]{1,3})?|[A-Z]{4,}(_[A-Z]+)*)$/;

function toLocalInput(iso?: string | null): string {
  if (!iso) return '';
  const date = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function fromRequest(request: MarketRequest): Draft {
  return {
    request_type: request.request_type,
    title: request.title,
    description: request.description,
    participants_needed: String(request.participants_needed),
    deadline: toLocalInput(request.deadline_at),
    audience: request.audience,
    language: request.language,
    places: request.place_codes.join(', '),
    organisation_id: request.organisation?.org_id ?? '',
    offer_summary: request.offer_summary ?? '',
    amount: request.compensation_amount === null || request.compensation_amount === undefined ? '' : String(request.compensation_amount),
    currency: request.compensation_currency ?? '',
    compensation_details: request.compensation_details ?? '',
  };
}

function toFields(draft: Draft, topicIds: string[]): RequestFields {
  return {
    request_type: draft.request_type as RequestType,
    title: draft.title.trim(),
    description: draft.description.trim(),
    audience: draft.audience,
    language: draft.language,
    place_codes: parsePlaces(draft.places),
    topic_ids: topicIds,
    offer_summary: draft.offer_summary.trim() || null,
    compensation_amount: draft.amount.trim() === '' ? null : Number(draft.amount),
    compensation_currency: draft.currency.trim().toUpperCase() || null,
    compensation_details: draft.compensation_details.trim() || null,
    participants_needed: Number(draft.participants_needed) || 1,
    deadline_at: draft.deadline ? new Date(draft.deadline).toISOString() : null,
    organisation_id: draft.organisation_id || null,
  };
}

/** Problems with each step, in words the author can act on. Empty when the step is fine. */
function problems(draft: Draft, step: number): string[] {
  const found: string[] = [];
  if (step === 0 && !draft.request_type) found.push('Choose what kind of Request this is.');
  if (step === 1) {
    if (draft.title.trim().length < 5) found.push('Give it a title of at least 5 characters.');
    if (draft.description.trim().length < 20) found.push('Describe it in at least 20 characters.');
    const needed = Number(draft.participants_needed);
    if (!Number.isInteger(needed) || needed < 1 || needed > 10000) found.push('The number of people must be between 1 and 10000.');
    if (draft.deadline && new Date(draft.deadline).getTime() <= Date.now()) found.push('The deadline must be in the future.');
  }
  if (step === 2) {
    const bad = parsePlaces(draft.places).filter(code => code.length > 20 || !PLACE_CODE.test(code));
    if (bad.length) found.push(`${bad.join(', ')} ${bad.length === 1 ? 'is not a place code' : 'are not place codes'}. Use codes like KE, US-CA or EAST_AFRICA.`);
  }
  if (step === 3) {
    if (draft.amount.trim() !== '') {
      const amount = Number(draft.amount);
      if (Number.isNaN(amount) || amount < 0 || amount > 1_000_000) found.push('The amount must be between 0 and 1,000,000.');
      if (!/^[A-Za-z]{3}$/.test(draft.currency.trim())) found.push('Give the currency of the amount as 3 letters, for example USD or KES.');
    } else if (draft.currency.trim() && !/^[A-Za-z]{3}$/.test(draft.currency.trim())) {
      found.push('The currency must be 3 letters, for example USD or KES.');
    }
  }
  return found;
}

function Field({ id, label, hint, optional, children }: { id: string; label: string; hint?: string; optional?: boolean; children: ReactNode }) {
  return (
    <div className="space-y-2">
      <Label htmlFor={id}>{label}{optional && <span className="text-muted-foreground font-normal"> (optional)</span>}</Label>
      {children}
      {hint && <p id={`${id}-hint`} className="text-xs text-muted-foreground">{hint}</p>}
    </div>
  );
}

export default function RequestForm() {
  const { id } = useParams();
  const editing = Boolean(id);
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { user, isAuthenticated, openAuthModal } = useAuthContext();
  const { handleError } = useErrorHandler();
  const [draft, setDraft] = useState<Draft>(EMPTY);
  const [step, setStep] = useState(0);
  const [showProblems, setShowProblems] = useState(false);
  const set = (change: Partial<Draft>) => setDraft(current => ({ ...current, ...change }));

  const existing = useQuery({
    queryKey: ['requests', 'detail', id],
    queryFn: () => requestService.get(id as string),
    enabled: editing && isAuthenticated,
    retry: false,
  });
  useEffect(() => {
    if (existing.data) setDraft(fromRequest(existing.data));
  }, [existing.data]);

  // Organisations the member runs: they can post for one of them
  const mine = useQuery({ queryKey: ['verifications', 'mine'], queryFn: verificationService.getMine, enabled: isAuthenticated });
  const organisations = mine.data?.organisations ?? [];
  const chosenOrg = organisations.find(org => org.org_id === draft.organisation_id);
  const corporate = user?.user_type === 'industry' || chosenOrg?.org_type === 'corporate';

  const save = useMutation({
    mutationFn: async (send: boolean) => {
      const fields = toFields(draft, existing.data?.topic_ids ?? []);
      const saved = editing ? await requestService.update(id as string, fields) : await requestService.create(fields);
      return send ? requestService.submit(saved.id) : saved;
    },
    onSuccess: (saved, send) => {
      queryClient.invalidateQueries({ queryKey: ['requests'] });
      if (!send) toast.success('Draft saved', { description: 'Only you can see it until you send it.' });
      else if (saved.status === 'open') toast.success('Your Request is on the marketplace');
      else toast.success('Sent to the Security check', { description: 'The VOCHE Team will look at it and let you know.' });
      navigate(`/requests/${saved.id}`);
    },
    onError: (error) => handleError(error, 'Your Request could not be saved.'),
  });

  if (!isAuthenticated) {
    return (
      <Card className="p-10 text-center space-y-3 max-w-xl mx-auto">
        <p className="font-semibold">Sign in to post a Request</p>
        <Button className="cursor-pointer" onClick={() => openAuthModal('Sign in to your Voche account to post a Request.')}>Sign in</Button>
      </Card>
    );
  }
  if (editing && existing.isLoading) {
    return <Skeleton className="h-96 max-w-3xl mx-auto rounded-2xl" />;
  }
  if (editing && (existing.isError || (existing.data && !existing.data.can_edit))) {
    return (
      <Card className="p-10 text-center space-y-3 max-w-xl mx-auto">
        <p className="font-semibold">This Request can't be changed</p>
        <p className="text-sm text-muted-foreground">Only drafts and Requests the VOCHE Team sent back for changes can be edited.</p>
        <Button asChild variant="outline"><Link to={id ? `/requests/${id}` : '/requests'}><ArrowLeft /> Back</Link></Button>
      </Card>
    );
  }

  const stepProblems = problems(draft, step);
  const allProblems = [0, 1, 2, 3].flatMap(s => problems(draft, s));
  const offering = draft.request_type ? REQUEST_TYPES[draft.request_type].offering : false;
  const fields = toFields(draft, []);
  const checked = needsSecurityCheck(fields, corporate);

  const next = () => {
    if (stepProblems.length) {
      setShowProblems(true);
      return;
    }
    setShowProblems(false);
    setStep(s => Math.min(s + 1, STEPS.length - 1));
  };

  const typeButton = (type: RequestType) => {
    const info = REQUEST_TYPES[type];
    const Icon = info.icon;
    const selected = draft.request_type === type;
    return (
      <button
        key={type}
        type="button"
        role="radio"
        aria-checked={selected}
        aria-label={`${info.label}: ${info.hint}`}
        onClick={() => set({ request_type: type })}
        className={cn(
          'text-left rounded-xl border p-4 flex gap-3 cursor-pointer transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
          selected ? 'border-primary-color bg-primary-color/5' : 'border-border hover:bg-muted/50',
        )}
      >
        <Icon size={20} className="shrink-0 mt-0.5 text-teal-700 dark:text-teal-300" aria-hidden="true" />
        <span>
          <span className="block font-semibold">{info.label}</span>
          <span className="block text-sm text-muted-foreground">{info.hint}</span>
        </span>
        {selected && <Check size={18} className="ml-auto shrink-0 text-primary-color" aria-hidden="true" />}
      </button>
    );
  };

  return (
    <div className="max-w-3xl mx-auto space-y-6 pb-12">
      <Link to={editing ? `/requests/${id}` : '/requests'} className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft size={16} /> {editing ? 'Back to the Request' : 'Requests'}
      </Link>
      <div>
        <h1 className="text-3xl font-bold">{editing ? 'Edit your Request' : 'Post a Request'}</h1>
        <p className="text-muted-foreground">Ask for what you need, or offer what you can give. Once it has a title and a description, you can save it as a draft.</p>
      </div>

      <CompanyGateNotice />

      <ol className="flex flex-wrap gap-2" aria-label="Steps">
        {STEPS.map((label, index) => (
          <li key={label}>
            <button
              type="button"
              onClick={() => index < step && setStep(index)}
              disabled={index > step}
              aria-current={index === step ? 'step' : undefined}
              className={cn(
                'rounded-full px-3 py-1 text-xs font-semibold border',
                index === step ? 'bg-primary-color text-white border-primary-color'
                  : index < step ? 'border-primary-color text-primary-color cursor-pointer' : 'border-border text-muted-foreground',
              )}
            >
              {index + 1}. {label}
            </button>
          </li>
        ))}
      </ol>

      <Card className="p-6 space-y-6">
        {step === 0 && (
          <div className="space-y-5">
            <div role="radiogroup" aria-labelledby="seeking-heading" className="space-y-3">
              <h2 id="seeking-heading" className="font-bold">I'm looking for…</h2>
              <div className="grid sm:grid-cols-2 gap-3">{SEEKING_TYPES.map(typeButton)}</div>
            </div>
            <div role="radiogroup" aria-labelledby="offering-heading" className="space-y-3">
              <h2 id="offering-heading" className="font-bold">I'm offering…</h2>
              <div className="grid sm:grid-cols-2 gap-3">{OFFERING_TYPES.map(typeButton)}</div>
            </div>
          </div>
        )}

        {step === 1 && (
          <div className="space-y-5">
            <Field id="title" label="Title" hint="A short line that says what this is.">
              <Input id="title" maxLength={255} value={draft.title} onChange={e => set({ title: e.target.value })}
                     placeholder={offering ? 'Mentoring for young TB advocates' : '10 patients to review an HIV leaflet'} />
            </Field>
            <Field id="description" label="Description"
                   hint="What it involves, how long it takes, and anything people should know before answering.">
              <Textarea id="description" rows={8} maxLength={10000} value={draft.description}
                        onChange={e => set({ description: e.target.value })} />
            </Field>
            <div className="grid sm:grid-cols-2 gap-4">
              <Field id="needed" label={offering ? 'Places' : 'People needed'} hint="It closes once this many people are matched.">
                <Input id="needed" type="number" min={1} max={10000} value={draft.participants_needed}
                       onChange={e => set({ participants_needed: e.target.value })} />
              </Field>
              <Field id="deadline" label="Deadline" optional hint="It closes automatically at this time.">
                <Input id="deadline" type="datetime-local" value={draft.deadline} onChange={e => set({ deadline: e.target.value })} />
              </Field>
            </div>
          </div>
        )}

        {step === 2 && (
          <div className="space-y-5">
            <div className="grid sm:grid-cols-2 gap-4">
              <Field id="audience" label="Who can answer">
                <Select value={draft.audience} onValueChange={v => set({ audience: v as Audience })}>
                  <SelectTrigger id="audience"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {(Object.keys(AUDIENCES) as Audience[]).map(a => <SelectItem key={a} value={a}>{AUDIENCES[a]}</SelectItem>)}
                  </SelectContent>
                </Select>
              </Field>
              <Field id="language" label="Language">
                <Select value={draft.language} onValueChange={v => set({ language: v as Language })}>
                  <SelectTrigger id="language"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {(Object.keys(REQUEST_LANGUAGES) as Language[]).map(l => <SelectItem key={l} value={l}>{REQUEST_LANGUAGES[l]}</SelectItem>)}
                  </SelectContent>
                </Select>
              </Field>
            </div>
            <Field id="places" label="Where" optional
                   hint="Country or region codes, separated by commas: KE, NG, US-CA, EAST_AFRICA. Leave empty for anywhere.">
              <Input id="places" value={draft.places} onChange={e => set({ places: e.target.value })} placeholder="KE, UG" />
            </Field>
            {user?.user_type === 'industry' ? (
              <p className="text-sm text-muted-foreground">It is posted for the company you are verified for.</p>
            ) : organisations.length > 0 && (
              <Field id="organisation" label="Post for an organisation" optional>
                <Select value={draft.organisation_id || 'none'} onValueChange={v => set({ organisation_id: v === 'none' ? '' : v })}>
                  <SelectTrigger id="organisation"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="none">Just me</SelectItem>
                    {organisations.map(org => <SelectItem key={org.org_id} value={org.org_id}>{org.org_name}</SelectItem>)}
                  </SelectContent>
                </Select>
              </Field>
            )}
          </div>
        )}

        {step === 3 && (
          <div className="space-y-5">
            <Field id="offer" label={offering ? 'Details of the offer' : 'What people get'} optional
                   hint={offering ? 'Dates, format, who it suits.' : 'For example: a certificate, travel costs, a summary of the results.'}>
              <Textarea id="offer" rows={3} maxLength={2000} value={draft.offer_summary} onChange={e => set({ offer_summary: e.target.value })} />
            </Field>
            <div className="grid sm:grid-cols-3 gap-4">
              <Field id="amount" label="Amount" optional>
                <Input id="amount" type="number" min={0} step="0.01" value={draft.amount} onChange={e => set({ amount: e.target.value })} />
              </Field>
              <Field id="currency" label="Currency" optional>
                <Input id="currency" maxLength={3} value={draft.currency} placeholder="USD"
                       onChange={e => set({ currency: e.target.value.toUpperCase() })} />
              </Field>
            </div>
            <Field id="pay-details" label="About the payment" optional hint="For example: per session, paid within 30 days.">
              <Input id="pay-details" maxLength={2000} value={draft.compensation_details}
                     onChange={e => set({ compensation_details: e.target.value })} />
            </Field>
            <p className="text-xs text-muted-foreground">
              VOCHE records payment details but never handles payments. Any payment means the VOCHE Team checks the Request first,
              fair pay included.
            </p>
          </div>
        )}

        {step === 4 && (
          <div className="space-y-5">
            <div className="space-y-2">
              {draft.request_type && <RequestTypeBadge type={draft.request_type} />}
              <h2 className="text-xl font-bold">{draft.title || 'Untitled'}</h2>
              <p className="whitespace-pre-line text-sm">{draft.description}</p>
            </div>
            <dl className="grid sm:grid-cols-2 gap-3 text-sm">
              <div><dt className="text-muted-foreground">Who can answer</dt><dd className="font-medium">{AUDIENCES[draft.audience]}</dd></div>
              <div><dt className="text-muted-foreground">Where</dt><dd className="font-medium">{placesLabel(fields.place_codes)}</dd></div>
              <div><dt className="text-muted-foreground">Language</dt><dd className="font-medium">{REQUEST_LANGUAGES[draft.language]}</dd></div>
              <div><dt className="text-muted-foreground">{offering ? 'Places' : 'People needed'}</dt><dd className="font-medium">{fields.participants_needed}</dd></div>
              {fields.deadline_at && (
                <div><dt className="text-muted-foreground">Deadline</dt><dd className="font-medium">{new Date(fields.deadline_at).toLocaleString()}</dd></div>
              )}
              {(fields.compensation_amount !== null || fields.compensation_details) && (
                <div><dt className="text-muted-foreground">Payment</dt>
                  <dd className="font-medium">{compensationLabel(fields) ?? ''} {fields.compensation_details ?? ''}</dd></div>
              )}
              {chosenOrg && <div><dt className="text-muted-foreground">For</dt><dd className="font-medium">{chosenOrg.org_name}</dd></div>}
            </dl>
            <div className="rounded-xl bg-muted/60 p-4 text-sm flex gap-3">
              <ShieldCheck size={18} className="shrink-0 mt-0.5" aria-hidden="true" />
              <p>
                {checked
                  ? 'When you send it, the VOCHE Team checks it first because it involves patients, payment or a company. It opens once they approve it.'
                  : 'When you send it, it goes straight onto the marketplace for the people it is meant for.'}
              </p>
            </div>
            {allProblems.length > 0 && (
              <ul className="text-sm text-destructive list-disc pl-5 space-y-1" role="alert">
                {allProblems.map(problem => <li key={problem}>{problem}</li>)}
              </ul>
            )}
          </div>
        )}

        {showProblems && stepProblems.length > 0 && step < 4 && (
          <ul className="text-sm text-destructive list-disc pl-5 space-y-1" role="alert">
            {stepProblems.map(problem => <li key={problem}>{problem}</li>)}
          </ul>
        )}

        <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-border">
          {step > 0 && (
            <Button variant="ghost" className="cursor-pointer" onClick={() => { setShowProblems(false); setStep(step - 1); }}>
              <ArrowLeft /> Back
            </Button>
          )}
          <div className="ml-auto flex flex-wrap gap-2">
            {draft.request_type && (
              <Button variant="outline" className="cursor-pointer" disabled={save.isPending || allProblems.length > 0}
                      onClick={() => save.mutate(false)}>
                <Save /> Save draft
              </Button>
            )}
            {step < STEPS.length - 1 ? (
              <Button className="cursor-pointer" onClick={next}>Next <ArrowRight /></Button>
            ) : (
              <Button className="cursor-pointer" disabled={save.isPending || allProblems.length > 0} onClick={() => save.mutate(true)}>
                {save.isPending ? <Loader2 className="animate-spin" /> : <Send />} Send
              </Button>
            )}
          </div>
        </div>
      </Card>
    </div>
  );
}
