import type { ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Navigate, useSearchParams } from 'react-router-dom';
import { BadgeCheck, BookOpen, Handshake, Loader2, ServerCog, ShieldAlert } from 'lucide-react';
import { PageHeader } from '../../components/ui/PageHeader';
import { useAuthContext } from '../../contexts/AuthContext';
import { adminService } from '../../services/adminService';
import ApprovalsQueue from './ApprovalsQueue';
import ModerationQueue from './ModerationQueue';
import RequestsPanel from './RequestsPanel';
import SystemPanel from './SystemPanel';
import VerificationQueue from './VerificationQueue';

type TabId = 'moderation' | 'verifications' | 'requests' | 'approvals' | 'system';

const TABS: { id: TabId; label: string; icon: ReactNode }[] = [
  { id: 'moderation', label: 'Moderation queue', icon: <ShieldAlert size={16} /> },
  { id: 'verifications', label: 'Verifications', icon: <BadgeCheck size={16} /> },
  { id: 'requests', label: 'Requests', icon: <Handshake size={16} /> },
  { id: 'approvals', label: 'Resources & events', icon: <BookOpen size={16} /> },
  { id: 'system', label: 'System & audit log', icon: <ServerCog size={16} /> },
];

/** The admin portal at /admin: moderation, verifications, the Requests' Security check, approvals, and system
 * health with the audit log. Security staff see the verifications and the Requests. */
export default function AdminDashboard() {
  const { user, isAuthenticated, isLoading } = useAuthContext();
  const [params, setParams] = useSearchParams();
  const isAdmin = user?.platform_role === 'admin';
  const isSecurity = isAdmin || user?.platform_role === 'security';
  const SECURITY_TABS: TabId[] = ['verifications', 'requests'];
  const tabs = isAdmin ? TABS : TABS.filter(t => SECURITY_TABS.includes(t.id));

  const overview = useQuery({
    queryKey: ['admin', 'overview'],
    queryFn: adminService.getOverview,
    enabled: isAdmin,
    refetchInterval: 60_000,
  });

  if (isLoading) {
    return (
      <div className="min-h-[50vh] flex items-center justify-center" aria-busy="true">
        <Loader2 className="animate-spin text-primary-color" size={32} />
      </div>
    );
  }
  if (!isAuthenticated) return <Navigate to="/login" replace />;
  if (!isSecurity) return <Navigate to="/403" replace />;

  // Old links said tab=licences
  const requested = (params.get('tab') === 'licences' ? 'verifications' : params.get('tab')) as TabId | null;
  const tab: TabId = tabs.some(t => t.id === requested) ? requested! : tabs[0].id;
  const queues = overview.data?.queues;
  const counts: Partial<Record<TabId, number>> = queues ? {
    moderation: queues.open_reports,
    verifications: queues.pending_verifications,
    requests: queues.pending_requests,
    approvals: queues.pending_resources + queues.pending_events,
  } : {};
  const waiting = (counts.moderation ?? 0) + (counts.verifications ?? 0) + (counts.requests ?? 0) + (counts.approvals ?? 0);

  return (
    <div className="container mx-auto p-4 md:p-8 max-w-6xl animate-in fade-in duration-500">
      <PageHeader
        title={isAdmin ? 'Admin portal' : 'VOCHE Team / Security'}
        description={isAdmin
          ? 'Review reported content, verifications, Requests and what members submit, and keep an eye on the platform.'
          : 'Check verifications and the Requests that need the Security check, and see what the marketplace is asked for.'}
        badgeText={queues ? (waiting ? `${waiting} waiting for review` : 'All caught up') : isAdmin ? 'Administrator' : 'Security'}
      />

      <div className="flex flex-wrap gap-2" role="tablist" aria-label="Admin sections">
        {tabs.map(t => {
          const active = tab === t.id;
          const count = counts[t.id];
          const urgent = t.id === 'moderation' && !!queues?.critical_reports;
          return (
            <button
              key={t.id}
              role="tab"
              aria-selected={active}
              onClick={() => setParams(t.id === 'moderation' ? {} : { tab: t.id }, { replace: true })}
              className={`flex items-center gap-2 whitespace-nowrap rounded-full px-4 py-2 text-sm font-medium border transition-colors cursor-pointer ${
                active
                  ? 'bg-primary-color text-white border-primary-color shadow-sm'
                  : 'border-[hsl(var(--border))] text-muted-foreground hover:text-foreground hover:bg-muted/40'
              }`}
            >
              {t.icon}
              {t.label}
              {!!count && (
                <span
                  className={`min-w-[22px] h-[22px] px-1.5 rounded-full text-xs font-bold flex items-center justify-center ${
                    urgent ? 'bg-red-600 text-white' : active ? 'bg-white/25 text-white' : 'bg-primary-color/15 text-primary-color'
                  }`}
                  title={urgent ? `${queues!.critical_reports} urgent` : undefined}
                >
                  {count}
                </span>
              )}
            </button>
          );
        })}
      </div>

      <div className="mt-6" role="tabpanel">
        {tab === 'moderation' && <ModerationQueue />}
        {tab === 'verifications' && <VerificationQueue />}
        {tab === 'requests' && <RequestsPanel waiting={queues?.pending_requests} />}
        {tab === 'approvals' && <ApprovalsQueue resourceCount={queues?.pending_resources} eventCount={queues?.pending_events} />}
        {tab === 'system' && <SystemPanel overview={overview.data} loading={overview.isLoading} />}
      </div>
    </div>
  );
}
