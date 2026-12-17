import { useSearchParams } from 'react-router-dom';
import RequestDemand from './RequestDemand';
import RequestReviewQueue from './RequestReviewQueue';

type View = 'review' | 'demand';

/** The admin portal's Requests tab: the Security check, and the demand numbers. */
export default function RequestsPanel({ waiting }: { waiting?: number }) {
  const [params, setParams] = useSearchParams();
  const view: View = params.get('view') === 'demand' ? 'demand' : 'review';
  const pill = (active: boolean) => `px-4 py-1.5 rounded-full text-sm font-medium transition-colors cursor-pointer ${
    active ? 'bg-primary-color text-white' : 'text-muted-foreground hover:text-foreground'}`;
  const show = (next: View) => setParams(next === 'review' ? { tab: 'requests' } : { tab: 'requests', view: next }, { replace: true });

  return (
    <div className="space-y-4">
      <div className="inline-flex rounded-full border border-[hsl(var(--border))] p-1" role="tablist" aria-label="Requests">
        <button role="tab" aria-selected={view === 'review'} onClick={() => show('review')} className={pill(view === 'review')}>
          To check{waiting ? ` (${waiting})` : ''}
        </button>
        <button role="tab" aria-selected={view === 'demand'} onClick={() => show('demand')} className={pill(view === 'demand')}>
          Demand
        </button>
      </div>
      {view === 'review' ? <RequestReviewQueue /> : <RequestDemand />}
    </div>
  );
}
