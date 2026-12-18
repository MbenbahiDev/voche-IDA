import { apiClient } from '../lib/apiClient';
import { MODERATION } from '../lib/api';
import type { ReportReason, ReportTargetType } from '../types/blocks';

export type ModerationAction =
  | 'approve_content'
  | 'hide_content'
  | 'delete_content'
  | 'warn_user'
  | 'suspend_user'
  | 'ban_user'
  | 'resolve_report';

export type ReportPriority = 'normal' | 'high' | 'critical';

/** pharmacovigilance: a possible side effect. legal: possible medical advice. */
export type Escalation = 'pharmacovigilance' | 'legal';

/** Either tag, or tagged and not passed on yet */
export type EscalationFilter = Escalation | 'any' | 'waiting';

export interface EscalationState {
  report_id: string;
  escalation?: Escalation | null;
  escalation_sent_at?: string | null;
  escalation_sent_by?: string | null;
  escalation_sent_by_name?: string | null;
  escalation_note?: string | null;
}

export interface ReportPayload {
  target_type: ReportTargetType;
  target_id: string;
  reason: ReportReason;
  description?: string;
}

export interface AuthorHistory {
  warnings: number;
  suspensions: number;
  bans: number;
  content_removed: number;
  reports_received: number;
  reports_upheld: number;
  last_action_at?: string | null;
}

/** One report in the moderation queue, with the reported content and its author. */
export interface QueueItem {
  report_id: string;
  target_type: ReportTargetType;
  target_id: string;
  /** For content that isn't a post or reply */
  target_title?: string | null;
  target_link?: string | null;
  reason: string;
  description?: string | null;
  source: 'user' | 'auto_filter';
  priority: ReportPriority;
  status: string;
  created_at?: string | null;
  resolved_at?: string | null;
  action_taken?: string | null;
  resolution_notes?: string | null;
  escalation?: Escalation | null;
  escalation_sent_at?: string | null;
  escalation_sent_by_name?: string | null;
  escalation_note?: string | null;
  reporter_name?: string | null;
  moderator_name?: string | null;
  reported_content?: string | null;
  current_content?: string | null;
  post_id?: string | null;
  community_id?: string | null;
  post_title?: string | null;
  content_status?: string | null;
  moderation_score?: number | null;
  flagged_reason?: string | null;
  content_deleted?: boolean | null;
  open_reports_on_target: number;
  author_id?: string | null;
  author_name?: string | null;
  author_type?: string | null;
  author_role?: string | null;
  author_status?: string | null;
  author_suspended_until?: string | null;
  author_history?: AuthorHistory | null;
}

export interface QueuePage {
  data: QueueItem[];
  meta: { total: number; page: number; limit: number; pages: number };
}

export interface QueueFilters {
  status?: 'open' | 'closed' | 'all';
  priority?: ReportPriority;
  target_type?: ReportTargetType;
  /** user: reports from members. auto_filter: flagged by the automatic checks. */
  source?: 'user' | 'auto_filter';
  escalation?: EscalationFilter;
  page?: number;
  limit?: number;
}

export interface DecideRequest {
  action: ModerationAction;
  reason?: string;
  duration_hours?: number;
  remove_content?: boolean;
}

export const moderationService = {
  /** Report any content (signed-in users). */
  report: async (payload: ReportPayload): Promise<void> => {
    await apiClient.post(MODERATION.REPORT, payload);
  },

  /** Reports to review, most urgent first (the VOCHE Team). */
  getQueue: async (filters: QueueFilters = {}): Promise<QueuePage> => {
    const response = await apiClient.get(MODERATION.QUEUE, { params: filters });
    return response.data;
  },

  /** Act on a report. Every open report on the same content is closed with it. */
  decide: async (reportId: string, body: DecideRequest) => {
    const response = await apiClient.post(MODERATION.DECIDE(reportId), body);
    return response.data;
  },

  /** Tag a report for pharmacovigilance or legal, change the tag, or remove it with null. */
  setEscalation: async (reportId: string, escalation: Escalation | null, note?: string): Promise<EscalationState> => {
    const response = await apiClient.post(MODERATION.ESCALATION(reportId), { escalation, ...(note && { note }) });
    return response.data.data;
  },

  /** Record who a tagged report was passed on to, or its reference. Can't be undone. */
  markEscalationSent: async (reportId: string, note: string): Promise<EscalationState> => {
    const response = await apiClient.post(MODERATION.ESCALATION_SENT(reportId), { note });
    return response.data.data;
  },
};

export default moderationService;
