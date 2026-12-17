import { Link } from 'react-router-dom';
import { CalendarClock, Globe2, MapPin, MessageSquare, Users, Wallet } from 'lucide-react';
import { Card } from '../ui/card';
import { TrustBadge } from '../blocks/TrustBadge';
import { RequestStatusBadge, RequestTypeBadge } from './RequestBadges';
import type { MarketRequest } from '../../types/requests';
import { AUDIENCES, REQUEST_LANGUAGES, compensationLabel, deadlineLabel, placesLabel } from '../../utils/requests';

interface RequestCardProps {
  request: MarketRequest;
  /** In the author's own list: show the stage it is at. */
  showStatus?: boolean;
}

/** A Request in a list: what it is, who it's from, and what it offers. */
export function RequestCard({ request, showStatus = false }: RequestCardProps) {
  const pay = compensationLabel(request);
  const deadline = deadlineLabel(request.deadline_at);
  const from = request.organisation?.org_name ?? request.posted_by?.display_name;

  return (
    <Link to={`/requests/${request.id}`} className="block group focus-visible:outline-none">
      <Card className="p-5 h-full border-border/60 transition-shadow group-hover:shadow-lg group-focus-visible:ring-2 group-focus-visible:ring-ring">
        <div className="flex flex-wrap items-center gap-2 mb-3">
          <RequestTypeBadge type={request.request_type} />
          <TrustBadge label={request.trust_label} />
          {showStatus && <RequestStatusBadge status={request.status} />}
        </div>

        <h3 className="font-bold text-lg leading-snug mb-1 line-clamp-2 group-hover:text-primary-color transition-colors">
          {request.title}
        </h3>
        {from && <p className="text-sm text-muted-foreground mb-3">From {from}</p>}
        <p className="text-sm text-foreground/80 line-clamp-3 mb-4">{request.description}</p>

        <ul className="grid gap-1.5 text-sm text-muted-foreground">
          <li className="flex items-center gap-2"><Users size={14} aria-hidden="true" /> For {AUDIENCES[request.audience].toLowerCase()}</li>
          <li className="flex items-center gap-2">
            <MapPin size={14} aria-hidden="true" /> {placesLabel(request.place_codes)}
            <span aria-hidden="true">·</span>
            <Globe2 size={14} aria-hidden="true" /> {REQUEST_LANGUAGES[request.language]}
          </li>
          {deadline && <li className="flex items-center gap-2"><CalendarClock size={14} aria-hidden="true" /> {deadline}</li>}
          {(pay || request.offer_summary) && (
            <li className="flex items-center gap-2">
              <Wallet size={14} aria-hidden="true" />
              <span className="line-clamp-1">{pay ?? request.offer_summary}</span>
            </li>
          )}
          <li className="flex items-center gap-2">
            <MessageSquare size={14} aria-hidden="true" />
            {request.matched_count}/{request.participants_needed} matched
            {request.is_mine && <> · {request.response_count} {request.response_count === 1 ? 'answer' : 'answers'}</>}
          </li>
        </ul>
      </Card>
    </Link>
  );
}
