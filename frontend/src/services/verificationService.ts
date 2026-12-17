import { apiClient } from '../lib/apiClient';
import { ORGANIZATIONS, VERIFICATIONS } from '../lib/api';
import type { PrivateLink } from '../lib/privateLinks';
import type { TrustLabel } from '../types/blocks';

export type VerificationTarget = 'health_worker' | 'organisation' | 'corporate_rep';
export type VerificationStatus = 'pending' | 'approved' | 'rejected' | 'revoked';

/** One request: a licence, an organisation's registration, or a company rep's account. */
export interface VerificationItem {
  verification_id: string;
  target_type: VerificationTarget;
  status: VerificationStatus;
  user_id: string;
  display_name?: string | null;
  email?: string | null;
  user_type?: string | null;
  organisation_id?: string | null;
  organisation_name?: string | null;
  organisation_type?: string | null;
  organisation_status?: string | null;
  is_ida_member?: boolean | null;
  license_number: string;
  issuing_authority?: string | null;
  role_title?: string | null;
  conflicts_of_interest?: string | null;
  institution?: string | null;
  country?: string | null;
  specialization?: string | null;
  issuing_region?: string | null;
  expiration_date?: string | null;
  review_notes?: string | null;
  rejection_reason?: string | null;
  created_at: string;
  reviewed_at?: string | null;
  has_document: boolean;
}

export interface ManagedOrganisation {
  org_id: string;
  org_name: string;
  org_type: string;
  verification_status: 'unverified' | 'pending' | 'verified' | 'rejected';
  trust_label?: TrustLabel | null;
  conflicts_of_interest?: string | null;
  is_ida_member: boolean;
  latest_request?: VerificationItem | null;
}

/** Whether an industry user may post Requests, reply to them and send messages. */
export interface CompanyGate {
  is_industry: boolean;
  allowed: boolean;
  missing: ('account' | 'company' | 'membership')[];
  organisation_name?: string | null;
}

export interface MyVerifications {
  company: VerificationItem | null;
  company_gate?: CompanyGate | null;
  organisations: ManagedOrganisation[];
}

export interface OrganisationOption {
  org_id: string;
  org_name: string;
  org_type: string;
  country: string;
}

export type VerificationDecision =
  | { decision: 'approved'; is_ida_member?: boolean }
  | { decision: 'rejected' | 'revoked'; notes: string };

const multipart = { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 60000 };

export const verificationService = {
  /** The signed-in user's company check and the organisations they run. */
  getMine: async (): Promise<MyVerifications> => {
    const response = await apiClient.get(VERIFICATIONS.MINE);
    return response.data;
  },

  /** Organisations a company rep can choose from. */
  getOrganisations: async (): Promise<OrganisationOption[]> => {
    const response = await apiClient.get(ORGANIZATIONS.LIST, { params: { limit: 0 } });
    return response.data?.data ?? [];
  },

  submitOrganisation: async (orgId: string, data: FormData): Promise<VerificationItem> => {
    const response = await apiClient.post(VERIFICATIONS.ORGANISATION(orgId), data, multipart);
    return response.data;
  },

  submitCompany: async (data: FormData): Promise<VerificationItem> => {
    const response = await apiClient.post(VERIFICATIONS.COMPANY, data, multipart);
    return response.data;
  },

  /** For Security and admins. */
  list: async (params: { status?: VerificationStatus; target_type?: VerificationTarget }): Promise<VerificationItem[]> => {
    const response = await apiClient.get(VERIFICATIONS.LIST, { params });
    return response.data;
  },

  decide: async (id: string, body: VerificationDecision): Promise<VerificationItem> => {
    const response = await apiClient.patch(VERIFICATIONS.DECIDE(id), body);
    return response.data;
  },

  /** A link to the private document that works for a few minutes. */
  getDocumentLink: async (id: string): Promise<PrivateLink> => {
    const response = await apiClient.get(VERIFICATIONS.DOCUMENT(id));
    return response.data;
  },
};

export default verificationService;
