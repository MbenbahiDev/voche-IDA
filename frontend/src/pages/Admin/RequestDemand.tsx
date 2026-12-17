import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { AlertTriangle, BarChart3 } from 'lucide-react';
import { Card } from '../../components/ui/card';
import { requestService } from '../../services/requestService';
import type { Audience } from '../../types/blocks';
import { AUDIENCES, REQUEST_TYPES } from '../../utils/requests';
import { EmptyState, LoadingCards } from './AdminParts';

const PERIODS = [7, 30, 90, 365];

// One hue for every bar (Requests teal), checked for contrast and chroma on the light and dark card surfaces
const BAR = 'bg-[#0D9488] dark:bg-[#12A39A]';

function percent(part: number, whole: number): string {
  return whole ? `${Math.round((part / whole) * 100)}%` : '–';
}

function hoursLabel(hours: number | null): string {
  if (hours === null) return '–';
  if (hours < 1) return `${Math.max(1, Math.round(hours * 60))} min`;
  if (hours < 48) return `${hours.toFixed(hours < 10 ? 1 : 0)} h`;
  return `${Math.round(hours / 24)} days`;
}

function Tile({ label, value, note }: { label: string; value: string | number; note?: string }) {
  return (
    <Card className="p-4 space-y-1">
      <p className="text-sm text-muted-foreground">{label}</p>
      <p className="text-2xl font-semibold">{typeof value === 'number' ? value.toLocaleString() : value}</p>
      {note && <p className="text-xs text-muted-foreground">{note}</p>}
    </Card>
  );
}

/** Ranked bars, one hue, each with its name and number. Hover or focus a row for its share of the total. */
function BarList({ title, rows, total }: { title: string; rows: { name: string; value: number }[]; total: number }) {
  const [active, setActive] = useState<string | null>(null);
  const max = Math.max(1, ...rows.map(r => r.value));
  return (
    <Card className="p-5 space-y-3">
      <h3 className="font-semibold">{title}</h3>
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">Nothing posted in this period.</p>
      ) : (
        <ul className="space-y-2.5">
          {rows.map(row => (
            <li
              key={row.name}
              tabIndex={0}
              aria-label={`${row.name}: ${row.value} posted, ${percent(row.value, total)} of all`}
              onPointerEnter={() => setActive(row.name)}
              onPointerLeave={() => setActive(null)}
              onFocus={() => setActive(row.name)}
              onBlur={() => setActive(null)}
              className="relative rounded-md -mx-2 px-2 py-1 outline-none focus-visible:ring-2 focus-visible:ring-ring hover:bg-muted/50"
            >
              <div className="flex items-baseline justify-between gap-3 text-sm">
                <span>{row.name}</span>
                <span className="font-semibold tabular-nums">{row.value}</span>
              </div>
              <div className="mt-1 h-2.5" aria-hidden="true">
                <div className={`h-full rounded-r-[4px] ${BAR}`} style={{ width: `${Math.max(2, (row.value / max) * 100)}%` }} />
              </div>
              {active === row.name && (
                <div role="tooltip" className="absolute right-2 -top-8 z-10 rounded-md border border-border bg-popover px-2.5 py-1 text-xs shadow-md">
                  <span className="font-semibold">{percent(row.value, total)}</span>
                  <span className="text-muted-foreground"> of {total} posted</span>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

/** What is asked for and offered on the marketplace, answered and matched. Counts only, no names. */
export default function RequestDemand() {
  const [days, setDays] = useState(30);
  const demand = useQuery({ queryKey: ['admin', 'requests', 'demand', days], queryFn: () => requestService.demand(days) });

  const pill = (active: boolean) => `px-4 py-1.5 rounded-full text-sm font-medium transition-colors cursor-pointer ${
    active ? 'bg-primary-color text-white' : 'text-muted-foreground hover:text-foreground'}`;

  const data = demand.data;
  const totals = data?.totals;
  const byType = data ? [...data.by_type].sort((a, b) => b.posted - a.posted) : [];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-3">
        <div className="inline-flex rounded-full border border-[hsl(var(--border))] p-1" role="tablist" aria-label="Period">
          {PERIODS.map(value => (
            <button key={value} role="tab" aria-selected={days === value} onClick={() => setDays(value)} className={pill(days === value)}>
              {value === 365 ? 'Last year' : `Last ${value} days`}
            </button>
          ))}
        </div>
        <p className="text-xs text-muted-foreground">
          Counted from the anonymous demand log: no names or personal details. A Request sent again after changes counts once.
        </p>
      </div>

      {demand.isLoading ? <LoadingCards /> : demand.isError || !data || !totals ? (
        <EmptyState icon={<AlertTriangle size={22} />} title="Could not load the numbers" text="Check your connection and try again." />
      ) : totals.posted === 0 && data.open_now === 0 && data.waiting_for_review === 0 ? (
        <EmptyState icon={<BarChart3 size={22} />} title="No Requests yet" text="The numbers appear once members start posting Requests." />
      ) : (
        <>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <Tile label="Open now" value={data.open_now} note={`${data.waiting_for_review} waiting for the Security check`} />
            <Tile label="Posted" value={totals.posted}
                  note={`${Math.round((data.paid_share ?? 0) * 100)}% with payment · ${Math.round((data.sponsored_share ?? 0) * 100)}% sponsored`} />
            <Tile label="Reached the marketplace" value={totals.opened}
                  note={`${totals.changes_requested} sent back for changes · ${totals.rejected} rejected`} />
            <Tile label="Answers" value={totals.answers}
                  note={`First answer after ${hoursLabel(data.median_hours_to_first_answer)} (median)`} />
            <Tile label="With a match" value={totals.with_a_match} note={`${percent(totals.with_a_match, totals.opened)} of those that opened`} />
            <Tile label="Closed" value={totals.closed} note={`${totals.cancelled} cancelled by their author`} />
            <Tile label="Feedback completed" value={totals.feedback_completed} note="Both sides rated each other" />
          </div>

          <Card className="p-5 space-y-3 overflow-x-auto">
            <h3 className="font-semibold">By type</h3>
            <table className="w-full text-sm">
              <caption className="sr-only">Requests by type in the last {days} days</caption>
              <thead className="text-muted-foreground text-left">
                <tr className="border-b border-border">
                  <th scope="col" className="py-2 pr-3 font-medium">Type</th>
                  <th scope="col" className="py-2 px-3 font-medium text-right">Posted</th>
                  <th scope="col" className="py-2 px-3 font-medium text-right">Reached the marketplace</th>
                  <th scope="col" className="py-2 px-3 font-medium text-right">Answers</th>
                  <th scope="col" className="py-2 pl-3 font-medium text-right">With a match</th>
                </tr>
              </thead>
              <tbody className="tabular-nums">
                {byType.map(row => (
                  <tr key={row.request_type} className="border-b border-border/60 last:border-0">
                    <th scope="row" className="py-2 pr-3 font-normal text-left">
                      {REQUEST_TYPES[row.request_type].offering ? 'Offering' : 'Seeking'}: {REQUEST_TYPES[row.request_type].label}
                    </th>
                    <td className="py-2 px-3 text-right font-semibold">{row.posted}</td>
                    <td className="py-2 px-3 text-right">{row.opened}</td>
                    <td className="py-2 px-3 text-right">{row.answers}</td>
                    <td className="py-2 pl-3 text-right">{row.with_a_match}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>

          <div className="grid md:grid-cols-2 gap-4">
            <BarList
              title="Who Requests are for"
              total={totals.posted}
              rows={data.by_audience.map(row => ({ name: AUDIENCES[row.key as Audience] ?? row.key, value: row.posted }))}
            />
            <BarList
              title="Where (top 10)"
              total={totals.posted}
              rows={data.top_places.map(row => ({ name: row.key === 'ANYWHERE' ? 'Anywhere' : row.key.replace(/_/g, ' '), value: row.posted }))}
            />
          </div>
        </>
      )}
    </div>
  );
}
