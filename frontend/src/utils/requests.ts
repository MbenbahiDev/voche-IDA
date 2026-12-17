/**
 * Words and small rules for the Request pages. The backend decides; these only explain.
 */
import {
  BookOpen, Coins, GraduationCap, Handshake, Languages, Mic, MessageSquareQuote, Users,
  type LucideIcon,
} from 'lucide-react';
import type { Audience, Language } from '../types/blocks';
import type { AnswerStatus, MarketRequest, RequestFields, RequestStatus, RequestType } from '../types/requests';

export interface RequestTypeInfo {
  label: string;
  /** What the author is doing, for the type picker. */
  hint: string;
  offering: boolean;
  icon: LucideIcon;
}

export const REQUEST_TYPES: Record<RequestType, RequestTypeInfo> = {
  participants: { label: 'Participants', hint: 'People to take part in a study, interview or survey', offering: false, icon: Users },
  patient_input: { label: 'Patient or community input', hint: 'Lived experience to review a leaflet, design or plan', offering: false, icon: MessageSquareQuote },
  partner: { label: 'Partner or coordinator', hint: 'An organisation or person to work with', offering: false, icon: Handshake },
  speaker: { label: 'Speaker or expert', hint: 'Someone to speak, advise or give expert input', offering: false, icon: Mic },
  translator: { label: 'Translator or reviewer', hint: 'Help translating or reviewing material', offering: false, icon: Languages },
  course: { label: 'Course', hint: 'Training or a course you are offering', offering: true, icon: BookOpen },
  mentoring: { label: 'Mentoring', hint: 'Mentoring or coaching you are offering', offering: true, icon: GraduationCap },
  funding: { label: 'Funding', hint: 'A grant or funding you are offering', offering: true, icon: Coins },
};

export const SEEKING_TYPES = (Object.keys(REQUEST_TYPES) as RequestType[]).filter(t => !REQUEST_TYPES[t].offering);
export const OFFERING_TYPES = (Object.keys(REQUEST_TYPES) as RequestType[]).filter(t => REQUEST_TYPES[t].offering);

type Tone = 'neutral' | 'waiting' | 'good' | 'bad';

export const REQUEST_STATUSES: Record<RequestStatus, { label: string; tone: Tone }> = {
  draft: { label: 'Draft', tone: 'neutral' },
  pending_security_check: { label: 'Waiting for the Security check', tone: 'waiting' },
  changes_requested: { label: 'Changes requested', tone: 'waiting' },
  rejected: { label: 'Not approved', tone: 'bad' },
  open: { label: 'Open', tone: 'good' },
  responses_received: { label: 'Answers received', tone: 'good' },
  matched: { label: 'Matched', tone: 'good' },
  closed: { label: 'Closed', tone: 'neutral' },
  feedback_completed: { label: 'Feedback completed', tone: 'neutral' },
  cancelled: { label: 'Cancelled', tone: 'neutral' },
};

export const ANSWER_STATUSES: Record<AnswerStatus, { label: string; tone: Tone }> = {
  submitted: { label: 'Sent', tone: 'waiting' },
  shortlisted: { label: 'Shortlisted', tone: 'waiting' },
  matched: { label: 'Matched', tone: 'good' },
  declined: { label: 'Not chosen', tone: 'neutral' },
  withdrawn: { label: 'Withdrawn', tone: 'neutral' },
};

export const TONE_CLASSES: Record<Tone, string> = {
  neutral: 'bg-muted text-foreground/80',
  waiting: 'bg-amber-500/10 text-amber-800 dark:text-amber-300',
  good: 'bg-emerald-500/10 text-emerald-800 dark:text-emerald-300',
  bad: 'bg-red-500/10 text-red-800 dark:text-red-300',
};

export const AUDIENCES: Record<Audience, string> = {
  patient: 'Patients and caregivers',
  health_worker: 'Health workers',
  researcher: 'Researchers and students',
  corporate: 'Industry',
  everyone: 'Everyone',
};

export const REQUEST_LANGUAGES: Record<Language, string> = {
  en: 'English',
  fr: 'Français',
  es: 'Español',
  ar: 'العربية',
};

/** "KE, east africa" -> ["KE", "EAST_AFRICA"] */
export function parsePlaces(text: string): string[] {
  return Array.from(new Set(
    text.split(/[,;\n]/).map(code => code.trim().toUpperCase().replace(/\s+/g, '_')).filter(Boolean),
  ));
}

export function placesLabel(codes: string[]): string {
  return codes.length ? codes.map(code => code.replace(/_/g, ' ')).join(', ') : 'Anywhere';
}

export function compensationLabel(request: Pick<MarketRequest, 'compensation_amount' | 'compensation_currency'>): string | null {
  if (request.compensation_amount === null || request.compensation_amount === undefined || request.compensation_amount === '') {
    return null;
  }
  const amount = Number(request.compensation_amount);
  const formatted = Number.isInteger(amount) ? amount.toLocaleString() : amount.toLocaleString(undefined, { minimumFractionDigits: 2 });
  return `${formatted} ${request.compensation_currency ?? ''}`.trim();
}

export function deadlineLabel(deadline?: string | null): string | null {
  if (!deadline) return null;
  const date = new Date(deadline);
  if (isNaN(date.getTime())) return null;
  const days = Math.ceil((date.getTime() - Date.now()) / 86_400_000);
  const day = date.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
  if (days < 0) return `Closed on ${day}`;
  if (days === 0) return `Closes today`;
  if (days === 1) return `Closes tomorrow`;
  if (days <= 14) return `Closes in ${days} days (${day})`;
  return `Closes on ${day}`;
}

/**
 * The same rule as the backend: corporate Requests, any payment, and Requests for patients,
 * caregivers or everyone wait for the VOCHE Team's Security check before they open.
 */
export function needsSecurityCheck(fields: Pick<RequestFields, 'audience' | 'compensation_amount' | 'compensation_details'>,
                                   corporate: boolean): boolean {
  const paid = (fields.compensation_amount !== null && fields.compensation_amount !== undefined)
    || Boolean(fields.compensation_details?.trim());
  return corporate || paid || fields.audience === 'patient' || fields.audience === 'everyone';
}

export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
