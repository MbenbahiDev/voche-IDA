import { useState, type FormEvent, type ReactNode } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { ChevronLeft, ChevronRight, Inbox, LogIn, Plus, Search } from 'lucide-react';
import { PageHeader } from '../../components/ui/PageHeader';
import { Button } from '../../components/ui/button';
import { Card } from '../../components/ui/card';
import { Input } from '../../components/ui/input';
import { Skeleton } from '../../components/ui/skeleton';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../../components/ui/select';
import { CompanyGateNotice } from '../../components/blocks/CompanyGateNotice';
import { RequestCard } from '../../components/requests/RequestCard';
import { AnswerStatusBadge, RequestStatusBadge, RequestTypeBadge } from '../../components/requests/RequestBadges';
import { useAuthContext } from '../../contexts/AuthContext';
import { requestService } from '../../services/requestService';
import type { Language } from '../../types/blocks';
import type { RequestFilters, RequestType } from '../../types/requests';
import { OFFERING_TYPES, REQUEST_LANGUAGES, REQUEST_TYPES, SEEKING_TYPES, deadlineLabel } from '../../utils/requests';
import { cn } from '../../lib/utils';

type Tab = 'market' | 'mine' | 'answers';

const TABS: { id: Tab; label: string }[] = [
  { id: 'market', label: 'Marketplace' },
  { id: 'mine', label: 'My Requests' },
  { id: 'answers', label: 'My answers' },
];

const PAGE_SIZE = 12;

export default function Requests() {
  const navigate = useNavigate();
  const { isAuthenticated, openAuthModal } = useAuthContext();
  const [params, setParams] = useSearchParams();
  const tab: Tab = TABS.some(t => t.id === params.get('tab')) ? (params.get('tab') as Tab) : 'market';

  const postRequest = () => {
    if (!isAuthenticated) {
      openAuthModal('Sign in to your Voche account to post a Request.');
      return;
    }
    navigate('/requests/new');
  };

  return (
    <div className="space-y-6 pb-12">
      <PageHeader
        title="Requests"
        badgeText="Marketplace"
        description="Ask for help or offer it: people for a study, patient input, partners, speakers, translators, courses, mentoring and funding."
        action={
          <Button size="lg" variant="secondary" className="cursor-pointer" onClick={postRequest}>
            <Plus /> Post a Request
          </Button>
        }
      />

      {!isAuthenticated ? (
        <Card className="p-8 text-center space-y-3">
          <p className="text-lg font-semibold">Sign in to see Requests</p>
          <p className="text-muted-foreground max-w-xl mx-auto">
            Each member sees the Requests meant for them, and can answer the ones that fit.
          </p>
          <Button className="cursor-pointer" onClick={() => openAuthModal('Sign in to your Voche account to see Requests.')}>
            <LogIn /> Sign in
          </Button>
        </Card>
      ) : (
        <>
          <CompanyGateNotice />
          <div role="tablist" aria-label="Requests" className="flex gap-2 border-b border-border">
            {TABS.map(t => (
              <button
                key={t.id}
                role="tab"
                aria-selected={tab === t.id}
                onClick={() => setParams(t.id === 'market' ? {} : { tab: t.id }, { replace: true })}
                className={cn(
                  'px-4 py-2 -mb-px border-b-2 text-sm font-semibold cursor-pointer transition-colors',
                  tab === t.id ? 'border-primary-color text-primary-color' : 'border-transparent text-muted-foreground hover:text-foreground',
                )}
              >
                {t.label}
              </button>
            ))}
          </div>
          {tab === 'market' && <Marketplace />}
          {tab === 'mine' && <MyRequests onPost={postRequest} />}
          {tab === 'answers' && <MyAnswers />}
        </>
      )}
    </div>
  );
}

function CardSkeletons() {
  return (
    <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-6">
      {[...Array(3)].map((_, i) => (
        <Card key={i} className="p-5 space-y-3 border-0">
          <Skeleton className="h-5 w-40" />
          <Skeleton className="h-6 w-3/4" />
          <Skeleton className="h-4 w-full" />
          <Skeleton className="h-4 w-2/3" />
        </Card>
      ))}
    </div>
  );
}

function Empty({ title, text, action }: { title: string; text: string; action?: ReactNode }) {
  return (
    <Card className="p-10 text-center space-y-2 border-dashed">
      <Inbox className="mx-auto text-muted-foreground" aria-hidden="true" />
      <p className="font-semibold">{title}</p>
      <p className="text-muted-foreground text-sm max-w-md mx-auto">{text}</p>
      {action}
    </Card>
  );
}

function Marketplace() {
  const [search, setSearch] = useState('');
  const [filters, setFilters] = useState<RequestFilters>({ sort: 'newest', page: 1, page_size: PAGE_SIZE });
  const set = (change: Partial<RequestFilters>) => setFilters(current => ({ ...current, ...change, page: change.page ?? 1 }));

  const { data, isLoading, isError, isFetching } = useQuery({
    queryKey: ['requests', 'list', filters],
    queryFn: () => requestService.list(filters),
    placeholderData: keepPreviousData,
  });
  const pages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  const applySearch = (event: FormEvent) => {
    event.preventDefault();
    set({ q: search.trim() || undefined });
  };

  return (
    <div className="space-y-6">
      <Card className="p-4">
        <form onSubmit={applySearch} className="flex flex-col lg:flex-row gap-3">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-3 h-4 w-4 text-muted-foreground" aria-hidden="true" />
            <Input
              aria-label="Search Requests"
              placeholder="Search Requests, then press Enter"
              value={search}
              onChange={e => setSearch(e.target.value)}
              className="pl-10 h-11"
            />
          </div>
          <Select value={filters.type ?? 'all'} onValueChange={v => set({ type: v === 'all' ? undefined : (v as RequestType) })}>
            <SelectTrigger className="h-11 lg:w-56" aria-label="Type"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All types</SelectItem>
              {[...SEEKING_TYPES, ...OFFERING_TYPES].map(type => (
                <SelectItem key={type} value={type}>
                  {REQUEST_TYPES[type].offering ? 'Offering' : 'Seeking'}: {REQUEST_TYPES[type].label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={filters.language ?? 'all'} onValueChange={v => set({ language: v === 'all' ? undefined : (v as Language) })}>
            <SelectTrigger className="h-11 lg:w-40" aria-label="Language"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All languages</SelectItem>
              {(Object.keys(REQUEST_LANGUAGES) as Language[]).map(code => (
                <SelectItem key={code} value={code}>{REQUEST_LANGUAGES[code]}</SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Input
            aria-label="Place code"
            placeholder="Place, e.g. KE"
            className="h-11 lg:w-36"
            defaultValue={filters.place}
            onBlur={e => set({ place: e.target.value.trim().toUpperCase().replace(/\s+/g, '_') || undefined })}
          />
          <Select value={filters.sort} onValueChange={v => set({ sort: v as RequestFilters['sort'] })}>
            <SelectTrigger className="h-11 lg:w-44" aria-label="Sort"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="newest">Newest first</SelectItem>
              <SelectItem value="deadline">Closing soonest</SelectItem>
            </SelectContent>
          </Select>
        </form>
      </Card>

      {isLoading ? (
        <CardSkeletons />
      ) : isError ? (
        <Empty title="Requests couldn't be loaded" text="Check your connection and try again." />
      ) : !data || data.data.length === 0 ? (
        <Empty
          title="No Requests here yet"
          text="Nothing open matches these filters. Try other filters, or come back later."
        />
      ) : (
        <>
          <p className="text-sm text-muted-foreground" aria-live="polite">
            {data.total} {data.total === 1 ? 'Request' : 'Requests'}{isFetching ? ' · updating…' : ''}
          </p>
          <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-6">
            {data.data.map(request => <RequestCard key={request.id} request={request} />)}
          </div>
          {pages > 1 && (
            <div className="flex items-center justify-center gap-3">
              <Button variant="outline" size="sm" className="cursor-pointer" disabled={(filters.page ?? 1) <= 1}
                      onClick={() => set({ page: (filters.page ?? 1) - 1 })}>
                <ChevronLeft /> Previous
              </Button>
              <span className="text-sm text-muted-foreground">Page {filters.page} of {pages}</span>
              <Button variant="outline" size="sm" className="cursor-pointer" disabled={(filters.page ?? 1) >= pages}
                      onClick={() => set({ page: (filters.page ?? 1) + 1 })}>
                Next <ChevronRight />
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function MyRequests({ onPost }: { onPost: () => void }) {
  const { data, isLoading, isError } = useQuery({ queryKey: ['requests', 'mine'], queryFn: requestService.mine });
  if (isLoading) return <CardSkeletons />;
  if (isError) return <Empty title="Your Requests couldn't be loaded" text="Check your connection and try again." />;
  if (!data?.length) {
    return (
      <Empty
        title="You haven't posted a Request"
        text="Post what you need or what you can offer. Drafts stay private until you send them."
        action={<Button className="mt-2 cursor-pointer" onClick={onPost}><Plus /> Post a Request</Button>}
      />
    );
  }
  return (
    <div className="grid md:grid-cols-2 lg:grid-cols-3 gap-6">
      {data.map(request => <RequestCard key={request.id} request={request} showStatus />)}
    </div>
  );
}

function MyAnswers() {
  const { data, isLoading, isError } = useQuery({ queryKey: ['requests', 'my-answers'], queryFn: requestService.myAnswers });
  if (isLoading) return <CardSkeletons />;
  if (isError) return <Empty title="Your answers couldn't be loaded" text="Check your connection and try again." />;
  if (!data?.length) {
    return <Empty title="You haven't answered a Request" text="Find one that fits you on the marketplace and answer it." />;
  }
  return (
    <ul className="space-y-3">
      {data.map(answer => (
        <li key={answer.id}>
          <Link to={`/requests/${answer.request.id}`} className="block group">
            <Card className="p-4 flex flex-col md:flex-row md:items-center gap-3 border-border/60 group-hover:shadow-md transition-shadow">
              <div className="flex-1 space-y-1">
                <div className="flex flex-wrap gap-2">
                  <RequestTypeBadge type={answer.request.request_type} />
                  <RequestStatusBadge status={answer.request.status} />
                </div>
                <p className="font-semibold group-hover:text-primary-color">{answer.request.title}</p>
                <p className="text-sm text-muted-foreground">
                  Answered {new Date(answer.created_at).toLocaleDateString()}
                  {deadlineLabel(answer.request.deadline_at) ? ` · ${deadlineLabel(answer.request.deadline_at)}` : ''}
                </p>
              </div>
              <div className="flex items-center gap-2">
                <span className="text-sm text-muted-foreground">Your answer:</span>
                <AnswerStatusBadge status={answer.status} />
              </div>
            </Card>
          </Link>
        </li>
      ))}
    </ul>
  );
}
