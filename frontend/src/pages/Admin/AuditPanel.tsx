import { useEffect, useState, type ReactNode } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { toast } from 'sonner';
import {
  Activity, AlertTriangle, Clock, Database, Download, History, Lock, Radio, Search, Server, Users,
} from 'lucide-react';
import { Button } from '../../components/ui/button';
import { Card } from '../../components/ui/card';
import { Checkbox } from '../../components/ui/checkbox';
import { Input } from '../../components/ui/input';
import { Label } from '../../components/ui/label';
import { useErrorHandler } from '../../hooks/useErrorHandler';
import {
  adminService, type AdminOverview, type AuditCategory, type AuditFilters, type AuditLogEntry,
} from '../../services/adminService';
import { EmptyState, LoadingCards, Pager, ToneBadge } from './AdminParts';
import { formatDate, formatDuration, USER_TYPE_LABELS, type Tone } from './adminUtils';

const CATEGORIES: { id: AuditCategory | 'all'; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'moderation', label: 'Moderation' },
  { id: 'request', label: 'Requests' },
  { id: 'verification', label: 'Verifications' },
  { id: 'resource', label: 'Resources' },
  { id: 'event', label: 'Events' },
  { id: 'file', label: 'Files opened' },
  { id: 'trial', label: 'Trials' },
  { id: 'organisation', label: 'Organisations' },
  { id: 'survey', label: 'Surveys' },
  { id: 'account', label: 'Admin roles' },
  { id: 'system', label: 'Announcements' },
  { id: 'audit', label: 'Exports' },
];

const ACTION_LABELS: Record<string, { label: string; tone: Tone }> = {
  'moderation.approve_content': { label: 'Approved reported content', tone: 'green' },
  'moderation.hide_content': { label: 'Hid content', tone: 'amber' },
  'moderation.delete_content': { label: 'Deleted content', tone: 'red' },
  'moderation.resolve_report': { label: 'Resolved a report', tone: 'green' },
  'moderation.warn_user': { label: 'Warned a member', tone: 'amber' },
  'moderation.suspend_user': { label: 'Suspended a member', tone: 'red' },
  'moderation.ban_user': { label: 'Banned a member', tone: 'red' },
  'moderation.escalation_set': { label: 'Tagged for escalation', tone: 'amber' },
  'moderation.escalation_removed': { label: 'Removed an escalation tag', tone: 'gray' },
  'moderation.escalation_sent': { label: 'Passed on an escalation', tone: 'green' },
  'moderation.post_edited': { label: "Edited a member's post", tone: 'amber' },
  'moderation.post_deleted': { label: "Deleted a member's post", tone: 'red' },
  'moderation.comment_edited': { label: "Edited a member's reply", tone: 'amber' },
  'moderation.comment_deleted': { label: "Deleted a member's reply", tone: 'red' },
  'verification.approved': { label: 'Approved a verification', tone: 'green' },
  'verification.rejected': { label: 'Rejected a verification', tone: 'red' },
  'verification.revoked': { label: 'Removed a verification', tone: 'red' },
  'request.approved': { label: 'Approved a Request', tone: 'green' },
  'request.changes_requested': { label: 'Asked for changes to a Request', tone: 'amber' },
  'request.rejected': { label: 'Rejected a Request', tone: 'red' },
  'request.answer_suggested': { label: 'Suggested an answer', tone: 'blue' },
  'resource.approved': { label: 'Published a resource', tone: 'green' },
  'resource.rejected': { label: 'Rejected a resource', tone: 'red' },
  'event.approved': { label: 'Published an event', tone: 'green' },
  'event.rejected': { label: 'Rejected an event', tone: 'red' },
  'resource.published': { label: 'Published their own resource', tone: 'green' },
  'event.published': { label: 'Published their own event', tone: 'green' },
  'organisation.member_decided': { label: "Decided an organisation's member", tone: 'blue' },
  'organisation.group_member_decided': { label: "Decided a working group's member", tone: 'blue' },
  'survey.created': { label: 'Created a survey', tone: 'blue' },
  'survey.status_changed': { label: "Changed a survey's status", tone: 'blue' },
  'survey.assigned': { label: 'Assigned a survey', tone: 'blue' },
  'account.made_admin': { label: 'Made an account admin', tone: 'red' },
  'file.opened': { label: 'Opened a private file', tone: 'blue' },
  'system.announcement_sent': { label: 'Sent an announcement', tone: 'blue' },
  'audit.exported': { label: 'Exported the audit log', tone: 'blue' },
  trial_status_changed: { label: "Changed a trial's status", tone: 'blue' },
  trial_manager_changed: { label: "Changed a trial's manager", tone: 'blue' },
  trial_sync_triggered: { label: 'Synced trials', tone: 'gray' },
  trial_consent_signed: { label: 'Signed a trial consent', tone: 'gray' },
  trial_self_enroll_started: { label: 'Started enrolling in a trial', tone: 'gray' },
};

const FILE_KINDS: Record<string, string> = {
  licence: 'a licence',
  verification_document: 'a verification document',
  resource_file: 'a resource waiting for review',
  request_answer_file: 'a file attached to an answer',
};

const ROLE_LABELS: Record<string, string> = { admin: 'Admin', security: 'Security' };

export default function AuditPanel({ overview, loading, isAdmin }: {
  overview?: AdminOverview; loading: boolean; isAdmin: boolean;
}) {
  return (
    <div className="space-y-8">
      <AuditLog isAdmin={isAdmin} />
      <section className="space-y-4" aria-labelledby="system-health">
        <h2 id="system-health" className="text-lg font-semibold flex items-center gap-2"><Server size={18} /> System health</h2>
        {loading || !overview ? <LoadingCards /> : <Overview overview={overview} />}
      </section>
    </div>
  );
}

function AuditLog({ isAdmin }: { isAdmin: boolean }) {
  const { handleError } = useErrorHandler();
  const [category, setCategory] = useState<AuditCategory | 'all'>('all');
  const [teamOnly, setTeamOnly] = useState(true);
  const [searchText, setSearchText] = useState('');
  const [search, setSearch] = useState('');
  const [dateFrom, setDateFrom] = useState('');
  const [dateTo, setDateTo] = useState('');
  const [page, setPage] = useState(1);

  // Search once typing pauses
  useEffect(() => {
    const timer = window.setTimeout(() => { setSearch(searchText.trim()); setPage(1); }, 400);
    return () => window.clearTimeout(timer);
  }, [searchText]);

  const badDates = !!dateFrom && !!dateTo && dateFrom > dateTo;
  const filters: AuditFilters = {
    ...(category !== 'all' && { category }),
    ...(teamOnly && { team_only: true }),
    ...(search && { search }),
    ...(dateFrom && { date_from: dateFrom }),
    ...(dateTo && { date_to: dateTo }),
  };
  const logs = useQuery({
    queryKey: ['admin', 'audit', filters, page],
    queryFn: () => adminService.getAuditLogs({ ...filters, page, limit: 20 }),
    enabled: !badDates,
  });
  const exportLog = useMutation({
    mutationFn: () => adminService.exportAuditLogs(filters),
    onSuccess: () => toast.success('Export downloaded. It is recorded in the audit log.'),
    onError: (err) => handleError(err, 'Could not export the audit log.'),
  });
  const reset = (setter: (v: any) => void) => (value: any) => { setter(value); setPage(1); };

  return (
    <section className="space-y-4" aria-labelledby="audit-log">
      <div className="flex flex-wrap items-center gap-3">
        <h2 id="audit-log" className="text-lg font-semibold flex items-center gap-2"><History size={18} /> Audit log</h2>
        {isAdmin && (
          <Button size="sm" variant="outline" className="gap-1.5 ml-auto" onClick={() => exportLog.mutate()}
            disabled={exportLog.isPending || badDates}>
            <Download size={14} /> {exportLog.isPending ? 'Exporting...' : 'Export CSV'}
          </Button>
        )}
      </div>

      <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="Kind of action">
        {CATEGORIES.map(c => (
          <button
            key={c.id}
            role="tab"
            aria-selected={category === c.id}
            onClick={() => reset(setCategory)(c.id)}
            className={`px-3 py-1 rounded-full text-xs font-medium border transition-colors cursor-pointer ${
              category === c.id ? 'bg-primary-color text-white border-primary-color' : 'border-[hsl(var(--border))] text-muted-foreground hover:text-foreground'
            }`}
          >
            {c.label}
          </button>
        ))}
      </div>

      <div className="flex flex-wrap items-end gap-3">
        <div className="relative w-full sm:w-64">
          <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <Input value={searchText} onChange={e => setSearchText(e.target.value)} placeholder="Search actions, notes, names"
            aria-label="Search the audit log" className="pl-8" maxLength={100} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="audit-from" className="text-xs text-muted-foreground">From</Label>
          <Input id="audit-from" type="date" value={dateFrom} onChange={e => reset(setDateFrom)(e.target.value)} className="w-40" />
        </div>
        <div className="space-y-1">
          <Label htmlFor="audit-to" className="text-xs text-muted-foreground">To</Label>
          <Input id="audit-to" type="date" value={dateTo} onChange={e => reset(setDateTo)(e.target.value)} className="w-40" />
        </div>
        <label className="flex items-center gap-2 text-sm cursor-pointer pb-2">
          <Checkbox checked={teamOnly} onCheckedChange={v => reset(setTeamOnly)(v === true)} />
          VOCHE Team actions only
        </label>
        {logs.data && <span className="text-sm text-muted-foreground ml-auto pb-2">{logs.data.meta.total} entries</span>}
      </div>
      {badDates && <p className="text-sm text-destructive">The start date is after the end date.</p>}

      {logs.isLoading ? (
        <LoadingCards />
      ) : logs.isError ? (
        <EmptyState icon={<AlertTriangle size={22} />} title="Could not load the audit log" text="Check your connection and try again." />
      ) : (logs.data?.data.length ?? 0) === 0 ? (
        <EmptyState icon={<History size={22} />} title="No entries" text="Nothing matches these filters yet." />
      ) : (
        <Card className="divide-y divide-[hsl(var(--border))]">
          {logs.data!.data.map(entry => <AuditRow key={entry.log_id} entry={entry} />)}
        </Card>
      )}
      <Pager page={page} pages={logs.data?.meta.total_pages ?? 1} onChange={setPage} />
      {logs.data?.meta.retention && (
        <p className="text-xs text-muted-foreground flex items-start gap-1.5"><Lock size={12} className="mt-0.5 shrink-0" /> {logs.data.meta.retention}</p>
      )}
    </section>
  );
}

function text(value: unknown): string | null {
  return typeof value === 'string' && value.trim() ? value : null;
}

function AuditRow({ entry }: { entry: AuditLogEntry }) {
  const known = ACTION_LABELS[entry.action];
  const meta = (entry.metadata ?? {}) as Record<string, any>;
  const escalation = meta.escalation;
  const details = [
    text(meta.title) && `"${meta.title}"`,
    text(meta.request_title) && `"${meta.request_title}"`,
    text(meta.license_number) && `Licence ${meta.license_number}`,
    typeof meta.duration_hours === 'number' && `${meta.duration_hours} hours`,
    typeof escalation === 'string' && `Tag: ${escalation}`,
    escalation && typeof escalation === 'object' && `Tag: ${escalation.before ?? 'none'} → ${escalation.after ?? 'none'}`,
    text(meta.file) && `File: ${FILE_KINDS[meta.file] ?? meta.file}`,
    Array.isArray(meta.fields) && meta.fields.length > 0 && `Changed: ${meta.fields.join(', ')}`,
    text(meta.scope) && `To: ${meta.scope}${typeof meta.sent_count === 'number' ? ` (${meta.sent_count} people)` : ''}`,
    typeof meta.rows === 'number' && `${meta.rows} rows`,
    typeof meta.people === 'number' && `${meta.people} people`,
    text(meta.from) && text(meta.to) && `${meta.from} → ${meta.to}`,
    meta.member_id && text(meta.decision) && `Decision: ${meta.decision}`,
    text(meta.reason) && `Reason: ${meta.reason}`,
    text(meta.note) && `Note: ${meta.note}`,
  ].filter(Boolean).join(' · ');
  const role = entry.actor_role ? ROLE_LABELS[entry.actor_role] : undefined;

  return (
    <div className="p-4 flex flex-wrap items-start gap-x-4 gap-y-1">
      <span className="text-xs text-muted-foreground w-36 shrink-0 pt-0.5">{formatDate(entry.created_at)}</span>
      <div className="flex-1 min-w-[200px] space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          {known ? <ToneBadge tone={known.tone}>{known.label}</ToneBadge> : <ToneBadge tone="gray">{entry.action}</ToneBadge>}
          <span className="text-sm">
            by <span className="font-medium">{entry.actor_name || (entry.user_id ? 'Deleted account' : 'System')}</span>
          </span>
          {role && <span className="text-xs rounded-full bg-primary-color/10 text-primary-color px-2 py-0.5 font-medium">{role}</span>}
          {entry.target_type && <span className="text-xs text-muted-foreground">on {entry.target_type.replace(/_/g, ' ')}</span>}
        </div>
        {details && <p className="text-sm text-muted-foreground break-words">{details}</p>}
      </div>
    </div>
  );
}

function Overview({ overview }: { overview: AdminOverview }) {
  const { health, users, activity } = overview;
  return (
    <div className="space-y-4">
      <div className="grid sm:grid-cols-2 lg:grid-cols-3 gap-4">
        <Stat
          icon={<Server size={18} />}
          label="Platform"
          value={health.status === 'operational' ? 'Operational' : 'Degraded'}
          tone={health.status === 'operational' ? 'green' : 'red'}
        />
        <Stat icon={<Database size={18} />} label="Database" value={capitalize(health.database)} tone={health.database === 'connected' ? 'green' : 'red'} />
        <Stat
          icon={<Radio size={18} />}
          label="Redis (live updates, logout)"
          value={capitalize(health.redis)}
          tone={health.redis === 'connected' ? 'green' : 'amber'}
        />
        <Stat
          icon={<Activity size={18} />}
          label="Open live connections"
          value={String(health.live_connections)}
          note={health.live_via_redis ? 'Shared with other servers through Redis' : 'This server only'}
        />
        <Stat icon={<Clock size={18} />} label="Running for" value={formatDuration(health.uptime_seconds)} />
        <Stat
          icon={<Users size={18} />}
          label="Members"
          value={String(users.total)}
          note={`${users.new_last_7_days} new in the last 7 days · ${users.suspended} suspended`}
        />
      </div>
      <div className="grid md:grid-cols-2 gap-4">
        <Card className="p-5">
          <p className="text-sm font-semibold mb-3">Members by role</p>
          <ul className="space-y-1.5 text-sm">
            {Object.entries(users.by_type).map(([type, count]) => (
              <li key={type} className="flex justify-between">
                <span className="text-muted-foreground">{USER_TYPE_LABELS[type] ?? type}</span>
                <span className="font-medium">{count}</span>
              </li>
            ))}
            <li className="flex justify-between border-t border-[hsl(var(--border))] pt-1.5 mt-1.5">
              <span className="text-muted-foreground">VOCHE Team (security / admin)</span>
              <span className="font-medium">{users.by_role.security} / {users.by_role.admin}</span>
            </li>
          </ul>
        </Card>
        <Card className="p-5">
          <p className="text-sm font-semibold mb-3">Last 7 days</p>
          <ul className="space-y-1.5 text-sm">
            <li className="flex justify-between"><span className="text-muted-foreground">Community posts</span><span className="font-medium">{activity.posts_last_7_days}</span></li>
            <li className="flex justify-between"><span className="text-muted-foreground">Moderation actions</span><span className="font-medium">{activity.moderation_actions_last_7_days}</span></li>
            <li className="flex justify-between"><span className="text-muted-foreground">New members</span><span className="font-medium">{users.new_last_7_days}</span></li>
          </ul>
        </Card>
      </div>
    </div>
  );
}

function Stat({ icon, label, value, tone, note }: { icon: ReactNode; label: string; value: string; tone?: Tone; note?: string }) {
  return (
    <Card className="p-5 space-y-2">
      <p className="text-sm text-muted-foreground flex items-center gap-2">{icon} {label}</p>
      {tone ? <ToneBadge tone={tone}>{value}</ToneBadge> : <p className="text-2xl font-bold">{value}</p>}
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
    </Card>
  );
}

function capitalize(value: string): string {
  return value ? value[0].toUpperCase() + value.slice(1) : value;
}
