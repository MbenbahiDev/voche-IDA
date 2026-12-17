/**
 * The Request marketplace: what members and organisations ask for, or offer.
 * Mirrors backend/app/schemas/request.py.
 */
import type { Audience, Language, TrustLabel } from './blocks';

/** 5 seeking types (the author needs people) and 3 offering types (the author gives something). */
export type RequestType =
  | 'participants' | 'patient_input' | 'partner' | 'speaker' | 'translator'
  | 'course' | 'mentoring' | 'funding';

export type RequestStatus =
  | 'draft' | 'pending_security_check' | 'changes_requested' | 'rejected' | 'open'
  | 'responses_received' | 'matched' | 'closed' | 'feedback_completed' | 'cancelled';

/** On the marketplace, taking answers. */
export const LISTED_STATUSES: RequestStatus[] = ['open', 'responses_received', 'matched'];

export interface RequestPerson {
  id?: string | null;
  display_name: string;
  trust_label?: TrustLabel | null;
}

export interface RequestOrganisation {
  org_id: string;
  org_name: string;
  trust_label?: TrustLabel | null;
  /** Shown on sponsored Requests only. */
  conflicts_of_interest?: string | null;
}

/** What the author writes. Every field is sent when saving. */
export interface RequestFields {
  request_type: RequestType;
  title: string;
  description: string;
  audience: Audience;
  language: Language;
  place_codes: string[];
  topic_ids: string[];
  offer_summary?: string | null;
  compensation_amount?: number | null;
  compensation_currency?: string | null;
  compensation_details?: string | null;
  participants_needed: number;
  deadline_at?: string | null;
  organisation_id?: string | null;
}

export interface MarketRequest {
  id: string;
  request_type: RequestType;
  is_offering: boolean;
  title: string;
  description: string;
  audience: Audience;
  language: Language;
  place_codes: string[];
  topic_ids: string[];
  trust_label?: TrustLabel | null;
  is_sponsored: boolean;
  offer_summary?: string | null;
  compensation_amount?: string | number | null;
  compensation_currency?: string | null;
  compensation_details?: string | null;
  participants_needed: number;
  matched_count: number;
  response_count: number;
  deadline_at?: string | null;
  status: RequestStatus;
  posted_by?: RequestPerson | null;
  organisation?: RequestOrganisation | null;
  created_at: string;
  opened_at?: string | null;
  closed_at?: string | null;
  /** For the author and the VOCHE Team only. */
  security_note?: string | null;
  security_reviewed_at?: string | null;
  is_mine: boolean;
  can_edit: boolean;
  /** On the Request's own page only. */
  can_respond: boolean;
  respond_blocked_reason?: string | null;
  my_response_id?: string | null;
  my_response_status?: AnswerStatus | null;
}

export interface RequestPage {
  data: MarketRequest[];
  total: number;
  page: number;
  page_size: number;
}

export interface RequestFilters {
  type?: RequestType;
  language?: Language;
  place?: string;
  q?: string;
  sort?: 'newest' | 'deadline';
  page?: number;
  page_size?: number;
}

/** The author's shortlist is their own: the responder sees "submitted". */
export type AnswerStatus = 'submitted' | 'shortlisted' | 'matched' | 'declined' | 'withdrawn';
export type AnswerDecision = 'shortlist' | 'match' | 'unmatch' | 'decline';

export interface AnswerFile {
  id: string;
  file_name: string;
  content_type: string;
  file_size: number;
}

export interface RequestAnswer {
  id: string;
  request_id: string;
  responder?: RequestPerson | null;
  pitch_text: string;
  availability?: string | null;
  status: AnswerStatus;
  suggested_by_voche_team: boolean;
  files: AnswerFile[];
  created_at: string;
  updated_at: string;
}

export interface MyAnswer extends RequestAnswer {
  request: {
    id: string;
    title: string;
    request_type: RequestType;
    status: RequestStatus;
    deadline_at?: string | null;
  };
}

export interface Rating {
  id: string;
  from_user?: RequestPerson | null;
  to_user?: RequestPerson | null;
  rating: number;
  comment?: string | null;
  created_at: string;
}

export interface FeedbackSummary {
  items: Rating[];
  /** Who the signed-in member can still rate. */
  to_rate: RequestPerson[];
}

export type ReviewDecision = 'approve' | 'changes_requested' | 'reject';

/** For the VOCHE Team: counts from the anonymous demand log. Mirrors DemandNumbers in the backend. */
export interface DemandNumbers {
  days: number;
  open_now: number;
  waiting_for_review: number;
  totals: {
    posted: number;
    opened: number;
    answers: number;
    with_a_match: number;
    closed: number;
    feedback_completed: number;
    cancelled: number;
    rejected: number;
    changes_requested: number;
  };
  paid_share: number | null;
  sponsored_share: number | null;
  median_hours_to_first_answer: number | null;
  by_type: { request_type: RequestType; posted: number; opened: number; answers: number; with_a_match: number }[];
  /** key is an audience */
  by_audience: { key: string; posted: number }[];
  /** key is a place code, or ANYWHERE */
  top_places: { key: string; posted: number }[];
}
