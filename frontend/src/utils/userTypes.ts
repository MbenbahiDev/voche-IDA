/**
 * The 9 types people choose when they join, as in backend/app/core/roles.py.
 * Their audience (patient, health worker, researcher, corporate, everyone) is worked out by the API.
 */
import type { UserType } from '../types/db';

export const USER_TYPE_OPTIONS: { value: UserType; label: string; description: string }[] = [
  { value: 'patient', label: 'Patient / Participant', description: 'Find trials, resources and support.' },
  { value: 'caregiver', label: 'Caregiver', description: 'Support someone in your care.' },
  { value: 'healthcare_professional', label: 'Health worker', description: 'Doctors, nurses, pharmacists and other clinicians. Verify your licence to share your expertise.' },
  { value: 'researcher', label: 'Researcher', description: 'Run or support studies and trials.' },
  { value: 'student', label: 'Student', description: 'Learning about health or research.' },
  { value: 'civil_society', label: 'Civil society', description: 'Patient groups, NGOs and community organisations.' },
  { value: 'policymaker', label: 'Policymaker', description: 'Government, regulators and public health.' },
  { value: 'industry', label: 'Industry', description: 'Pharma, biotech and device companies. Your account is checked before you can post.' },
  { value: 'other', label: 'Something else', description: 'None of these describes you.' },
];

const LABELS: Record<string, string> = Object.fromEntries(USER_TYPE_OPTIONS.map(({ value, label }) => [value, label]));
LABELS.other = 'Member';
LABELS.patient = 'Patient';

/** The user's type in a few words, e.g. "Health worker". */
export function userTypeLabel(userType?: string | null): string {
  return (userType && LABELS[userType]) || 'Member';
}

/** The user's role if they are in the VOCHE Team, otherwise their type. */
export function accountLabel(user?: { user_type?: string | null; platform_role?: string | null } | null): string {
  if (user?.platform_role === 'admin') return 'Admin';
  if (user?.platform_role === 'security') return 'VOCHE Team';
  return userTypeLabel(user?.user_type);
}

/** Members of the VOCHE Team. Admins can do everything Security can. */
export const isAdmin = (user?: { platform_role?: string | null } | null) => user?.platform_role === 'admin';
export const isSecurity = (user?: { platform_role?: string | null } | null) =>
  user?.platform_role === 'security' || user?.platform_role === 'admin';
