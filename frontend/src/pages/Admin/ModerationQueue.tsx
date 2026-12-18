import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { toast } from 'sonner';
import {
  AlertTriangle, Ban, Bot, CheckCheck, CheckCircle2, ExternalLink, EyeOff, Flag, MessageSquare, Pill, Scale, Send,
  ShieldCheck, Tag, Trash2, UserX, X,
} from 'lucide-react';
import { Button } from '../../components/ui/button';
import { Card } from '../../components/ui/card';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '../../components/ui/select';
import { useAuthContext } from '../../contexts/AuthContext';
import { useErrorHandler } from '../../hooks/useErrorHandler';
import {
  moderationService, type Escalation, type EscalationFilter, type ModerationAction, type QueueFilters, type QueueItem,
  type ReportPriority,
} from '../../services/moderationService';
import { REPORT_TARGET_NAMES, type ReportTargetType } from '../../types/blocks';
import { DecisionDialog, EmptyState, LoadingCards, Pager, ToneBadge, type DecisionConfig } from './AdminParts';
import { formatDate, timeAgo, useDialogClasses, USER_TYPE_LABELS, type Tone } from './adminUtils';

const REASONS: Record<string, string> = {
  misinformation: 'Misinformation',
  harassment: 'Harassment',
  self_harm: 'Possible self-harm',
  spam: 'Spam',
  inappropriate_content: 'Inappropriate content',
  medical_advice: 'Possible medical advice',
  side_effect: 'Possible side effect',
  other: 'Other',
};

const PRIORITY_TONE: Record<ReportPriority, Tone> = { critical: 'red', high: 'amber', normal: 'gray' };

const ESCALATIONS: Record<Escalation, { label: string; what: string; tone: Tone }> = {
  pharmacovigilance: { label: 'Pharmacovigilance', what: 'a possible side effect', tone: 'amber' },
  legal: { label: 'Legal', what: 'possible medical advice', tone: 'blue' },
};

const ESCALATION_FILTERS: { value: EscalationFilter; label: string }[] = [
  { value: 'waiting', label: 'To pass on' },
  { value: 'pharmacovigilance', label: 'Pharmacovigilance' },
  { value: 'legal', label: 'Legal' },
  { value: 'any', label: 'All tagged' },
];

const PASSED_ON: DecisionConfig = {
  title: 'Mark as passed on?',
  description: 'Record who you sent it to. This can\'t be changed afterwards, and it is kept in the audit log.',
  confirmLabel: 'Mark as passed on',
  reason: 'required',
  reasonLabel: 'Sent to',
  reasonHint: 'A name, a team or email address, or a reference number',
  minReason: 2,
};

const CONTENT_STATUS: Record<string, { label: string; tone: Tone }> = {
  approved: { label: 'Visible', tone: 'green' },
  flagged: { label: 'Visible, flagged', tone: 'amber' },
  pending: { label: 'Held for review', tone: 'amber' },
  hidden: { label: 'Hidden', tone: 'red' },
  removed: { label: 'Removed', tone: 'red' },
};

const DECISION_LABELS: Record<string, string> = {
  approve_content: 'Approved',
  hide_content: 'Hidden',
  delete_content: 'Deleted',
  warn_user: 'Author warned',
  suspend_user: 'Author suspended',
  ban_user: 'Author banned',
  resolve_report: 'Resolved',
};

const DECISIONS: Record<ModerationAction, DecisionConfig> = {
  approve_content: {
    title: 'Approve this content?',
    description: 'It stays visible (or is published if it was held) and every open report on it is dismissed.',
    confirmLabel: 'Approve',
    reason: 'optional',
    reasonHint: 'Note for the author, if any',
  },
  hide_content: {
    title: 'Hide this content?',
    description: 'Members no longer see it. The author is told why.',
    confirmLabel: 'Hide',
    reason: 'optional',
  },
  delete_content: {
    title: 'Delete this content?',
    description: 'It is removed for everyone. The author is told why.',
    confirmLabel: 'Delete',
    destructive: true,
    reason: 'optional',
  },
  warn_user: {
    title: 'Warn the author?',
    description: 'The author gets a warning with your reason. It is kept in their record.',
    confirmLabel: 'Send warning',
    reason: 'required',
    offerRemoveContent: true,
  },
  suspend_user: {
    title: 'Suspend the author?',
    description: 'They are signed out and cannot use the platform until the suspension ends.',
    confirmLabel: 'Suspend',
    destructive: true,
    reason: 'required',
    askDuration: true,
    offerRemoveContent: true,
  },
  ban_user: {
    title: 'Ban the author?',
    description: 'They are signed out and cannot come back unless an admin lifts the ban.',
    confirmLabel: 'Ban',
    destructive: true,
    reason: 'required',
    offerRemoveContent: true,
  },
  resolve_report: {
    title: 'Resolve this report?',
    description: 'The report was right and has been dealt with. Every open report on this content is closed.',
    confirmLabel: 'Resolve',
    reason: 'required',
    reasonHint: 'What was done about it',
  },
};

// Posts and replies can be hidden or deleted here; other content is only reviewed
const DISMISS: DecisionConfig = {
  title: 'Dismiss this report?',
  description: 'Nothing is wrong with the content. Every open report on it is closed.',
  confirmLabel: 'Dismiss',
  reason: 'optional',
};

const canBeRemoved = (item: QueueItem) => item.target_type === 'post' || item.target_type === 'comment';

function decisionConfig(item: QueueItem, action: ModerationAction): DecisionConfig {
  if (canBeRemoved(item)) return DECISIONS[action];
  return action === 'approve_content' ? DISMISS : { ...DECISIONS[action], offerRemoveContent: false };
}

const CONTENT_FILTERS: { value: ReportTargetType; label: string }[] = [
  { value: 'post', label: 'Posts' },
  { value: 'comment', label: 'Replies' },
  { value: 'trial', label: 'Trials' },
  { value: 'event', label: 'Events' },
  { value: 'resource', label: 'Resources' },
  { value: 'request', label: 'Requests' },
  { value: 'message', label: 'Messages' },
  { value: 'user', label: 'People' },
  { value: 'organisation', label: 'Organisations' },
];

const ALL = 'all';

/** A list of reports for the VOCHE Team. source: only flags (auto_filter) or only member reports (user).
 * escalations: every report tagged for pharmacovigilance or legal, decided or not. */
export default function ModerationQueue({ source, escalations = false }: {
  source?: 'user' | 'auto_filter'; escalations?: boolean;
}) {
  const queryClient = useQueryClient();
  const { handleError } = useErrorHandler();
  const classes = useDialogClasses();
  const { user } = useAuthContext();
  const isAdmin = user?.platform_role === 'admin';
  const [status, setStatus] = useState<'open' | 'closed'>('open');
  const [escalation, setEscalation] = useState<EscalationFilter>('waiting');
  const [priority, setPriority] = useState<string>(ALL);
  const [targetType, setTargetType] = useState<string>(ALL);
  const [page, setPage] = useState(1);
  const [pendingDecision, setPendingDecision] = useState<{ item: QueueItem; action: ModerationAction } | null>(null);
  const [passingOn, setPassingOn] = useState<QueueItem | null>(null);

  const filters: QueueFilters = {
    status: escalations ? 'all' : status,
    page,
    limit: 10,
    ...(source && { source }),
    ...(escalations && { escalation }),
    ...(priority !== ALL && { priority: priority as ReportPriority }),
    ...(targetType !== ALL && { target_type: targetType as ReportTargetType }),
  };
  const queue = useQuery({
    queryKey: ['admin', 'moderation', filters],
    queryFn: () => moderationService.getQueue(filters),
  });

  const tag = useMutation({
    mutationFn: ({ item, value }: { item: QueueItem; value: Escalation | null }) =>
      moderationService.setEscalation(item.report_id, value),
    onSuccess: (_, { value }) => {
      toast.success(value ? `Tagged for ${ESCALATIONS[value].label.toLowerCase()}.` : 'Tag removed.');
      queryClient.invalidateQueries({ queryKey: ['admin'] });
    },
    onError: (err) => handleError(err, 'Could not change the tag.'),
  });

  const passOn = useMutation({
    mutationFn: ({ item, note }: { item: QueueItem; note: string }) => moderationService.markEscalationSent(item.report_id, note),
    onSuccess: () => {
      toast.success('Recorded as passed on.');
      setPassingOn(null);
      queryClient.invalidateQueries({ queryKey: ['admin'] });
    },
    onError: (err) => handleError(err, 'Could not record it.'),
  });

  const decide = useMutation({
    mutationFn: ({ item, action, reason, durationHours, removeContent }: {
      item: QueueItem; action: ModerationAction; reason: string; durationHours?: number; removeContent: boolean;
    }) => moderationService.decide(item.report_id, {
      action,
      ...(reason && { reason }),
      ...(action === 'suspend_user' && { duration_hours: durationHours }),
      ...(removeContent && { remove_content: true }),
    }),
    onSuccess: (_, { item, action }) => {
      const authorTold = canBeRemoved(item) || ['warn_user', 'suspend_user', 'ban_user'].includes(action);
      toast.success(authorTold ? `${DECISION_LABELS[action]}. The author has been notified.` : 'Report closed.');
      setPendingDecision(null);
      queryClient.invalidateQueries({ queryKey: ['admin'] });
    },
    onError: (err) => handleError(err, 'Could not save the decision.'),
  });

  const changeFilter = (setter: (v: any) => void) => (value: any) => { setter(value); setPage(1); };
  const items = queue.data?.data ?? [];
  const busyTag = tag.isPending ? tag.variables?.item.report_id : undefined;
  const pills = escalations
    ? ESCALATION_FILTERS.map(f => ({ value: f.value as string, label: f.label, active: escalation === f.value, pick: () => changeFilter(setEscalation)(f.value) }))
    : (['open', 'closed'] as const).map(value => ({
        value, label: value === 'open' ? 'To review' : 'Decided', active: status === value, pick: () => changeFilter(setStatus)(value),
      }));
  const empty = escalations
    ? { title: 'No escalations here', text: 'Possible side effects and medical advice appear here until they are passed on.' }
    : status === 'closed'
      ? { title: 'No decisions yet', text: 'Decided reports will appear here.' }
      : source === 'auto_filter'
        ? { title: 'Nothing flagged', text: 'Content the automatic checks flag or hold appears here, most urgent first.' }
        : source === 'user'
          ? { title: 'No reports to review', text: 'What members report appears here, most urgent first.' }
          : { title: 'Nothing to review', text: 'Reported and flagged content will appear here, most urgent first.' };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <div className="inline-flex flex-wrap rounded-full border border-[hsl(var(--border))] p-1" role="tablist"
          aria-label={escalations ? 'Escalation' : 'Report status'}>
          {pills.map(p => (
            <button
              key={p.value}
              role="tab"
              aria-selected={p.active}
              onClick={p.pick}
              className={`px-4 py-1.5 rounded-full text-sm font-medium transition-colors cursor-pointer ${
                p.active ? 'bg-primary-color text-white' : 'text-muted-foreground hover:text-foreground'
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>
        <Select value={priority} onValueChange={changeFilter(setPriority)}>
          <SelectTrigger className="w-[150px]" aria-label="Priority"><SelectValue /></SelectTrigger>
          <SelectContent className={classes.menu}>
            <SelectItem value={ALL} className={`cursor-pointer ${classes.option}`}>All priorities</SelectItem>
            <SelectItem value="critical" className={`cursor-pointer ${classes.option}`}>Critical</SelectItem>
            <SelectItem value="high" className={`cursor-pointer ${classes.option}`}>High</SelectItem>
            <SelectItem value="normal" className={`cursor-pointer ${classes.option}`}>Normal</SelectItem>
          </SelectContent>
        </Select>
        <Select value={targetType} onValueChange={changeFilter(setTargetType)}>
          <SelectTrigger className="w-[150px]" aria-label="Content type"><SelectValue /></SelectTrigger>
          <SelectContent className={classes.menu}>
            <SelectItem value={ALL} className={`cursor-pointer ${classes.option}`}>All content</SelectItem>
            {CONTENT_FILTERS.map(({ value, label }) => (
              <SelectItem key={value} value={value} className={`cursor-pointer ${classes.option}`}>{label}</SelectItem>
            ))}
          </SelectContent>
        </Select>
        {queue.data && (
          <span className="text-sm text-muted-foreground ml-auto">
            {queue.data.meta.total} report{queue.data.meta.total === 1 ? '' : 's'}
          </span>
        )}
      </div>

      {queue.isLoading ? (
        <LoadingCards />
      ) : queue.isError ? (
        <EmptyState icon={<AlertTriangle size={22} />} title="Could not load the queue" text="Check your connection and try again." />
      ) : items.length === 0 ? (
        <EmptyState icon={<ShieldCheck size={22} />} title={empty.title} text={empty.text} />
      ) : (
        <div className="space-y-4">
          {items.map(item => (
            <ReportCard
              key={item.report_id}
              item={item}
              isAdmin={isAdmin}
              tagging={busyTag === item.report_id}
              onDecide={(action) => setPendingDecision({ item, action })}
              onTag={(value) => tag.mutate({ item, value })}
              onPassOn={() => setPassingOn(item)}
            />
          ))}
          <Pager page={page} pages={queue.data?.meta.pages ?? 1} onChange={setPage} />
        </div>
      )}

      <DecisionDialog
        config={pendingDecision ? decisionConfig(pendingDecision.item, pendingDecision.action) : null}
        pending={decide.isPending}
        onCancel={() => setPendingDecision(null)}
        onConfirm={(values) => pendingDecision && decide.mutate({ item: pendingDecision.item, action: pendingDecision.action, ...values })}
      />
      <DecisionDialog
        config={passingOn ? PASSED_ON : null}
        pending={passOn.isPending}
        onCancel={() => setPassingOn(null)}
        onConfirm={({ reason }) => passingOn && passOn.mutate({ item: passingOn, note: reason })}
      />
    </div>
  );
}

function ReportCard({ item, isAdmin, tagging, onDecide, onTag, onPassOn }: {
  item: QueueItem;
  isAdmin: boolean;
  tagging: boolean;
  onDecide: (action: ModerationAction) => void;
  onTag: (value: Escalation | null) => void;
  onPassOn: () => void;
}) {
  const isOpen = ['pending', 'under_review'].includes(item.status);
  const content = item.current_content ?? item.reported_content;
  const editedSinceReport = !!item.reported_content && !!item.current_content && item.reported_content !== item.current_content;
  const contentStatus = item.content_deleted ? CONTENT_STATUS.removed : item.content_status ? CONTENT_STATUS[item.content_status] : null;
  const history = item.author_history;
  const link = item.post_id && item.community_id ? `/community/${item.community_id}/posts/${item.post_id}` : item.target_link;
  const title = item.post_title ?? item.target_title;
  const typeName = REPORT_TARGET_NAMES[item.target_type] ?? item.target_type;
  // Nobody acts on an admin's account here, and only admins act on Security staff's
  const canActOnAuthor = !!item.author_id && item.author_role !== 'admin' && (isAdmin || item.author_role !== 'security');

  return (
    <Card className={`p-5 space-y-4 ${item.priority === 'critical' && isOpen ? 'border-red-400/60' : ''}`}>
      <div className="flex flex-wrap items-center gap-2">
        <ToneBadge tone={PRIORITY_TONE[item.priority] ?? 'gray'}>
          {item.priority === 'critical' && <AlertTriangle size={12} />}
          {item.priority[0].toUpperCase() + item.priority.slice(1)}
        </ToneBadge>
        <span className="font-semibold">{REASONS[item.reason] ?? item.reason}</span>
        <span className="text-sm text-muted-foreground flex items-center gap-1">
          {item.source === 'auto_filter'
            ? <><Bot size={14} /> Automatic filter</>
            : <><Flag size={14} /> Reported by {item.reporter_name || 'a member'}</>}
        </span>
        {!isOpen && <ToneBadge tone="gray">Decided</ToneBadge>}
        {item.open_reports_on_target > 1 && (
          <ToneBadge tone="amber">{item.open_reports_on_target} open reports</ToneBadge>
        )}
        <span className="text-xs text-muted-foreground ml-auto" title={formatDate(item.created_at)}>{timeAgo(item.created_at)}</span>
      </div>

      {item.description && <p className="text-sm text-muted-foreground italic">"{item.description}"</p>}

      <div className="rounded-xl border border-[hsl(var(--border))] bg-muted/20 p-4 space-y-2">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <MessageSquare size={14} className="text-muted-foreground" />
          <span className="font-medium">
            {typeName[0].toUpperCase() + typeName.slice(1)}
            {title && <>{item.target_type === 'comment' ? ' on ' : ': '}<span className="italic">{title}</span></>}
          </span>
          {contentStatus && <ToneBadge tone={contentStatus.tone}>{contentStatus.label}</ToneBadge>}
          {!!item.moderation_score && item.moderation_score > 0 && (
            <ToneBadge tone={item.moderation_score >= 0.7 ? 'red' : item.moderation_score >= 0.3 ? 'amber' : 'gray'}>
              Filter score {item.moderation_score.toFixed(2)}
            </ToneBadge>
          )}
        </div>
        {content
          ? content !== title && <p className="text-sm whitespace-pre-wrap break-words max-h-48 overflow-y-auto">{content}</p>
          : <p className="text-sm text-muted-foreground">The content is no longer available.</p>}
        {editedSinceReport && (
          <details className="text-xs text-muted-foreground">
            <summary className="cursor-pointer">Edited since it was reported: see the reported version</summary>
            <p className="mt-2 whitespace-pre-wrap break-words">{item.reported_content}</p>
          </details>
        )}
        {item.flagged_reason && item.flagged_reason !== item.description && (
          <p className="text-xs text-muted-foreground">{item.flagged_reason}</p>
        )}
        {link && (
          <Link to={link} target="_blank" rel="noopener" className="inline-flex items-center gap-1 text-xs font-medium text-primary-color hover:underline">
            {canBeRemoved(item) ? 'Open in the community' : `Open the ${typeName}`} <ExternalLink size={12} />
          </Link>
        )}
      </div>

      {item.author_name && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-muted-foreground">Author:</span>
          <span className="font-medium">{item.author_name}</span>
          {item.author_type && <span className="text-muted-foreground">({USER_TYPE_LABELS[item.author_type] ?? item.author_type})</span>}
          {item.author_status === 'suspended' && (
            <ToneBadge tone="red">
              {item.author_suspended_until ? `Suspended until ${formatDate(item.author_suspended_until)}` : 'Banned'}
            </ToneBadge>
          )}
          {history && (
            <span className="text-xs text-muted-foreground">
              {[
                history.warnings && `${history.warnings} warning${history.warnings === 1 ? '' : 's'}`,
                history.suspensions && `${history.suspensions} suspension${history.suspensions === 1 ? '' : 's'}`,
                history.bans && `${history.bans} ban${history.bans === 1 ? '' : 's'}`,
                history.content_removed && `${history.content_removed} removed`,
                `${history.reports_upheld} of ${history.reports_received} reports upheld`,
              ].filter(Boolean).join(' · ')}
            </span>
          )}
        </div>
      )}

      <EscalationRow item={item} busy={tagging} onTag={onTag} onPassOn={onPassOn} />

      {isOpen ? (
        <div className="flex flex-wrap gap-2 pt-1">
          <Button size="sm" variant="outline" className="gap-1.5" onClick={() => onDecide('approve_content')}>
            <CheckCircle2 size={14} /> {canBeRemoved(item) ? 'Approve' : 'Dismiss'}
          </Button>
          {canBeRemoved(item) ? (
            <>
              <Button size="sm" variant="outline" className="gap-1.5" onClick={() => onDecide('hide_content')}>
                <EyeOff size={14} /> Hide
              </Button>
              <Button size="sm" variant="outline" className="gap-1.5 text-destructive" onClick={() => onDecide('delete_content')}>
                <Trash2 size={14} /> Delete
              </Button>
            </>
          ) : (
            <Button size="sm" variant="outline" className="gap-1.5" onClick={() => onDecide('resolve_report')}>
              <CheckCheck size={14} /> Resolve
            </Button>
          )}
          {canActOnAuthor && (
            <>
              <span className="w-px bg-[hsl(var(--border))] mx-1" aria-hidden />
              <Button size="sm" variant="outline" className="gap-1.5" onClick={() => onDecide('warn_user')}>
                <AlertTriangle size={14} /> Warn
              </Button>
              <Button size="sm" variant="outline" className="gap-1.5 text-destructive" onClick={() => onDecide('suspend_user')}>
                <UserX size={14} /> Suspend
              </Button>
              {isAdmin && (
                <Button size="sm" variant="outline" className="gap-1.5 text-destructive" onClick={() => onDecide('ban_user')}>
                  <Ban size={14} /> Ban
                </Button>
              )}
            </>
          )}
        </div>
      ) : (
        <p className="text-sm text-muted-foreground border-t border-[hsl(var(--border))] pt-3">
          <span className="font-medium text-foreground">{item.action_taken === 'approve_content' && !canBeRemoved(item) ? 'Dismissed' : DECISION_LABELS[item.action_taken ?? ''] ?? item.status}</span>
          {item.moderator_name && <> by {item.moderator_name}</>}
          {item.resolved_at && <> on {formatDate(item.resolved_at)}</>}
          {item.resolution_notes && <>: {item.resolution_notes}</>}
        </p>
      )}
    </Card>
  );
}

/** The pharmacovigilance or legal tag of a report, and whether the VOCHE Team passed it on. */
function EscalationRow({ item, busy, onTag, onPassOn }: {
  item: QueueItem; busy: boolean; onTag: (value: Escalation | null) => void; onPassOn: () => void;
}) {
  const current = item.escalation ? ESCALATIONS[item.escalation] : null;

  if (current && item.escalation_sent_at) {
    return (
      <div className="flex flex-wrap items-center gap-2 text-sm rounded-xl border border-[hsl(var(--border))] px-4 py-3">
        <ToneBadge tone={current.tone}>{item.escalation === 'pharmacovigilance' ? <Pill size={12} /> : <Scale size={12} />} {current.label}</ToneBadge>
        <span className="flex items-center gap-1.5 text-muted-foreground">
          <Send size={14} className="text-green-600" />
          Passed on{item.escalation_sent_by_name && <> by <span className="font-medium text-foreground">{item.escalation_sent_by_name}</span></>}
          {' '}on {formatDate(item.escalation_sent_at)}
          {item.escalation_note && <>: <span className="text-foreground">{item.escalation_note}</span></>}
        </span>
      </div>
    );
  }

  if (current) {
    const other: Escalation = item.escalation === 'pharmacovigilance' ? 'legal' : 'pharmacovigilance';
    return (
      <div className={`flex flex-wrap items-center gap-2 rounded-xl border px-4 py-3 ${
        item.escalation === 'pharmacovigilance' ? 'border-amber-400/60 bg-amber-500/5' : 'border-blue-400/50 bg-blue-500/5'}`}>
        <ToneBadge tone={current.tone}>{item.escalation === 'pharmacovigilance' ? <Pill size={12} /> : <Scale size={12} />} {current.label}</ToneBadge>
        <span className="text-sm text-muted-foreground">This may be {current.what}. Pass it on, then record it here.</span>
        <div className="flex flex-wrap gap-2 ml-auto">
          <Button size="sm" className="gap-1.5" onClick={onPassOn} disabled={busy}>
            <Send size={14} /> Mark as passed on
          </Button>
          <Button size="sm" variant="ghost" className="gap-1.5" onClick={() => onTag(other)} disabled={busy}>
            <Tag size={14} /> Change to {ESCALATIONS[other].label.toLowerCase()}
          </Button>
          <Button size="sm" variant="ghost" className="gap-1.5" onClick={() => onTag(null)} disabled={busy}>
            <X size={14} /> Remove tag
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <span className="text-muted-foreground">Escalation:</span>
      <Button size="sm" variant="ghost" className="h-8 gap-1.5" onClick={() => onTag('pharmacovigilance')} disabled={busy}>
        <Pill size={14} /> Possible side effect
      </Button>
      <Button size="sm" variant="ghost" className="h-8 gap-1.5" onClick={() => onTag('legal')} disabled={busy}>
        <Scale size={14} /> Possible medical advice
      </Button>
    </div>
  );
}
