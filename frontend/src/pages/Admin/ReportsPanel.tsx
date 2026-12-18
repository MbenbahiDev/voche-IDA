import { useSearchParams } from 'react-router-dom';
import ModerationQueue from './ModerationQueue';

type View = 'members' | 'escalations';

/** The Reports tab: what members reported, and every report tagged for pharmacovigilance or legal, flagged or
 * reported, until the VOCHE Team has passed it on. */
export default function ReportsPanel({ memberReports, escalationsWaiting }: {
  memberReports?: number; escalationsWaiting?: number;
}) {
  const [params, setParams] = useSearchParams();
  const view: View = params.get('view') === 'escalations' ? 'escalations' : 'members';
  const pill = (active: boolean) => `px-4 py-1.5 rounded-full text-sm font-medium transition-colors cursor-pointer ${
    active ? 'bg-primary-color text-white' : 'text-muted-foreground hover:text-foreground'}`;
  const show = (next: View) => setParams(next === 'members' ? { tab: 'reports' } : { tab: 'reports', view: next }, { replace: true });

  return (
    <div className="space-y-4">
      <div className="inline-flex rounded-full border border-[hsl(var(--border))] p-1" role="tablist" aria-label="Reports">
        <button role="tab" aria-selected={view === 'members'} onClick={() => show('members')} className={pill(view === 'members')}>
          From members{memberReports ? ` (${memberReports})` : ''}
        </button>
        <button role="tab" aria-selected={view === 'escalations'} onClick={() => show('escalations')} className={pill(view === 'escalations')}>
          Escalations{escalationsWaiting ? ` (${escalationsWaiting} to pass on)` : ''}
        </button>
      </div>
      {view === 'members' ? <ModerationQueue key="members" source="user" /> : <ModerationQueue key="escalations" escalations />}
    </div>
  );
}
