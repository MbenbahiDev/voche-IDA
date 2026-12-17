import { cn } from '../../lib/utils';
import type { AnswerStatus, RequestStatus, RequestType } from '../../types/requests';
import { ANSWER_STATUSES, REQUEST_STATUSES, REQUEST_TYPES, TONE_CLASSES } from '../../utils/requests';

const PILL = 'inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap';

export function RequestStatusBadge({ status, className }: { status: RequestStatus; className?: string }) {
  const info = REQUEST_STATUSES[status];
  return <span className={cn(PILL, TONE_CLASSES[info.tone], className)}>{info.label}</span>;
}

export function AnswerStatusBadge({ status, className }: { status: AnswerStatus; className?: string }) {
  const info = ANSWER_STATUSES[status];
  return <span className={cn(PILL, TONE_CLASSES[info.tone], className)}>{info.label}</span>;
}

/** "Seeking: Participants" or "Offering: Mentoring", with the type's icon. */
export function RequestTypeBadge({ type, className }: { type: RequestType; className?: string }) {
  const info = REQUEST_TYPES[type];
  const Icon = info.icon;
  return (
    <span className={cn(PILL, 'bg-teal-500/10 text-teal-800 dark:text-teal-300', className)}>
      <Icon size={13} aria-hidden="true" />
      {info.offering ? 'Offering' : 'Seeking'}: {info.label}
    </span>
  );
}
