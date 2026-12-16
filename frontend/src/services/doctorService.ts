import { apiClient } from '../lib/apiClient';
import { DOCTORS } from '../lib/api';
import { openPrivateFile, type PrivateLink } from '../lib/privateLinks';

export interface DoctorVerification {
  verification_id: string;
  license_number: string;
  institution: string;
  country: string;
  specialization: string;
  status: 'pending' | 'approved' | 'rejected';
  created_at: string;
  reviewed_at?: string | null;
  rejection_reason?: string | null;
  issuing_region?: string | null;
  expiration_date?: string | null;
  has_document: boolean;
}

export const doctorService = {
  /**
   * The doctor's latest verification request, or null if there is none.
   */
  getMine: async (): Promise<DoctorVerification | null> => {
    try {
      const response = await apiClient.get<DoctorVerification>(DOCTORS.VERIFICATION);
      return response.data;
    } catch (err: any) {
      if (err?.status === 404) return null;
      throw err;
    }
  },

  /**
   * Submit a licence with its document for admin review.
   */
  submit: async (data: FormData): Promise<DoctorVerification> => {
    const response = await apiClient.post<DoctorVerification>(DOCTORS.VERIFICATION_UPLOAD, data, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 60000,
    });
    return response.data;
  },

  /** Open the private document in a new tab, through a link that works for a few minutes. */
  openDocument: (verificationId: string): Promise<void> =>
    openPrivateFile(async () => (await apiClient.get<PrivateLink>(DOCTORS.DOCUMENT(verificationId))).data),
};

export default doctorService;
