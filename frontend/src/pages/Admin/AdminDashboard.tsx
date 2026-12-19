import type { ReactNode } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Navigate, useSearchParams } from 'react-router-dom';
import { BadgeCheck, Flag, Handshake, History, Loader2, ShieldAlert } from 'lucide-react';
import { PageHeader } from '../../components/ui/PageHeader';
import { useAuthContext } from '../../contexts/AuthContext';
import { adminService } from '../../services/adminService';
import AuditPanel from './AuditPanel';
import ModerationPanel from './ModerationPanel';
import ReportsPanel from './ReportsPanel';
import RequestsPanel from './RequestsPanel';
import VerificationQueue from './VerificationQueue';

type TabId = 'moderation' | 'requests' | 'verifications' | 'reports' | 'audit';

const TABS: { id: TabId; label: string; icon: ReactNode }[] = [
  { id: 'moderation', label: 'Moderation queue', icon: <ShieldAlert size={16} /> },
  { id: 'requests', label: 'Request & fair-pay approvals', icon: <Handshake size={16} /> },
  { id: 'verifications', label: 'Verifications', icon: <BadgeCheck size={16} /> },
  { id: 'reports', label: 'Reports', icon: <Flag size={16} /> },
  { id: 'audit', label: 'Audit logs', icon: <History size={16} /> },
];

// Links from before the portal had five tabs
const OLD_TABS: Record<string, { tab: TabId; view?: string }> = {
  licences: { tab: 'verifications' },
  approvals: { tab: 'moderation', view: 'approvals' },
  system: { tab: 'audit' },
};

/** The VOCHE Team / Security portal at /admin, for Security staff and admins. Admins can also ban accounts and
 * export the audit log. */
export default function AdminDashboard() {
  const { user, isAuthenticated, isLoading } = useAuthContext();
  const [params, setParams] = useSearchParams();
  const isAdmin = user?.platform_role === 'admin';
  const isTeam = isAdmin || user?.platform_role === 'security';

  const overview = useQuery({
    queryKey: ['admin', 'overview'],
    queryFn: adminService.getOverview,
    enabled: isTeam,
    // The counts also refresh after every decision and when coming back to this tab
    refetchInterval: 10 * 60_000,
    refetchOnWindowFocus: 'always',
  });

  if (isLoading) {
    return (
      <div className="min-h-[50vh] flex items-center justify-center" aria-busy="true">
        <Loader2 className="animate-spin text-primary-color" size={32} />
      </div>
    );
  }
  if (!isAuthenticated) return <Navigate to="/login" replace />;
  if (!isTeam) return <Navigate to="/403" replace />;

  const asked = params.get('tab');
  const old = asked ? OLD_TABS[asked] : undefined;
  if (old) {
    return <Navigate to={`/admin?tab=${old.tab}${old.view ? `&view=${old.view}` : ''}`} replace />;
  }
  const tab: TabId = TABS.some(t => t.id === asked) ? (asked as TabId) : 'moderation';
  const queues = overview.data?.queues;
  const counts: Partial<Record<TabId, number>> = queues ? {
    moderation: queues.open_flags + queues.pending_resources + queues.pending_events,
    requests: queues.pending_requests,
    verifications: queues.pending_verifications,
    reports: queues.open_member_reports,
  } : {};
  const urgent: Partial<Record<TabId, number>> = queues ? {
    moderation: queues.critical_flags,
    reports: queues.critical_member_reports,
  } : {};
  const waiting = Object.values(counts).reduce((sum, n) => sum + (n ?? 0), 0);

  return (
    <div className="container mx-auto p-4 md:p-8 max-w-6xl animate-in fade-in duration-500">
      <PageHeader
        title="VOCHE Team / Security"
        description="Review flagged and reported content, Requests that need the Security check, verifications and what members submit, and keep the audit trail."
        badgeText={queues ? (waiting ? `${waiting} waiting for review` : 'All caught up') : isAdmin ? 'Administrator' : 'Security'}
      />

      <div className="flex flex-wrap gap-2" role="tablist" aria-label="VOCHE Team sections">
        {TABS.map(t => {
          const active = tab === t.id;
          const count = counts[t.id];
          const critical = urgent[t.id] ?? 0;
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
                    critical ? 'bg-red-600 text-white' : active ? 'bg-white/25 text-white' : 'bg-primary-color/15 text-primary-color'
                  }`}
                  title={critical ? `${critical} urgent` : undefined}
                >
                  {count}
                </span>
              )}
            </button>
          );
        })}
      </div>

      <div className="mt-6" role="tabpanel">
        {tab === 'moderation' && (
          <ModerationPanel
            flags={queues?.open_flags}
            resourceCount={queues?.pending_resources}
            eventCount={queues?.pending_events}
          />
        )}
        {tab === 'requests' && <RequestsPanel waiting={queues?.pending_requests} />}
        {tab === 'verifications' && <VerificationQueue />}
        {tab === 'reports' && (
          <ReportsPanel memberReports={queues?.open_member_reports} escalationsWaiting={queues?.escalations_waiting} />
        )}
        {tab === 'audit' && <AuditPanel overview={overview.data} loading={overview.isLoading} isAdmin={isAdmin} />}
      </div>
    </div>
  );
}
