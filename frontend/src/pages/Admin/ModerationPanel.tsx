import { useSearchParams } from 'react-router-dom';
import ApprovalsQueue from './ApprovalsQueue';
import ModerationQueue from './ModerationQueue';

type View = 'flags' | 'approvals';

/** The Moderation queue tab: what the automatic checks flagged or held, and the resources and events members
 * submitted. Reports from members are in the Reports tab. */
export default function ModerationPanel({ flags, resourceCount, eventCount }: {
  flags?: number; resourceCount?: number; eventCount?: number;
}) {
  const [params, setParams] = useSearchParams();
  const view: View = params.get('view') === 'approvals' ? 'approvals' : 'flags';
  const submissions = (resourceCount ?? 0) + (eventCount ?? 0);
  const pill = (active: boolean) => `px-4 py-1.5 rounded-full text-sm font-medium transition-colors cursor-pointer ${
    active ? 'bg-primary-color text-white' : 'text-muted-foreground hover:text-foreground'}`;
  const show = (next: View) => setParams(next === 'flags' ? {} : { tab: 'moderation', view: next }, { replace: true });

  return (
    <div className="space-y-4">
      <div className="inline-flex rounded-full border border-[hsl(var(--border))] p-1" role="tablist" aria-label="Moderation queue">
        <button role="tab" aria-selected={view === 'flags'} onClick={() => show('flags')} className={pill(view === 'flags')}>
          Flagged content{flags ? ` (${flags})` : ''}
        </button>
        <button role="tab" aria-selected={view === 'approvals'} onClick={() => show('approvals')} className={pill(view === 'approvals')}>
          Resources & events{submissions ? ` (${submissions})` : ''}
        </button>
      </div>
      {view === 'flags'
        ? <ModerationQueue source="auto_filter" />
        : <ApprovalsQueue resourceCount={resourceCount} eventCount={eventCount} />}
    </div>
  );
}
