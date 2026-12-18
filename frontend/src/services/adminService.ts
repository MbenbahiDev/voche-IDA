import { apiClient } from '../lib/apiClient';
import { DOCTORS, EVENTS, RESOURCES, SYSTEM } from '../lib/api';
import type { Event, Resource } from '../types/db';
import type { PrivateLink } from '../lib/privateLinks';

export interface AdminOverview {
  health: {
    status: 'operational' | 'degraded';
    database: string;
    redis: string;
    uptime_seconds: number;
    live_connections: number;
    live_via_redis: boolean;
  };
  queues: {
    open_reports: number;
    critical_reports: number;
    /** Flagged by the automatic checks (the Moderation queue) */
    open_flags: number;
    critical_flags: number;
    /** Reported by members (the Reports tab) */
    open_member_reports: number;
    critical_member_reports: number;
    /** Tagged for pharmacovigilance or legal and not passed on yet */
    escalations_waiting: number;
    pending_licences: number;
    /** Licences, organisations and company accounts */
    pending_verifications: number;
    pending_resources: number;
    pending_events: number;
    /** Requests waiting for the Security check */
    pending_requests: number;
  };
  users: {
    total: number;
    by_type: Record<string, number>;
    /** The VOCHE Team, also counted in by_type */
    by_role: { security: number; admin: number };
    new_last_7_days: number;
    suspended: number;
  };
  activity: {
    posts_last_7_days: number;
    moderation_actions_last_7_days: number;
  };
}

export type AuditCategory =
  | 'moderation' | 'verification' | 'request' | 'resource' | 'event' | 'trial' | 'organisation' | 'survey'
  | 'file' | 'account' | 'system' | 'audit';

export interface AuditFilters {
  category?: AuditCategory;
  actor_id?: string;
  /** Only actions by Security staff and admins */
  team_only?: boolean;
  target_type?: string;
  target_id?: string;
  search?: string;
  /** Whole days (YYYY-MM-DD, UTC), both included */
  date_from?: string;
  date_to?: string;
}

export interface AuditLogEntry {
  log_id: string;
  user_id?: string | null;
  actor_name?: string | null;
  /** security or admin for the VOCHE Team; user for members; none for system actions */
  actor_role?: string | null;
  action: string;
  target_type?: string | null;
  target_id?: string | null;
  metadata?: Record<string, unknown> | null;
  created_at: string;
}

export interface Page<T> {
  data: T[];
  meta: { total: number; page: number; limit: number; total_pages?: number; pages?: number; retention?: string };
}

export interface PendingLicence {
  verification_id: string;
  user_id: string;
  display_name?: string | null;
  email?: string | null;
  license_number: string;
  institution: string;
  country: string;
  specialization: string;
  issuing_region?: string | null;
  expiration_date?: string | null;
  status: string;
  created_at: string;
  has_document: boolean;
}

export type PendingResource = Resource & {
  submitter_name?: string | null;
  submitter_email?: string | null;
  submitter_type?: string | null;
};

export type PendingEvent = Event & {
  suggester_name?: string | null;
  suggester_email?: string | null;
  suggester_type?: string | null;
};

export type ApprovalDecision = { decision: 'approve' } | { decision: 'reject'; reason: string };

export const adminService = {
  getOverview: async (): Promise<AdminOverview> => {
    const response = await apiClient.get(SYSTEM.ADMIN_OVERVIEW);
    return response.data;
  },

  getAuditLogs: async (params: AuditFilters & { page?: number; limit?: number }): Promise<Page<AuditLogEntry>> => {
    const response = await apiClient.get(SYSTEM.AUDIT_LOGS, { params });
    return response.data;
  },

  /** Download the filtered audit log as a CSV file (admins). The export is recorded in the log. */
  exportAuditLogs: async (filters: AuditFilters): Promise<void> => {
    const response = await apiClient.get(SYSTEM.AUDIT_EXPORT, { params: filters, responseType: 'blob' });
    const disposition: string = response.headers?.['content-disposition'] ?? '';
    const name = /filename="?([^";]+)"?/.exec(disposition)?.[1] ?? 'voche-audit-log.csv';
    const url = URL.createObjectURL(response.data);
    const link = document.createElement('a');
    link.href = url;
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  },

  // Doctor licences
  getPendingLicences: async (): Promise<PendingLicence[]> => {
    const response = await apiClient.get(DOCTORS.PENDING);
    return response.data;
  },

  decideLicence: async (id: string, body: { status: 'approved' } | { status: 'rejected'; rejection_reason: string }) => {
    const response = await apiClient.patch(DOCTORS.REVIEW(id), body);
    return response.data;
  },

  /** A link to the uploaded licence that works for a few minutes. */
  getLicenceDocumentLink: async (id: string): Promise<PrivateLink> => {
    const response = await apiClient.get(DOCTORS.DOCUMENT(id));
    return response.data;
  },

  // Resources and events waiting for approval
  getPendingResources: async (page = 1): Promise<Page<PendingResource>> => {
    const response = await apiClient.get(RESOURCES.PENDING, { params: { page, limit: 50 } });
    return response.data;
  },

  decideResource: async (id: string, body: ApprovalDecision) => {
    const response = await apiClient.patch(RESOURCES.APPROVAL(id), body);
    return response.data;
  },

  getPendingEvents: async (page = 1): Promise<Page<PendingEvent>> => {
    const response = await apiClient.get(EVENTS.PENDING, { params: { page, limit: 50 } });
    return response.data;
  },

  decideEvent: async (id: string, body: ApprovalDecision) => {
    const response = await apiClient.patch(EVENTS.APPROVAL(id), body);
    return response.data;
  },
};

export default adminService;
